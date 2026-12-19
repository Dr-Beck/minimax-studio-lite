"""Pause an existing sampler callback while an H3 preview is reviewed."""
from pathlib import Path
import json
import math
import os
import re
import subprocess
import time

ROOT = Path(__file__).resolve().parents[3]


def _atomic_json(path, value):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value), encoding='utf-8')
    os.replace(tmp, path)


def _guard(folder, token):
    import comfy.model_management
    comfy.model_management.throw_exception_if_processing_interrupted()
    if not folder.is_dir() or time.time() - (folder / 'heartbeat').stat().st_mtime > 120:
        raise RuntimeError('Preview server disconnected')
    request = json.loads((folder / 'request.json').read_text(encoding='utf-8'))
    if request.get('token') != token:
        raise RuntimeError('Preview request token mismatch')
    return request


def _video(x0, shape):
    import torch
    if getattr(x0, 'is_nested', False):
        x0 = x0.unbind()[0]
    if x0.ndim == 3:
        n = math.prod(shape[1:])
        x0 = x0[:, :, :n].reshape(shape)
    if tuple(x0.shape) != tuple(shape) or x0.shape[1] != 24:
        raise ValueError('Unexpected H3 video latent shape')
    return x0.detach().to(device='cpu', dtype=torch.float32).clone()


def _preview_size(height, width):
    scale = 32 / max(height, width)
    return max(2, round(height * scale)), max(2, round(width * scale))


def _images(video, detailed, device="cpu", weights_path=None):
    import torch
    import torch.nn.functional as F
    from comfy.latent_formats import MiniMaxH3Video
    if detailed:
        from comfy.taesd.taehv import TAEHV
        from safetensors.torch import load, load_file
        from studio.preview_decoder import PREVIEW_ASSET, RAW_PATH, read_weights
        asset = ROOT / PREVIEW_ASSET
        # Constructing modules initializes random weights: restore the sampler's RNG.
        with torch.random.fork_rng(devices=[]):
            model = TAEHV(latent_channels=24, parallel=True).eval()
            if weights_path is None and asset.is_file():
                state = load(read_weights(asset))
            else:
                state = load_file(str(weights_path or ROOT / RAW_PATH), device='cpu')
            model.load_state_dict(state, strict=True)
            del state
        model = model.to(device=device, dtype=torch.float16 if device != 'cpu' else torch.float32)
        h, w = _preview_size(video.shape[-2], video.shape[-1])
        scaled = F.interpolate(video[0].transpose(0, 1), size=(h, w), mode='area').transpose(0, 1)[None].to(device=device, dtype=next(model.parameters()).dtype)
        frames = []
        for a in range(0, video.shape[2], 5):
            b = min(a + 5, video.shape[2]); lo = max(0, a - 5)
            part = scaled[:, :, lo:b]
            pad = (2 - part.shape[2]) % 5
            if pad:
                part = torch.cat((part, part[:, :, -1:].expand(-1, -1, pad, -1, -1)), dim=2)
            decoded = model.decode(part)[0]
            offset = (a - lo) // 5 * 17
            count = 17 if b - a == 5 else 5
            start = (-a // 5 * 17) % 4
            frames.append(F.avg_pool2d(decoded[:, offset + start:offset + count:4].transpose(0, 1), 2).float().cpu())
        return torch.cat(frames).movedim(1, -1).clamp(0, 1)
    durations = [1 if i % 5 == 0 else 4 for i in range(video.shape[2])]
    indices = []
    for frame in range(0, sum(durations), 4):
        total = 0
        for i, duration in enumerate(durations):
            total += duration
            if frame < total:
                indices.append(i); break
    z = video[0, :, indices].permute(1, 2, 3, 0)
    w = torch.tensor(MiniMaxH3Video.latent_rgb_factors)
    bias = torch.tensor(MiniMaxH3Video.latent_rgb_factors_bias)
    rgb = ((z @ w + bias) * .5 + .5).clamp(0, 1)
    h, w = _preview_size(video.shape[-2], video.shape[-1])
    return F.interpolate(rgb.permute(0, 3, 1, 2), size=(h * 8, w * 8), mode='bilinear', align_corners=False).permute(0, 2, 3, 1)


def _frame_indices(trim, end, available):
    if trim < 0 or end <= trim or (end - 1) // 4 >= available:
        raise ValueError('Preview frames outside decoded video')
    return [frame // 4 for frame in range(trim, end)]


def _render(folder, token, x0, shape, request, trim_frames):
    import torch
    video = _video(x0, shape)
    with torch.inference_mode():
        source_device = getattr(x0, 'device', None)
        device = 'cpu'
        if source_device is not None and source_device.type == 'cuda':
            free, _ = torch.cuda.mem_get_info(source_device)
            if free >= 4 * 1024**3:
                device = str(source_device)
        try:
            try:
                images = _images(video, True, device=device); method = 'taeh3'
            except Exception:
                if device == 'cpu':
                    raise
                images = _images(video, True, device='cpu'); method = 'taeh3'
        except Exception:
            images = _images(video, False); method = 'latent2rgb'
        trim = max(0, int(trim_frames))
        end = int(request['frames'])
        indices = torch.tensor(_frame_indices(trim, end, len(images)), dtype=torch.long)
        images = images.index_select(0, indices)
        if not len(images):
            raise ValueError('Preview has no frames after trimming')
        data = images.mul(255).round().byte().contiguous().numpy().tobytes()
    _guard(folder, token)
    temp = folder / 'preview.tmp.mp4'
    command = [str(ROOT / 'runtime' / 'bin' / 'ffmpeg.exe'), '-hide_banner', '-loglevel', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{images.shape[2]}x{images.shape[1]}', '-r', str(float(request['fps'])), '-i', 'pipe:0', '-an', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(temp)]
    subprocess.run(command, input=data, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    _guard(folder, token)
    os.replace(temp, folder / 'preview.mp4')
    return method


class _PreviewSampler:
    def __init__(self, sampler, token, shape, trim_frames=0):
        self.sampler, self.token, self.shape, self.trim_frames = sampler, token, shape, trim_frames

    def sample(self, model_wrap, sigmas, extra_args, callback, noise, latent_image=None, denoise_mask=None, disable_pbar=False):
        folder = ROOT / 'runtime' / 'render-preview' / self.token
        _guard(folder, self.token)
        done = False
        def on_step(step, x0, x, total):
            nonlocal done
            if callback is not None:
                callback(step, x0, x, total)
            target = min(max(1, math.ceil(total / 4)), max(1, total - 1))
            if not done and step + 1 == target:
                done = True
                request = _guard(folder, self.token)
                method = _render(folder, self.token, x0, self.shape, request, self.trim_frames)
                _atomic_json(folder / 'ready.json', dict(token=self.token, step=step + 1, steps=total, method=method))
                while True:
                    _guard(folder, self.token)
                    decision_path = folder / 'decision.json'
                    if decision_path.exists():
                        decision = json.loads(decision_path.read_text(encoding='utf-8'))
                        if decision.get('token') != self.token:
                            raise RuntimeError('Preview decision token mismatch')
                        if decision.get('action') == 'approve':
                            break
                        if decision.get('action') == 'cancel':
                            raise RuntimeError('Preview cancelled')
                        raise ValueError('Invalid preview decision')
                    time.sleep(.2)
        return self.sampler.sample(model_wrap, sigmas, extra_args, on_step, noise, latent_image=latent_image, denoise_mask=denoise_mask, disable_pbar=disable_pbar)


class StudioPreviewSampler:
    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {'sampler': ('SAMPLER',), 'token': ('STRING',), 'latent_image': ('LATENT',), 'trim_frames': ('INT', {'default': 0, 'min': 0})}}
    RETURN_TYPES = ('SAMPLER',)
    FUNCTION = 'wrap'
    CATEGORY = 'studio'

    def wrap(self, sampler, token, latent_image, trim_frames=0):
        if not re.fullmatch(r'[0-9a-f]{32}', token):
            raise ValueError('Invalid preview token')
        samples = latent_image['samples']
        if getattr(samples, 'is_nested', False):
            samples = samples.unbind()[0]
        return (_PreviewSampler(sampler, token, tuple(samples.shape), trim_frames),)
