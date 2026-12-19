"""Studio-owned IO and continuation; all artifacts are confined to Studio/data.

Context implementation is reused unchanged from the installed Contex Loop pack.
No global model/attention monkeypatch; native model/SLA nodes own their math.
"""
from __future__ import annotations
from studio.storage import Store

import json
import os
import re
import subprocess
import wave
from pathlib import Path

import numpy as np
import torch
from PIL import Image, ImageOps
from safetensors.torch import load_file, save_file

import comfy.model_management
from studio.continuation_contract import endpoint_mapping, video_frames
from studio.native_continuation import validate_decode_assignment
from studio.render_spec import _read_small_json
from .context.nodes import MiniMaxH3MotionContext, MiniMaxH3LoopTrim, _streams_from_latent
from .context.masked_context import apply_masked_prefix

ROOT = Path(__file__).resolve().parents[3]

# Identify this exact installation; another Studio must never use our output root.
from aiohttp import web
from server import PromptServer
import hashlib
import folder_paths

@PromptServer.instance.routes.get('/studio/identity')
async def studio_identity(request):
    from .gpu_nodes import identity
    return web.json_response({'root_hash': hashlib.sha256(str(ROOT).lower().encode('utf-8')).hexdigest(),
                              'memory_mode': os.environ.get('STUDIO_H3_MEMORY_MODE', 'normal'),
                              'vram_state':comfy.model_management.vram_state.name,
                              'smart_memory_disabled':comfy.model_management.DISABLE_SMART_MEMORY,
                              'dynamic_vram': bool(getattr(getattr(comfy, 'memory_management', None), 'aimdo_enabled', False)),
                              'execution_profile': identity(),
                              'registered_model_count': sum(getattr(item, 'model', None) is not None for item in comfy.model_management.current_loaded_models),
                              'pid': os.getpid(), 'models_path': str(Path(folder_paths.models_dir).resolve())})


@PromptServer.instance.routes.get('/studio/memory')
async def studio_memory(request):
    from studio.encoder_lifetime import encoder_cache_state
    flags = PromptServer.instance.prompt_queue.get_flags(reset=False)
    loaded = list(comfy.model_management.current_loaded_models)
    gpu_bytes = sum(model.loaded_size() for item in loaded
                    if getattr(item.device, 'type', 'cpu') != 'cpu' and (model := item.model) is not None)
    from .gpu_nodes import identity
    devices=(identity() or {}).get('visible_uuids',[])
    by_uuid={}
    cpu_bytes=0
    cpu_offloaded_estimate=0
    file_backed_estimate=0
    model_rows=[]
    for item in loaded:
        if item.model is None:continue
        size=item.model.loaded_size()
        native=getattr(item.model,'model',None)
        model_rows.append({'type':type(native).__name__, 'cache_id':hex(id(native)),
                           'device':str(item.device), 'loaded_bytes':size, 'weights_bytes':item.model.model_size()})
        if getattr(item.device,'type','cpu')=='cpu':cpu_bytes+=size;continue
        # A GPU loader can retain its offloaded weights in host memory.
        remainder=max(0,item.model.model_size()-size)
        if callable(getattr(item.model, 'is_dynamic', None)) and item.model.is_dynamic():
            file_backed_estimate+=remainder
        else:
            cpu_offloaded_estimate+=remainder
        index=getattr(item.device,'index',None)
        if index is not None and index<len(devices):
            uuid=devices[index];by_uuid[uuid]=by_uuid.get(uuid,0)+size
    live_refs = sum(item.model is not None or (callable(getattr(item, 'real_model', None)) and item.real_model() is not None)
                    for item in loaded)
    return web.json_response({'cache_release': 'drop-before-offload-v1', 'encoders': encoder_cache_state(), 'models':model_rows, 'model_refs': live_refs, 'gpu_loaded_bytes': gpu_bytes,
                              'gpu_by_uuid':by_uuid,'cpu_loaded_bytes':cpu_bytes,'cpu_offloaded_estimate_bytes':cpu_offloaded_estimate,
                              'file_backed_estimate_bytes':file_backed_estimate,
                              'pending': bool(flags.get('unload_models') or flags.get('free_memory'))})


@PromptServer.instance.routes.post('/studio/free')
async def studio_free(request):
    queue = PromptServer.instance.prompt_queue
    # Stock /free ignores an explicit false unload_models flag; its worker then
    # defaults it back to true. Set BOTH flags atomically on the worker queue.
    # No CUDA/model/cache work runs in the HTTP thread.
    with queue.mutex:
        if queue.currently_running or queue.queue:
            return web.json_response({'error': 'Renderer is busy'}, status=409)
        queue.flags.update(free_memory=True, unload_models=False)
        queue.not_empty.notify()
    return web.json_response({'status': 'requested'})


def artifact(project_id, take_id):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", project_id) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", take_id):
        raise ValueError("Invalid Studio project/take id")
    path = (Store(ROOT).project_dir(project_id) / "takes" / take_id).resolve()
    if not path.is_relative_to(ROOT.resolve()):
        raise ValueError("Studio artifact path escaped root")
    return path


class StudioCheckpointLatent:
    """Persist the completed sampler output before either VAE is evaluated."""
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"latent": ("LATENT",), "trim_frames": ("INT",),
                "project_id": ("STRING",), "take_id": ("STRING",)}}
    RETURN_TYPES = ("LATENT", "INT")
    FUNCTION = "save"
    CATEGORY = "MiniMax Studio"

    def save(self, latent, trim_frames, project_id, take_id):
        directory = artifact(project_id, take_id)
        directory.mkdir(parents=True, exist_ok=True)
        partial = directory / 'sample-recovery.partial.safetensors'
        try:
            parts = _streams_from_latent(latent)
            if len(parts) != 2:
                raise ValueError('Expected two H3 latent streams')
            save_file({'video': parts[0].detach().cpu().contiguous(),
                       'audio': parts[1].detach().cpu().contiguous()}, str(partial),
                      metadata={'format': 'studio_sample_recovery_v1', 'trim_frames': str(trim_frames)})
            os.replace(partial, directory / 'sample-recovery.safetensors')
        except Exception:
            # A full disk must not destroy the live in-memory generation.
            import logging
            logging.exception('Could not persist sampler recovery checkpoint')
            try: partial.unlink(missing_ok=True)
            except OSError: pass
        return latent, trim_frames


class StudioLoadCheckpoint:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"project_id": ("STRING",), "take_id": ("STRING",)}}
    RETURN_TYPES = ("LATENT", "INT")
    FUNCTION = "load"
    CATEGORY = "MiniMax Studio"

    def load(self, project_id, take_id):
        from safetensors import safe_open
        import comfy.nested_tensor
        path = artifact(project_id, take_id) / 'sample-recovery.safetensors'
        with safe_open(str(path), framework='pt', device='cpu') as handle:
            metadata = handle.metadata() or {}
            if metadata.get('format') != 'studio_sample_recovery_v1':
                raise ValueError('Invalid sampler recovery checkpoint')
            video, audio = handle.get_tensor('video'), handle.get_tensor('audio')
            trim = int(metadata['trim_frames'])
        return {'samples': comfy.nested_tensor.NestedTensor((video, audio))}, trim


class StudioReferenceImage:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"project_id": ("STRING",), "asset_id": ("STRING",)},
                "optional": {"width": ("INT", {"default": 0, "min": 0, "max": 4096}),
                             "height": ("INT", {"default": 0, "min": 0, "max": 4096}),
                             "expected_aspect": ("STRING", {"default": ""})}}

    RETURN_TYPES = ("IMAGE",)
    FUNCTION = "load"
    CATEGORY = "MiniMax Studio"

    def load(self, project_id, asset_id, width=0, height=0, expected_aspect=''):
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", asset_id):
            raise ValueError("Invalid asset id")
        folder = artifact(project_id, "unused").parent.parent / "assets"
        meta = json.loads((folder / (asset_id + ".json")).read_text("utf-8"))
        from studio.media_inputs import asset_path
        from studio.storage import Store
        path = asset_path(Store(ROOT), project_id, meta)
        with Image.open(path) as source:
            source = ImageOps.exif_transpose(source).convert("RGB")
            if width or height or expected_aspect:
                from studio.resolution import matches_aspect
                if not 0 < width <= 4096 or not 0 < height <= 4096 or not matches_aspect(*source.size, expected_aspect):
                    raise ValueError('Keyframe aspect mismatch; prepare source aspect, crop or pad before rendering')
                # H3 stretches its first-frame input. Supply the exact canvas
                # using uniform scaling + only grid-rounding borders instead.
                source = ImageOps.pad(source, (width, height), method=Image.Resampling.LANCZOS, color=(0, 0, 0))
            else:
                source.thumbnail((2048, 2048))
            result = torch.from_numpy(np.asarray(source).copy().astype(np.float32) / 255.0).unsqueeze(0)
        return (result,)


class StudioContinuation:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"conditioning": ("CONDITIONING",), "latent": ("LATENT",), "vae": ("VAE",), "audio_vae": ("VAE",),
                             "project_id": ("STRING",), "previous_take_id": ("STRING", {"default": ""}),
                             "mode": (["none", "guide", "masked_av"],), "context_frames": ([5, 22, 39, 56],)}}

    RETURN_TYPES = ("CONDITIONING", "LATENT", "INT")
    RETURN_NAMES = ("conditioning", "latent", "trim_frames")
    FUNCTION = "apply"
    CATEGORY = "MiniMax Studio"

    def apply(self, conditioning, latent, vae, audio_vae, project_id, previous_take_id, mode, context_frames):
        if mode == "none" or not previous_take_id:
            return conditioning, latent, 0
        checkpoint = artifact(project_id, previous_take_id) / "context.safetensors"
        data = load_file(str(checkpoint))
        previous = {"samples": [data["video"], data["audio"]]}
        frames = data["tail"]
        if mode == "masked_av":
            cond, target, trim = apply_masked_prefix(conditioning=conditioning, vae=vae, latent=latent,
                previous_frames=frames, context_length=int(context_frames), crop="center", previous_latent=previous, audio_vae=audio_vae)
            return cond, target, trim
        cond, trim = MiniMaxH3MotionContext().apply(conditioning=conditioning, latent=latent, vae=vae, context_frames=frames,
            context_length=int(context_frames), encode_mode="video", anchor_mode="head", crop="center",
            audio_context_length=int(context_frames), audio_mode="timeline", context_latent=previous)
        return cond, latent, trim


class StudioSaveTake:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"images": ("IMAGE",), "audio": ("AUDIO",), "latent": ("LATENT",),
                             "trim_frames": ("INT",), "project_id": ("STRING",), "take_id": ("STRING",)},
                "optional": {"decode_info": ("STRING", {"default": ""})}}

    RETURN_TYPES = ("STRING",)
    FUNCTION = "save"
    OUTPUT_NODE = True
    CATEGORY = "MiniMax Studio"

    def save(self, images, audio, latent, trim_frames, project_id, take_id, decode_info=""):
        directory = artifact(project_id, take_id)
        directory.mkdir(parents=True, exist_ok=True)
        if (directory / "complete.json").exists():
            raise ValueError("Completed takes are immutable; use a new take id")
        parts = _streams_from_latent(latent)
        sampled_frames = video_frames(int(parts[0].shape[2]))
        request, _ = _read_small_json(directory / "request.json")
        config = request.get("config", {})
        spec = config.get("render_spec", {})
        crop = spec.get("source_crop")
        edit_boundary = spec.get('edit_boundary')
        if edit_boundary:
            start,end = edit_boundary['start'],edit_boundary['end']
            one_sided = edit_boundary.get('policy') == 'studio-edit-one-sided-context-v1'
            valid_bounds = (start == 22 and end == sampled_frames) if one_sided else (0 < start < end < sampled_frames)
            if (decode_info or sampled_frames != edit_boundary['sampled_frames'] or len(images) != sampled_frames
                    or not valid_bounds or start >= end or end-start != spec['timing']['delivered_frames']):
                raise ValueError('Edit decode budget differs from immutable request')
            delivered = images[start:end]
            sr = int(audio['sample_rate'])
            sample_start = round(start*sr/24)
            sample_count = round((end-start)*sr/24)
            cropped_audio = audio['waveform'][...,sample_start:sample_start+sample_count]
            missing = sample_count - int(cropped_audio.shape[-1])
            # H3 audio uses a 40 Hz token grid; its nearest native length can
            # end slightly before the video. Preserve every decoded sample and
            # pad only the bounded tail, as in native continuation decoding.
            if one_sided and 0 < missing <= (sr + 39) // 40:
                cropped_audio = torch.nn.functional.pad(cropped_audio, (0, missing))
            else:
                missing = 0
            sound = {**audio,'waveform':cropped_audio}
            decode = {'schema':'studio.decode_result.v1','policy':('studio-edit-one-sided-context-v1' if one_sided else 'studio-edit-two-sided-context-v1'),
                      'crop':edit_boundary,'native_continuation_available':False}
            if missing:
                decode['audio_padded_samples'] = missing
        elif crop:
            if decode_info or sampled_frames != spec['timing']['sampled_frames'] or len(images) != sampled_frames:
                raise ValueError('Source-edit decode budget differs from immutable request')
            start, end = crop['start'], crop['end']
            if not 0 <= start < end <= sampled_frames or end-start != spec['timing']['delivered_frames']:
                raise ValueError('Invalid source-edit crop')
            delivered = images[start:end]
            context = crop['context']
            overlap = images[-context:] if crop['side'] == 'intro' else images[:context]
            pixels = overlap.detach().float().cpu().clamp(0, 1).mul(255).round().to(torch.uint8).numpy()
            (directory / 'source-overlap.rgb').write_bytes(pixels.tobytes())
            from studio.storage import atomic_json
            atomic_json(directory / 'source-overlap.json', {'frames': context, 'width': int(images.shape[2]),
                'height': int(images.shape[1]), 'side': crop['side'], 'sampled_frames': sampled_frames,
                'source_asset_id': spec['input_contract']['source_video']['id'], 'policy': 'same-frame-codec-overlap-v1'})
            sr = int(audio['sample_rate'])
            sound = {**audio, 'waveform': audio['waveform'][..., round(start*sr/24):round(end*sr/24)]}
            trim_frames = crop['context']
            decode = {'schema': 'studio.decode_result.v1', 'policy': 'studio-source-crop-v1',
                      'crop': crop, 'native_continuation_available': False}
        else:
            decode = validate_decode_assignment(
                decode_info, config, sampled_frames, trim_frames, len(images),
                int(audio["waveform"].shape[-1]), int(audio["sample_rate"]))
        if crop or edit_boundary:
            pass
        elif decode_info:
            delivered, sound = images, audio
        else:
            delivered, sound, _, _ = MiniMaxH3LoopTrim().trim(images, trim_frames, audio, 24.0, True, 0)
            decode = {"schema": "studio.decode_result.v1", "policy": "studio-independent-trim-v1",
                      "endpoint": endpoint_mapping(sampled_frames), "seam_shift": 0}
        expected_samples = round(len(delivered) * int(sound["sample_rate"]) / 24)
        if spec.get('generation_mode') == 'edit' and not edit_boundary:
            count = spec['edit_source']['frames']
            if not 48 <= count <= len(delivered) or sampled_frames != spec['timing']['sampled_frames']:
                raise ValueError('Video edit duration does not match pinned source')
            delivered = delivered[:count]
            sound = {**sound, 'waveform': sound['waveform'][..., :round(count*int(sound['sample_rate'])/24)]}
            expected_samples = round(count*int(sound['sample_rate'])/24)
            decode = {'schema': 'studio.decode_result.v1', 'policy': 'studio-video-edit-v1',
                      'native_continuation_available': False, 'source_take_id': spec['edit_source']['take_id']}
        if int(sound["waveform"].shape[-1]) != expected_samples:
            raise ValueError("Decoded audio does not match delivered video duration")
        temporary_latent = directory / "context.partial.safetensors"
        save_file({"video": parts[0].detach().cpu().contiguous(), "audio": parts[1].detach().cpu().contiguous(),
                   "tail": delivered[-56:].detach().cpu().clone().contiguous()}, str(temporary_latent),
                  metadata={"format": "minimax_studio_context_v1", "fps": "24", "trim_frames": str(trim_frames)})
        os.replace(temporary_latent, directory / "context.safetensors")
        waveform = sound["waveform"][0].detach().float().cpu().clamp(-1, 1)
        pcm = (waveform.transpose(0, 1).numpy() * 32767).astype("<i2")
        with wave.open(str(directory / "audio.wav"), "wb") as out:
            out.setnchannels(waveform.shape[0])
            out.setsampwidth(2)
            out.setframerate(int(sound["sample_rate"]))
            out.writeframes(pcm.tobytes())
        count, height, width = delivered.shape[:3]
        target = directory / "video.partial.mp4"
        command = [str(ROOT / "runtime" / "bin" / "ffmpeg.exe"), "-hide_banner", "-loglevel", "error", "-y",
                   "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-r", "24", "-i", "pipe:0",
                   "-i", str(directory / "audio.wav"), "-c:v", "libx264", "-preset", "fast", "-crf", "18",
                   "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(target)]
        with (directory / "encode.log").open("wb") as errors:
            process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errors,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            try:
                for frame in delivered:
                    comfy.model_management.throw_exception_if_processing_interrupted()
                    process.stdin.write((frame[..., :3].detach().float().cpu().clamp(0, 1).numpy() * 255).round().astype(np.uint8).tobytes())
                process.stdin.close()
                if process.wait(timeout=180) != 0:
                    raise RuntimeError("Studio video encoding failed; see take encode.log")
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
        os.replace(target, directory / "video.mp4")
        metadata = {"frames": int(count), "width": int(width), "height": int(height), "fps": 24,
                    "duration": int(count) / 24, "trim_frames": int(trim_frames), "video": "video.mp4", "checkpoint": "context.safetensors", "decode": decode}
        temporary = directory / "complete.partial.json"
        temporary.write_text(json.dumps(metadata), encoding="utf-8")
        os.replace(temporary, directory / "complete.json")
        return {"ui": {"text": [json.dumps(metadata)]}, "result": (str(directory / "video.mp4"),)}


NODE_CLASS_MAPPINGS = {"StudioCheckpointLatent": StudioCheckpointLatent, "StudioLoadCheckpoint": StudioLoadCheckpoint, "StudioReferenceImage": StudioReferenceImage, "StudioContinuation": StudioContinuation, "StudioSaveTake": StudioSaveTake}


class StudioLoadTake:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"project_id": ("STRING",), "take_id": ("STRING",)},
                "optional":{"source_name":(["video.mp4","composite.mp4"],)}}

    RETURN_TYPES = ("IMAGE",)
    FUNCTION = "load"
    CATEGORY = "MiniMax Studio"

    def load(self, project_id, take_id, source_name='video.mp4'):
        folder = artifact(project_id, take_id)
        meta = json.loads((folder / ('composite.json' if source_name=='composite.mp4' else 'complete.json')).read_text("utf-8"))
        width, height, frames = (int(meta[k]) for k in ("width", "height", "frames"))
        command = [str(ROOT / "runtime" / "bin" / "ffmpeg.exe"), "-v", "error", "-i", str(folder / source_name),
                   "-map", "0:v:0", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            raw = process.stdout.read(frames * width * height * 3 + 1)
            if len(raw) != frames * width * height * 3 or process.wait(timeout=30):
                raise ValueError("Take decode length differs from checkpoint metadata")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
        images = torch.from_numpy(np.frombuffer(raw, np.uint8).reshape(frames, height, width, 3).copy()).float().div_(255)
        return (images,)


class StudioSaveInterpolated:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"images": ("IMAGE",), "project_id": ("STRING",), "take_id": ("STRING",), "export_id": ("STRING",),
                             "multiplier": ("INT", {"default": 3, "min": 2, "max": 4}), "fps": ([48, 60, 72, 96],)},
                "optional":{"source_name":(["video.mp4","composite.mp4"],)}}

    RETURN_TYPES = ("STRING",)
    FUNCTION = "save"
    OUTPUT_NODE = True
    CATEGORY = "MiniMax Studio"

    def save(self, images, project_id, take_id, export_id, multiplier, fps, source_name='video.mp4'):
        source = artifact(project_id, take_id)
        # Reuse the ID validator without accessing/creating a take for the export id.
        artifact(project_id, export_id)
        folder = source.parent.parent / "exports" / (export_id + "-work")
        folder.mkdir(parents=True, exist_ok=True)
        meta = json.loads((source / ('composite.json' if source_name=='composite.mp4' else 'complete.json')).read_text("utf-8"))
        if len(images) != (meta["frames"] - 1) * multiplier + 1:
            raise ValueError("Unexpected RIFE frame count")
        output = folder / (take_id + "-rife.mp4")
        temporary = folder / (take_id + "-rife.partial.mp4")
        _, height, width = images.shape[:3]
        command = [str(ROOT / "runtime" / "bin" / "ffmpeg.exe"), "-hide_banner", "-loglevel", "error", "-y",
                   "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-r", str(24 * multiplier), "-i", "pipe:0",
                   "-i", str(source / ('composite.wav' if source_name=='composite.mp4' else 'audio.wav')), "-vf", f"fps={fps}", "-t", str(meta["duration"]),
                   "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p",
                   "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(temporary)]
        with (folder / (take_id + "-rife.log")).open("wb") as log:
            process = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=log, stdout=subprocess.DEVNULL,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            try:
                for index in range(len(images) + multiplier - 1):
                    comfy.model_management.throw_exception_if_processing_interrupted()
                    frame = images[min(index, len(images) - 1)]
                    process.stdin.write((frame[..., :3].detach().float().cpu().clamp(0, 1).numpy() * 255).round().astype(np.uint8).tobytes())
                process.stdin.close()
                if process.wait(timeout=180):
                    raise RuntimeError("RIFE encoding failed")
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
        os.replace(temporary, output)
        return {"ui": {"text": [str(output)]}, "result": (str(output),)}


NODE_CLASS_MAPPINGS.update(StudioLoadTake=StudioLoadTake, StudioSaveInterpolated=StudioSaveInterpolated)

from .extender_nodes import NODE_CLASS_MAPPINGS as EXTENDER_NODE_MAPPINGS
NODE_CLASS_MAPPINGS.update(EXTENDER_NODE_MAPPINGS)
from .media_nodes import NODE_CLASS_MAPPINGS as MEDIA_NODE_MAPPINGS
NODE_CLASS_MAPPINGS.update(MEDIA_NODE_MAPPINGS)
from .strict_reference_node import NODE_CLASS_MAPPINGS as STRICT_REFERENCE_NODE_MAPPINGS
NODE_CLASS_MAPPINGS.update(STRICT_REFERENCE_NODE_MAPPINGS)
from .media_diagnostics import NODE_CLASS_MAPPINGS as MEDIA_DIAGNOSTIC_MAPPINGS
NODE_CLASS_MAPPINGS.update(MEDIA_DIAGNOSTIC_MAPPINGS)
from .audio_node import NODE_CLASS_MAPPINGS as AUDIO_NODE_MAPPINGS
NODE_CLASS_MAPPINGS.update(AUDIO_NODE_MAPPINGS)
from .gpu_nodes import NODE_CLASS_MAPPINGS as GPU_NODE_MAPPINGS
NODE_CLASS_MAPPINGS.update(GPU_NODE_MAPPINGS)
from .deno_nodes import NODE_CLASS_MAPPINGS as DENO_NODE_MAPPINGS
NODE_CLASS_MAPPINGS.update(DENO_NODE_MAPPINGS)
from .torch_settings_node import NODE_CLASS_MAPPINGS as TORCH_NODE_MAPPINGS
NODE_CLASS_MAPPINGS.update(TORCH_NODE_MAPPINGS)

from .preflight import install as _install_preflight
_install_preflight()
from .euler_verified_loaders import NODE_CLASS_MAPPINGS as VERIFIED_LOADER_MAPPINGS
NODE_CLASS_MAPPINGS.update(VERIFIED_LOADER_MAPPINGS)
from .euler_sampler_node import NODE_CLASS_MAPPINGS as EULER_RECOVERY_NODE_MAPPINGS
NODE_CLASS_MAPPINGS.update(EULER_RECOVERY_NODE_MAPPINGS)
from .raw_recovery import node_classes as _raw_recovery_nodes, install as _install_raw_recovery
NODE_CLASS_MAPPINGS.update(_raw_recovery_nodes())
_install_raw_recovery()
from .prompt_diagnostics import install as _install_prompt_diagnostics
_install_prompt_diagnostics(PromptServer.instance, ROOT)

from .preview_node import StudioPreviewSampler
NODE_CLASS_MAPPINGS.update(StudioPreviewSampler=StudioPreviewSampler)
