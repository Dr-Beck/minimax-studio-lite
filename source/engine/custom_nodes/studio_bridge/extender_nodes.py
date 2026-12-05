"""Native-only Studio continuation nodes. No upstream cache/server registration."""
from __future__ import annotations
from studio.storage import Store

import inspect
from fractions import Fraction
from comfy.nested_tensor import NestedTensor
import json
from pathlib import Path
import wave

import numpy as np
import torch
from safetensors import safe_open

from studio.native_continuation import decode_pair, native_guides, merge_endpoint_guides, _validate_av
from studio.continuation_contract import video_tokens, video_frames
from studio.render_spec import _read_small_json, verify_source_pin
from studio.storage import StudioError, contained, identifier
from .context.nodes import _streams_from_latent

ROOT = Path(__file__).resolve().parents[3]


def _pinned_source(project_id, take_id, previous_take_id):
    project = Store(ROOT).project_dir(project_id)
    request, _ = _read_small_json(contained(project, f"takes/{identifier(take_id)}/request.json"))
    config = request.get("config", {})
    pin = config.get("source_pin")
    if not isinstance(pin, dict) or pin.get("take_id") != previous_take_id or config.get("previous_take_id") != previous_take_id:
        raise StudioError("Источник рендера не совпадает с подготовленным заданием.", 409)
    header = verify_source_pin(project, pin)
    path = contained(project, f"takes/{identifier(previous_take_id)}/context.safetensors")
    # Do not load the huge auxiliary RGB tail: native mode needs only AV.
    with safe_open(str(path), framework="pt", device="cpu") as checkpoint:
        video = checkpoint.get_tensor("video")
        audio = checkpoint.get_tensor("audio")
    verify_source_pin(project, pin)
    if list(video.shape) != header["shapes"]["video"] or list(audio.shape) != header["shapes"]["audio"]:
        raise StudioError("Размеры загруженного контекста изменились.", 409)
    return video, audio, pin, header


def _accepted_pcm(project_id, previous_take_id, header):
    project = Store(ROOT).project_dir(project_id)
    path = contained(project, f"takes/{identifier(previous_take_id)}/audio.wav")
    try:
        with wave.open(str(path), "rb") as source:
            channels, width, rate, frames = (source.getnchannels(), source.getsampwidth(),
                                              source.getframerate(), source.getnframes())
            if width != 2 or channels not in (1, 2) or not 8000 <= rate <= 192000:
                raise StudioError("Несовместимый PCM принятого дубля.")
            expected = round(int(header["delivered_frames"]) * rate / 24)
            if frames != expected:
                raise StudioError("Длина PCM принятого дубля не совпала с его кадрами.")
            raw = source.readframes(frames)
    except (OSError, wave.Error) as exc:
        raise StudioError("Не удалось прочитать PCM принятого дубля.") from exc
    values = np.frombuffer(raw, dtype="<i2")
    if values.size != frames * channels:
        raise StudioError("Файл PCM принятого дубля оборван.")
    tensor = torch.from_numpy(values.reshape(frames, channels).copy()).transpose(0, 1).unsqueeze(0).float().div_(32767).clamp_(-1, 1)
    return tensor, int(rate)


def resize_video_context(video, target_video, vae):
    """Decode -> area/bicubic resize -> VAE encode; never interpolate latent channels.

    The native temporal grid and audio stay unchanged. Callers may supply only
    the aligned context tail, so 7+1 does not decode the entire preceding shot.
    """
    if tuple(video.shape[3:]) == tuple(target_video.shape[3:]):
        return video
    if vae is None:
        raise StudioError('Для изменения размера контекста нужен видеодекодер H3.')
    width, height = int(target_video.shape[4]) * 16, int(target_video.shape[3]) * 16
    pixels = vae.decode(video)
    if pixels.ndim == 5:
        pixels = pixels.reshape(-1, *pixels.shape[-3:])
    expected = video_frames(int(video.shape[2]))
    if pixels.ndim != 4 or int(pixels.shape[0]) != expected:
        raise StudioError('VAE изменил число кадров при подготовке контекста.')
    channels = pixels[..., :3].movedim(-1, 1).float()
    if height <= channels.shape[2] and width <= channels.shape[3]:
        pixels = torch.nn.functional.interpolate(channels, size=(height, width), mode='area')
    else:
        pixels = torch.nn.functional.interpolate(channels, size=(height, width), mode='bicubic', align_corners=False, antialias=True)
    del channels
    encoded = vae.encode(pixels.movedim(1, -1).clamp(0, 1))
    expected_shape = (*video.shape[:3], *target_video.shape[3:])
    if tuple(encoded.shape) != tuple(expected_shape):
        raise StudioError('VAE изменил временную или пространственную сетку контекста.')
    return encoded.to(device=video.device, dtype=video.dtype)


def _parts(latent):
    if not isinstance(latent, dict) or not isinstance(latent.get('samples'), NestedTensor):
        raise ValueError('Ожидается совместный аудио-видеолатент H3.')
    parts=list(latent['samples'].unbind())
    if len(parts)!=2 or parts[0].ndim!=5 or parts[1].ndim!=4:
        raise ValueError('Ожидаются отдельные видео- и аудиопотоки латента H3.')
    v,a=parts
    return v,a


def _guard_conditioning(conditioning, target_frames, preserve_endpoint):
    if not isinstance(conditioning, (tuple,list)):raise ValueError('Отсутствует conditioning.')
    for branch in conditioning:
        if not isinstance(branch,(tuple,list)) or len(branch)!=2 or not isinstance(branch[1],dict):
            raise ValueError('Некорректные данные conditioning.')
        for anchor in branch[1].get('minimax_keyframes') or []:
            if not isinstance(anchor,dict):raise ValueError('Неизвестный формат якорного кадра.')
            frame=anchor.get('resolved_frame_index')
            if not preserve_endpoint or type(frame) is not int or frame!=target_frames-1 or 'audio_latent' in anchor:
                raise ValueError('Первый или неизвестный якорь несовместим с закреплением контекста; поддерживается конечный кадр.')
            # Comfy represents endpoint either as image [1,H,W,C] or one video latent step.
            image=anchor.get('image'); z=anchor.get('latent')
            if image is not None and (not isinstance(image,torch.Tensor) or image.ndim!=4 or image.shape[0]!=1):
                raise ValueError('Конечное изображение должно содержать один кадр.')
            if z is not None and (not isinstance(z,torch.Tensor) or z.ndim!=5 or z.shape[2]!=1):
                raise ValueError('Латент конечного кадра должен содержать один временной блок.')
            if image is None and z is None:raise ValueError('Нет данных конечного кадра.')


def pin_av22(latent, source_video, source_audio, conditioning, preserve_endpoint=False, video_context=None):
    v,a=_parts(latent)
    if not isinstance(source_video,torch.Tensor) or not isinstance(source_audio,torch.Tensor):raise ValueError('Отсутствуют исходные латенты видео или звука.')
    sv,sa=_parts({'samples':NestedTensor((source_video,source_audio))})
    src_frames,dst_frames=_validate_av(sv,sa),_validate_av(v,a)
    if src_frames<22 or dst_frames<=22:raise ValueError('Недостаточно кадров для контекста и продолжения.')
    tail = sv[:,:,-7:] if video_context is None else video_context
    if tuple(tail.shape)!=(v.shape[0],v.shape[1],7,v.shape[3],v.shape[4]):
        raise ValueError('Размер подготовленного контекста не совпадает с текущим видео.')
    expected_src=round(Fraction(src_frames*5,3))
    _guard_conditioning(conditioning,dst_frames,preserve_endpoint)
    oldmask=latent.get('noise_mask')
    if oldmask is None:vm,am=torch.ones_like(v),torch.ones_like(a)
    elif isinstance(oldmask,NestedTensor):
        m=list(oldmask.unbind())
        if len(m)!=2 or m[0].shape!=v.shape or m[1].shape!=a.shape:raise ValueError('Размер существующих масок не совпадает с аудио- и видеолатентами.')
        vm,am=(m[0].clone(),m[1].clone())
    else:raise ValueError('Существующая маска не содержит отдельные аудио- и видеопотоки.')
    if torch.any(vm[:,:,:7]!=1) or torch.any(am[...,:37]!=1):
        raise ValueError('Начало уже закреплено другой маской; исходная маска сохранена.')
    nv,na=v.clone(),a.clone();nv[:,:,:7]=tail.to(device=v.device,dtype=v.dtype)
    # 22/24s = 36.666... native 40Hz ticks -> 37. Preserve source tail;
    # explicit signed phase below documents the unavoidable grid rounding.
    na[...,:37]=sa[...,-37:].to(device=a.device,dtype=a.dtype)
    vm[:,:,:7]=0;am[...,:37]=0
    result=dict(latent);result['samples']=NestedTensor((nv,na));result['noise_mask']=NestedTensor((vm,am))
    source_start=expected_src-37;phase=Fraction(source_start)-Fraction((src_frames-22)*5,3)
    result['studio_pin_av22']={'context_frames':22,'video_tokens':7,'audio_tokens':37,'source_frames':src_frames,'target_frames':dst_frames,'source_video_start':int(sv.shape[2])-7,'source_audio_start':source_start,'audio_phase_tokens':str(phase)}
    return result


class StudioNativeContinuation:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"conditioning": ("CONDITIONING",), "latent": ("LATENT",),
                             "project_id": ("STRING",), "take_id": ("STRING",), "previous_take_id": ("STRING",),
                             "context_frames": ([5, 22, 39, 56],)}, "optional": {"vae": ("VAE",),
                             "preserve_endpoint": ("BOOLEAN", {"default": False}),
                             "pin_context": ("BOOLEAN", {"default": False})}}

    RETURN_TYPES = ("CONDITIONING", "LATENT", "INT")
    FUNCTION = "apply"
    CATEGORY = "MiniMax Studio"

    def apply(self, conditioning, latent, project_id, take_id, previous_take_id, context_frames, vae=None, preserve_endpoint=False, pin_context=False):
        from comfy.ldm.minimax.model import PackedLayout
        if "frame_count" in inspect.signature(PackedLayout.__init__).parameters:
            raise StudioError("Нужен native H3 keyframe API. Глобальные compatibility-патчи не включаются автоматически.")
        if not preserve_endpoint and any(item[1].get("minimax_keyframes") for item in conditioning):
            raise StudioError("Вход уже содержит keyframe-якоря: нельзя молча заменить их контекстом.")
        source_v, source_a, _, _ = _pinned_source(project_id, take_id, previous_take_id)
        target_v, target_a = _streams_from_latent(latent)
        video_context = None
        if tuple(source_v.shape[3:]) != tuple(target_v.shape[3:]):
            tail = source_v[:, :, -video_tokens(int(context_frames)):]
            video_context = resize_video_context(tail, target_v, vae)
        if pin_context:
            if int(context_frames) != 22:
                raise StudioError('Закрепление контекста поддерживает 22 кадра; выберите guides для другой длины.')
            if latent.get('studio_pin_av22'):
                raise StudioError('Контекст уже закреплён в латенте.')
            try:
                pinned = pin_av22(latent, source_v, source_a, conditioning, bool(preserve_endpoint), video_context)
            except ValueError as exc:
                raise StudioError('Не удалось закрепить контекст: ' + str(exc)) from exc
            pinned['studio_pin_av22']['spatial_policy'] = 'rgb-vae-resize-v1' if video_context is not None else 'original-latent'
            print('[MiniMax Studio] pin context ' + json.dumps(pinned['studio_pin_av22']))
            return conditioning, pinned, 22
        guides, placement = native_guides(source_v, source_a, target_v, target_a, context_frames, ops=torch, video_context=video_context)
        placement['spatial_policy'] = 'rgb-vae-resize-v1' if video_context is not None else 'original-latent'
        placement['source_size'] = [int(source_v.shape[4])*16, int(source_v.shape[3])*16]
        placement['target_size'] = [int(target_v.shape[4])*16, int(target_v.shape[3])*16]
        result = merge_endpoint_guides(conditioning, guides, video_frames(int(target_v.shape[2])),
                                       int(context_frames), preserve_endpoint=preserve_endpoint)
        # Placement is a diagnostic only; the exact source and schema are also
        # present in immutable request/complete records.
        print("[MiniMax Studio] native guides " + json.dumps(placement))
        return result, latent, int(context_frames)


class StudioDecodeContinuation:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"latent": ("LATENT",), "vae": ("VAE",), "audio_vae": ("VAE",),
                             "project_id": ("STRING",), "take_id": ("STRING",), "previous_take_id": ("STRING",),
                             "context_frames": ([5, 22, 39, 56],)}}

    RETURN_TYPES = ("IMAGE", "AUDIO", "STRING")
    RETURN_NAMES = ("images", "audio", "decode_info")
    FUNCTION = "decode"
    CATEGORY = "MiniMax Studio"

    def decode(self, latent, vae, audio_vae, project_id, take_id, previous_take_id, context_frames):
        source_v, source_a, pin, header = _pinned_source(project_id, take_id, previous_take_id)
        if not pin.get("audio_sha256"):
            raise StudioError("Нет зафиксированной PCM-дорожки исходного дубля.")
        accepted_audio, accepted_rate = _accepted_pcm(project_id, previous_take_id, header)
        verify_source_pin(Store(ROOT).project_dir(project_id), pin)
        current_v, current_a = _streams_from_latent(latent)
        resized = tuple(source_v.shape[3:]) != tuple(current_v.shape[3:])
        source_v = resize_video_context(source_v, current_v, vae)
        source_v = source_v.to(device=current_v.device, dtype=current_v.dtype)
        source_a = source_a.to(device=current_a.device, dtype=current_a.dtype)
        accepted_audio = accepted_audio.to(device=current_a.device, dtype=torch.float32)
        images, sound, metadata = decode_pair(
            source_v, source_a, current_v, current_a, context_frames, vae, audio_vae,
            accepted_audio=accepted_audio, accepted_sample_rate=accepted_rate,
            previous_trim_frames=int(header["trim_frames"]), ops=torch)
        metadata["parent_take_id"] = previous_take_id
        metadata['spatial_policy'] = 'rgb-vae-resize-v1' if resized else 'original-latent'
        return images, sound, json.dumps(metadata)


NODE_CLASS_MAPPINGS = {"StudioNativeContinuation": StudioNativeContinuation, "StudioDecodeContinuation": StudioDecodeContinuation}
