"""Explicit, bounded source-context inspection; never samples or edits a take."""
import hashlib
import json
import os
from pathlib import Path

import numpy as np
import torch
from PIL import Image, ImageDraw
from safetensors import safe_open
import comfy.model_management

from studio.media_inputs import INPUT_OPTIONS, run_media
from studio.source_media import prepared_source
from studio.storage import Store, atomic_json, contained, identifier

ROOT = Path(__file__).resolve().parents[3]


def _hash(path):
    with path.open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def _json(path):
    if path.stat().st_size > 8 * 1024 * 1024:
        raise ValueError('Diagnostic metadata exceeds 8 MiB')
    return json.loads(path.read_text('utf-8'))


def _frames(tokens):
    return sum((1, 4, 4, 4, 4)[i % 5] for i in range(tokens))


def _metrics(a, b):
    delta = a.detach().cpu().float() - b.detach().cpu().float()
    if not torch.isfinite(delta).all().item():
        raise ValueError('Non-finite diagnostic values')
    return {'mae': delta.abs().mean().item(), 'max_abs': delta.abs().max().item(),
            'rmse': delta.square().mean().sqrt().item()}


def _decode(vae, latent, frames, height, width):
    comfy.model_management.throw_exception_if_processing_interrupted()
    result = vae.decode(latent)
    if result.ndim == 5 and result.shape[0] == 1:
        result = result[0]
    if tuple(result.shape) != (frames, height, width, 3):
        raise ValueError(f'Unexpected decoded shape: {tuple(result.shape)}')
    return result.detach().cpu()


class StudioInspectSourceTake:
    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {'vae': ('VAE',), 'project_id': ('STRING',), 'take_id': ('STRING',)}}

    RETURN_TYPES = ('STRING',)
    FUNCTION = 'inspect'
    OUTPUT_NODE = True
    CATEGORY = 'MiniMax Studio/Diagnostics'

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        return float('nan')

    def inspect(self, vae, project_id, take_id):
        project = Store(ROOT).project_dir(project_id)
        folder = contained(project, f'takes/{identifier(take_id)}')
        request_path = folder / 'request.json'
        request_hash = _hash(request_path)
        request = _json(request_path)
        spec = request['config']['render_spec']
        side, timing, crop = spec['generation_mode'], spec['timing'], spec['source_crop']
        width, height, total = spec['width'], spec['height'], timing['sampled_frames']
        context = timing['context_frames']
        if (spec['project_id'] != project_id or side not in ('intro', 'outro')
                or context not in (5, 22, 39, 56) or crop['context'] != context or crop['side'] != side
                or not all(type(n) is int for n in (width, height, total, context, crop['start'], crop['end']))
                or not 5 < total <= 362 or total % 17 != 5 or context >= total
                or not 32 <= width <= 1344 or not 32 <= height <= 1344
                or width % 32 or height % 32 or width * height > 1048576
                or not 0 <= crop['start'] < crop['end'] <= total
                or crop['end'] - crop['start'] != timing['delivered_frames']):
            raise ValueError('Unsupported immutable diagnostic budget')
        offset = total - context if side == 'intro' else 0
        seam = crop['end'] if side == 'intro' else crop['start']
        if seam != (offset if side == 'intro' else context):
            raise ValueError('Crop does not meet the protected source interval')
        # Existing cache only: inspection must not silently regenerate its reference.
        asset = spec['input_contract']['source_video']
        asset_id = identifier(asset['id'])
        assets = project / 'assets'
        saved_asset = _json(assets / (asset_id + '.json'))
        from studio.media_inputs import asset_path
        from studio.storage import Store
        source_path = asset_path(Store(ROOT), project_id, asset)
        source_hash = _hash(source_path)
        if saved_asset != asset or source_hash != asset.get('sha256'):
            raise ValueError('Source asset differs from the immutable request')
        cache = assets / f'{asset_id}-{width}x{height}-24'
        if not all((cache / name).is_file() for name in ('ready.json', 'source.mp4', 'source.wav')):
            raise ValueError('Prepared source cache is missing; inspection will not rebuild it')
        cache, meta = prepared_source(ROOT, project_id, asset_id, width, height)
        if ((meta['width'], meta['height'], meta['fps']) != (width, height, 24)
                or meta['source_sha256'] != source_hash or meta['source_asset_id'] != asset_id
                or type(meta['frames']) is not int or meta['frames'] < context):
            raise ValueError('Prepared source receipt does not match the request')
        cache_hash = _hash(cache / 'source.mp4')
        receipt_hash = _hash(cache / 'ready.json')
        start = meta['frames'] - context if side == 'outro' else 0
        # Same extraction as StudioReferenceMedia, with explicit local protocols.
        raw = run_media(['ffmpeg.exe', '-v', 'error', *INPUT_OPTIONS, '-i', cache / 'source.mp4',
            '-vf', f'trim=start_frame={start}:end_frame={start+context}', '-frames:v', context,
            '-f', 'rawvideo', '-pix_fmt', 'rgb24', 'pipe:1'], root=ROOT)
        if len(raw) != context * height * width * 3:
            raise ValueError('Source extraction frame count differs from the request')
        source = torch.from_numpy(np.frombuffer(raw, np.uint8).reshape(context, height, width, 3).copy()).float().div_(255)
        checkpoint_path = folder / 'context.safetensors'
        stamp = (checkpoint_path.stat().st_size, checkpoint_path.stat().st_mtime_ns)
        tokens = ((total - 5) // 17) * 5 + 2
        with safe_open(str(checkpoint_path), framework='pt', device='cpu') as checkpoint:
            if checkpoint.get_slice('video').get_shape() != [1, 24, tokens, height // 16, width // 16]:
                raise ValueError('Sampled video shape differs from immutable budget')
            sampled = checkpoint.get_tensor('video')  # Never loads audio or RGB tail.
        sampled_hash = hashlib.sha256(sampled.contiguous().view(torch.uint8).numpy().tobytes()).hexdigest()
        comfy.model_management.throw_exception_if_processing_interrupted()
        encoded = vae.encode(source)
        count = ((context - 5) // 17) * 5 + 2
        if tuple(encoded.shape) != (1, 24, count, height // 16, width // 16) or _frames(count) != context:
            raise ValueError('Re-encoded context is not the expected H3 temporal run')
        encoded = encoded.detach().to(device='cpu', dtype=sampled.dtype)
        token_start = tokens - count if side == 'intro' else 0
        protected = sampled[:, :, token_start:token_start+count].clone()
        latent_metrics = _metrics(protected, encoded)
        per_token = [_metrics(protected[:, :, i], encoded[:, :, i]) for i in range(count)]
        full = _decode(vae, sampled, total, height, width)
        short = _decode(vae, protected, context, height, width)
        n = min(8, context)
        indices = list(range(context-n, context)) if side == 'outro' else list(range(n))
        comparisons = []
        for i in indices:
            comparisons.append({'source_frame': start+i, 'context_frame': i, 'sampled_frame': offset+i,
                'source_short': _metrics(source[i], short[i]),
                'source_full': _metrics(source[i], full[offset+i]),
                'short_full': _metrics(short[i], full[offset+i])})
        before, after = n // 2, n - n // 2
        seam_indices = list(range(max(0, seam-before), min(total, seam+after)))
        rows = [
            [(source[i], f'Source frame {start+i}') for i in indices],
            [(short[i], f'Short protected decode {i}') for i in indices],
            [(full[offset+i], f'Full sampled frame {offset+i}') for i in indices],
            [(full[i], f'Full seam frame {i}') for i in seam_indices]]
        if side == 'outro':
            rows.append([(source[i], f'Source {start+i}') for i in range(context-before, context)]
                        + [(full[i], f'New sampled {i}') for i in range(seam, min(crop['end'], seam+after))])
        else:
            rows.append([(full[i], f'New sampled {i}') for i in range(max(crop['start'], seam-before), seam)]
                        + [(source[i], f'Source {i}') for i in range(after)])
        # Last row is a diagnostic hard splice of real RGB frames, not a new video.
        tile_w, label_h = 224, 22
        tile_h = max(1, round(height * tile_w / width))
        sheet = Image.new('RGB', (n * tile_w, len(rows) * (tile_h + label_h)), '#202020')
        draw = ImageDraw.Draw(sheet)
        for row, entries in enumerate(rows):
            for col, (frame, label) in enumerate(entries):
                pixels = frame.float().clamp(0, 1).mul(255).round().to(torch.uint8).numpy()
                thumb = Image.fromarray(pixels).resize((tile_w, tile_h), Image.Resampling.LANCZOS)
                y = row * (tile_h + label_h)
                sheet.paste(thumb, (col * tile_w, y + label_h))
                draw.text((col * tile_w + 3, y + 3), label, fill='white')
        if (_hash(request_path) != request_hash or _hash(source_path) != source_hash
                or _hash(cache / 'source.mp4') != cache_hash or _hash(cache / 'ready.json') != receipt_hash
                or (checkpoint_path.stat().st_size, checkpoint_path.stat().st_mtime_ns) != stamp):
            raise ValueError('Diagnostic inputs changed during inspection; results not published')
        comfy.model_management.throw_exception_if_processing_interrupted()
        png = folder / 'source-diagnostic.png'
        temporary = folder / 'source-diagnostic.partial.png'
        try:
            sheet.save(temporary, format='PNG')
            os.replace(temporary, png)
        finally:
            temporary.unlink(missing_ok=True)
        report = {'schema': 'studio.source_diagnostic.v1', 'project_id': project_id, 'take_id': take_id,
            'side': side, 'spec_sha256': spec.get('spec_sha256'), 'request_sha256': request_hash,
            'source_sha256': source_hash, 'prepared_video_sha256': cache_hash,
            'prepared_receipt_sha256': receipt_hash, 'sampled_video_sha256': sampled_hash,
            'sampled_dtype': str(sampled.dtype), 'vae_dtype': str(getattr(vae, 'vae_dtype', 'unknown')),
            'expected_vae': spec['generation_profile']['video_vae'], 'vae_weights_verified': False,
            'sampled_frames': total, 'context_frames': context, 'source_context_start': start,
            'protected_token_interval': [token_start, token_start+count], 'crop': crop,
            'latent_reencode_vs_sampled': latent_metrics, 'latent_per_token': per_token,
            'rgb_edge_comparisons': comparisons, 'full_decode_seam_indices': seam_indices,
            'png': png.name, 'png_sha256': _hash(png),
            'limitations': ['Re-encode comparison is not a capture of the original pre-sampling tensor.',
                'The supplied VAE weights and the original generation-time cache hash are not verified.',
                'RGB metrics precede PNG resizing and MP4 encoding; no runtime mask was captured.',
                'Short decode uses sampled protected tokens, not a fresh source reconstruction.',
                'Last tile row is raw source/new hard splice, not decoded composite.mp4.']}
        atomic_json(folder / 'source-diagnostic.json', report)
        return {'ui': {'text': [json.dumps(report)]}, 'result': (str(folder / 'source-diagnostic.json'),)}


NODE_CLASS_MAPPINGS = {'StudioInspectSourceTake': StudioInspectSourceTake}
