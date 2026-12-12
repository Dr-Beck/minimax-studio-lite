"""Encode a single real stage-2 input: qwen, exo, prior, body4d or lattice.

Each role writes a new cache file and receipt. Existing outputs are never replaced.
The input clip and rendered controls must each have exactly 56 frames at 30 fps.
"""
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0,str(_Path(__file__).resolve().parent))
from exo_config import resource, work, setup

from pathlib import Path
import argparse
import json
import os
import sys
import time
import traceback

STAGE = work()
UPSTREAM = resource('EXO_UPSTREAM')
CACHE = STAGE / 'cache'
QWEN = resource('EXO_QWEN')
VAE = resource('EXO_VAE')
ASSETS = UPSTREAM / 'third_party/h3/src/musubi_tuner/minimax_h3/assets/text_encoder'


def gpu(torch):
    if not torch.cuda.is_available() or torch.cuda.device_count() != 1:
        raise RuntimeError('Expose exactly one CUDA device')
    name = torch.cuda.get_device_name(0)
    torch.set_num_threads(4)
    torch.manual_seed(42)
    torch.cuda.reset_peak_memory_stats()
    return name


def read_video(path, size=None, nearest=False):
    import av
    import numpy as np
    from PIL import Image
    frames = []
    with av.open(str(path)) as container:
        stream = container.streams.video[0]
        if stream.average_rate is None or float(stream.average_rate) != 30.0:
            raise ValueError(f'Expected 30 fps in {path}; got {stream.average_rate}')
        for frame in container.decode(video=0):
            image = frame.to_image().convert('RGB')
            if size:
                image = image.resize(size, Image.Resampling.NEAREST if nearest else Image.Resampling.BILINEAR)
            frames.append(np.asarray(image))
    if len(frames) != 56 or any(f.shape != frames[0].shape for f in frames):
        raise ValueError(f'Expected exactly 56 equal-sized frames: {path}, got {len(frames)}')
    return np.stack(frames)


def main(role):
    import torch
    from safetensors.torch import save_file
    name = gpu(torch)
    source = STAGE / 'source.mp4' if role in ('qwen', 'exo') else STAGE / 'renders' / (role + '.mp4')
    output = CACHE / (role + '.safetensors')
    receipt = CACHE / (role + '.json')
    if output.exists() or receipt.exists():
        raise FileExistsError(f'Output already exists: {output} or {receipt}; use a fresh stage2 folder')
    if not source.is_file():
        raise FileNotFoundError(source)
    before = source.stat()
    started = time.monotonic()
    report = {'role': role, 'source': str(source), 'source_bytes': before.st_size,
              'source_mtime_ns': before.st_mtime_ns, 'gpu': name, 'frames': 56, 'fps': 30}
    temporary = output.with_name(output.name + f'.{os.getpid()}.tmp')
    if temporary.exists():
        raise FileExistsError(temporary)
    try:
        if role == 'qwen':
            from musubi_tuner.minimax_h3.conditioning import MiniMaxH3ConditioningEncoder, load_text_conditioner
            from musubi_tuner.minimax_h3.references import H3PreparedReference, H3ReferenceKind
            from musubi_tuner.minimax_h3.model import MiniMaxH3TokenTag
            # Qwen sees the source's native aspect ratio, resized to short side 512.
            with __import__('av').open(str(source)) as c:
                stream = c.streams.video[0]
                w, h = stream.width, stream.height
            size = tuple(max(32, round(d * 512 / min(w, h) / 32) * 32) for d in (w, h))
            pixels = read_video(source, size)
            free, total = torch.cuda.mem_get_info(0)
            stream = 42 if min(free,total) < 19*1024**3 else 0
            report.update(streamed_blocks=stream)
            proc, net = load_text_conditioner(QWEN, ASSETS, device='cuda:0', dtype=torch.bfloat16,
                                               blocks_to_stream=stream, stream_ring_size=2,
                                               quantization='nvfp4_awq', nvfp4_scaled_mm=False)
            encoder = MiniMaxH3ConditioningEncoder(proc, net, torch.bfloat16, 'ref2va', text_visual_max_pixels=0)
            try:
                ref = H3PreparedReference(kind=H3ReferenceKind.VIDEO, frames=pixels, sample_fps=30)
                job = encoder._build_presentation('crossview. First-person egocentric view.', references=(ref,))
                with torch.inference_mode():
                    hidden = encoder._run_presentation_jobs([job])[0]
                tags = job['tags'].cpu().long().contiguous()
                if hidden.ndim != 2 or hidden.shape != (tags.numel(), 5120) or not torch.isfinite(hidden).all():
                    raise ValueError('Invalid Qwen features')
                present = set(tags.tolist())
                if not {int(MiniMaxH3TokenTag.TEXT), int(MiniMaxH3TokenTag.VIDEO)}.issubset(present):
                    raise ValueError('Missing text or video tags')
                values = {'varlen_mmh3_hidden_states_bfloat16': hidden.cpu().to(torch.bfloat16).contiguous(),
                          'varlen_mmh3_token_tags_int64': tags}
                report.update(input_size_wh=list(size), shape=list(hidden.shape), video_grid_thw=job['video_grid_thw'].tolist())
            finally:
                encoder.close()
        else:
            from musubi_tuner.minimax_h3.component_loader import load_video_vae_encoder
            size = {'exo': (896, 512), 'prior': (640, 640), 'body4d': (320, 320), 'lattice': (320, 320)}[role]
            frames = read_video(source, size, nearest=(role == 'prior'))
            pixels = torch.from_numpy(frames).permute(3, 0, 1, 2)[None].to('cuda', torch.float32) / 255
            mean = pixels.new_tensor([.485, .456, .406]).view(1, 3, 1, 1, 1)
            std = pixels.new_tensor([.229, .224, .225]).view(1, 3, 1, 1, 1)
            pixels = ((pixels - mean) / std).to(torch.float16)
            encoder = load_video_vae_encoder(VAE, 'cuda:0').eval().requires_grad_(False)
            with torch.inference_mode():
                value = (encoder.encode_reference(pixels, image=False) if role in ('exo', 'prior') else encoder.encode(pixels))[0].cpu().to(torch.bfloat16).contiguous()
            expected = (24, 17, size[1] // 16, size[0] // 16)
            if tuple(value.shape) != expected or not torch.isfinite(value).all():
                raise ValueError(f'Invalid {role} VAE output: {tuple(value.shape)}, expected {expected}')
            values = {'latents': value}
            report.update(input_size_wh=list(size), shape=list(value.shape), reference_encoding=role in ('exo', 'prior'))
        after = source.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise RuntimeError(f'Input changed during encoding: {source}')
        save_file(values, str(temporary), metadata={'role': role, 'source_bytes': str(before.st_size),
                                                   'source_mtime_ns': str(before.st_mtime_ns)})
        # Windows rename publishes without replacing an existing file.
        os.rename(temporary, output)
        report.update(status='ok', seconds=time.monotonic()-started,
                      peak_allocated_bytes=torch.cuda.max_memory_allocated(),
                      peak_reserved_bytes=torch.cuda.max_memory_reserved(), output=str(output))
        with receipt.open('x', encoding='utf-8') as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        print(json.dumps(report, ensure_ascii=False), flush=True)
    finally:
        temporary.unlink(missing_ok=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('role', choices=('qwen', 'exo', 'prior', 'body4d', 'lattice'))
    role = parser.parse_args().role
    CACHE.mkdir(parents=True, exist_ok=True)
    try:
        main(role)
    except Exception:
        traceback.print_exc()
        sys.exit(1)
