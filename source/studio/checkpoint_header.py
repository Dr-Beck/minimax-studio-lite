"""Bounded, read-only checkpoint inspection for offline continuation preflight.

No tensor payload is loaded. Structural validation is NOT a content checksum,
model compatibility test, or a guarantee that the saved video matches latents.
"""
from __future__ import annotations

import hashlib
import json
import math

from .continuation_contract import audio_tokens, video_frames
from .storage import StudioError, contained, identifier

MAX_HEADER_BYTES = 1024 * 1024
DTYPE_BYTES = {"F16": 2, "BF16": 2, "F32": 4}


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate checkpoint header key")
        result[key] = value
    return result


def inspect_checkpoint(project_dir, take_id):
    """Return a small JSON-safe description of the original Studio checkpoint.

    Only known v1 files are accepted; a new format needs an explicit adapter.
    All dimensions and byte offsets are validated before any future tensor load.
    """
    path = contained(project_dir, f"takes/{identifier(take_id)}/context.safetensors")
    try:
        with path.open("rb") as handle:
            length_prefix = handle.read(8)
            if len(length_prefix) != 8:
                raise ValueError("Missing checkpoint header")
            length = int.from_bytes(length_prefix, "little")
            if not 2 <= length <= MAX_HEADER_BYTES:
                raise ValueError("Invalid checkpoint header size")
            payload = handle.read(length)
            if len(payload) != length:
                raise ValueError("Truncated checkpoint header")
            handle.seek(0, 2)
            total_bytes = handle.tell()
        header = json.loads(payload, object_pairs_hook=_unique_pairs)
        if not isinstance(header, dict):
            raise ValueError("Checkpoint header is not an object")
        metadata = header.get("__metadata__", {})
        if not isinstance(metadata, dict) or metadata.get("format") != "minimax_studio_context_v1" or metadata.get("fps") != "24":
            raise ValueError("Unknown checkpoint format or fps")
        if set(header) != {"__metadata__", "video", "audio", "tail"}:
            raise ValueError("Unexpected checkpoint streams")
        spans = []
        shapes = {}
        dtypes = {}
        for name, rank in (("video", 5), ("audio", 4), ("tail", 4)):
            entry = header[name]
            if not isinstance(entry, dict):
                raise ValueError("Invalid stream description")
            shape, dtype, offsets = entry.get("shape"), entry.get("dtype"), entry.get("data_offsets")
            if not isinstance(shape, list) or len(shape) != rank or any(type(v) is not int or not 0 < v <= 65536 for v in shape):
                raise ValueError("Invalid tensor shape")
            if dtype not in DTYPE_BYTES:
                raise ValueError("Unsupported checkpoint dtype")
            if not isinstance(offsets, list) or len(offsets) != 2 or any(type(v) is not int or v < 0 for v in offsets):
                raise ValueError("Invalid tensor offsets")
            start, end = offsets
            if end - start != math.prod(shape) * DTYPE_BYTES[dtype]:
                raise ValueError("Tensor byte length disagrees with shape")
            spans.append((start, end))
            shapes[name], dtypes[name] = shape, dtype
        cursor = 0
        for start, end in sorted(spans):
            if start != cursor:
                raise ValueError("Tensor byte ranges overlap or have gaps")
            cursor = end
        if cursor != total_bytes - 8 - length:
            raise ValueError("Checkpoint payload length mismatch")
        video, audio, tail = (shapes[k] for k in ("video", "audio", "tail"))
        sampled_frames = video_frames(video[2])
        if video[:2] != [1, 24] or audio[:3] != [1, 32, 2] or tail[3] != 3:
            raise ValueError("Checkpoint is not a single H3 AV take")
        if audio[-1] != audio_tokens(sampled_frames):
            raise ValueError("Checkpoint audio/video temporal grids disagree")
        trim = int(metadata.get("trim_frames", "-1"))
        if trim not in (0, 5, 22, 39, 56) or trim >= sampled_frames:
            raise ValueError("Invalid checkpoint trim")
        if tail[0] != min(56, sampled_frames - trim) or tail[1:3] != [video[3] * 16, video[4] * 16]:
            raise ValueError("Saved RGB tail disagrees with original latent geometry")
        return {"format": metadata["format"], "fps": 24, "take_id": take_id,
                "shapes": shapes, "dtypes": dtypes, "sampled_frames": sampled_frames,
                "trim_frames": trim, "delivered_frames": sampled_frames - trim,
                "width": tail[2], "height": tail[1], "file_bytes": total_bytes,
                "header_sha256": hashlib.sha256(length_prefix + payload).hexdigest(),
                "verification": "header_and_payload_size_only"}
    except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
        raise StudioError("Контекст исходного дубля отсутствует, повреждён или имеет несовместимый формат. Исходник не изменён.", 409) from exc
