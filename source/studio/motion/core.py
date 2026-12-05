"""Import local motion catalogs and resolve deliberately simple action phrases."""

import json
import math
import re
from pathlib import Path

from studio.storage import atomic_json


def _text(value):
    return " ".join(value.casefold().replace("ё", "е").split()).strip(" .!?")


def _seconds(value, field):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise ValueError(f"{field} must be a finite non-negative number in seconds")
    return value


def load_catalog(folder):
    """Read catalog.json in a local pack folder; preserve provenance and metadata.

    File availability is reported per clip. The catalog can be inspected even
    when a separately supplied asset is missing.
    """
    root = Path(folder).resolve()
    data = json.loads((root / "catalog.json").read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema_version") != 1 or not isinstance(data.get("pack"), dict):
        raise ValueError("Expected catalog schema_version 1 and pack metadata")
    if not isinstance(data.get("clips"), list):
        raise ValueError("Expected a clips list")
    seen = set()
    for clip in data["clips"]:
        if not isinstance(clip, dict):
            raise ValueError("Each clip must be an object")
        clip_id, filename = clip.get("id"), clip.get("file")
        if not isinstance(clip_id, str) or not clip_id.strip() or clip_id in seen:
            raise ValueError("Clip IDs must be non-empty and unique")
        seen.add(clip_id)
        if not isinstance(filename, str) or not filename.strip():
            raise ValueError(f"Clip {clip_id}: file is required")
        if "duration" in clip:
            _seconds(clip["duration"], f"Clip {clip_id} duration")
        path = Path(filename)
        resolved = (root / path).resolve()
        if path.is_absolute() or not resolved.is_relative_to(root):
            raise ValueError(f"Clip {clip_id}: file must stay inside the pack")
        aliases = clip.get("aliases", {})
        if not isinstance(aliases, dict) or any(
            not isinstance(items, list) or any(not isinstance(a, str) or not a.strip() for a in items)
            for items in aliases.values()
        ):
            raise ValueError(f"Clip {clip_id}: aliases must contain lists of phrases")
        clip["available"] = resolved.is_file()
    return data


def resolve_timeline(catalog, instructions):
    """Resolve ordered phrases or explicit {text, clip_id, start, duration} items.

    Only complete alias matches are accepted; ambiguity and unknown IDs remain
    unresolved. Explicit times take precedence. Start times are calculated only
    while the preceding end is known, or from a new explicit start.
    """
    if isinstance(instructions, str):
        instructions = [part.strip() for part in re.split(r"\s*(?:,|;|\n|→|\bзатем\b|\bпотом\b|\bthen\b)\s*", instructions, flags=re.I) if part.strip()]
    if not isinstance(instructions, list):
        raise ValueError("Instructions must be text or an ordered list")
    clips = catalog["clips"]
    by_id = {clip["id"]: clip for clip in clips}
    segments = []
    next_start = 0
    for item in instructions:
        if isinstance(item, str):
            item = {"text": item}
        if not isinstance(item, dict):
            raise ValueError("Each instruction must be text or an object")
        phrase = item.get("text", "")
        if not isinstance(phrase, str):
            raise ValueError("Instruction text must be a string")
        explicit = item.get("clip_id")
        if explicit is not None and (not isinstance(explicit, str) or not explicit.strip()):
            raise ValueError("clip_id must be a non-empty string")
        segment = {"text": phrase, "clip_id": None, "status": "unresolved"}
        for field in ("start", "duration"):
            if field in item:
                segment[field] = _seconds(item[field], field)
        if explicit is not None:
            segment["requested_clip_id"] = explicit
            matches = [by_id[explicit]] if explicit in by_id else []
        else:
            normalized = _text(phrase)
            matches = [clip for clip in clips if normalized and any(
                _text(alias) == normalized for aliases in clip.get("aliases", {}).values() for alias in aliases
            )]
        if len(matches) == 1:
            clip = matches[0]
            segment.update(clip_id=clip["id"], status="resolved" if clip["available"] else "missing_file", file=clip["file"])
            if "animation" in clip:
                segment["animation"] = clip["animation"]
            if "duration" not in segment and "duration" in clip:
                segment["duration"] = _seconds(clip["duration"], f"Clip {clip['id']} duration")
        elif len(matches) > 1:
            segment["candidates"] = [clip["id"] for clip in matches]
            segment["status"] = "ambiguous"
        if "start" not in segment and next_start is not None:
            segment["start"] = next_start
        if "start" in segment and "duration" in segment:
            next_start = segment["start"] + segment["duration"]
            if not math.isfinite(next_start):
                raise ValueError("Segment end must be finite")
        else:
            next_start = None
        segments.append(segment)
    return {"schema_version": 1, "pack": catalog["pack"], "segments": segments}


def save_timeline(timeline, destination):
    """Export editable JSON; callers choose the destination explicitly."""
    atomic_json(destination, timeline)
