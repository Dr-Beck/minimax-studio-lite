"""Studio adapter for original sampled AV guides and adjacent-pair decoding.

Adapted temporal algorithm: installed ComfyUI_MiniMax_H3_Extender
motion_context_ram.py / motion_context_disk.py (2026-09-10 source hashes are
recorded in docs/CONTINUATION_OFFLINE_CONTRACT.md). See docs/extender-notices.
Studio changes: native API only, signed audio rounding, shift=0 endpoint policy,
no global patches/cache owner, explicit decode metadata and bounded audio pad.
Tensor operations are injected; importing this module does not import torch.
"""
from __future__ import annotations

from fractions import Fraction
import json
import math

from .continuation_contract import audio_tokens, plan_extender_pair, video_frames
from .storage import StudioError


def _validate_av(video, audio):
    if len(video.shape) != 5 or tuple(video.shape[:2]) != (1, 24):
        raise StudioError("Ожидается исходный видеолатент H3 [1,24,T,H,W].")
    if len(audio.shape) != 4 or tuple(audio.shape[:3]) != (1, 32, 2):
        raise StudioError("Ожидается исходный аудиолатент H3 [1,32,2,T].")
    frames = video_frames(int(video.shape[2]))
    if int(audio.shape[-1]) != audio_tokens(frames):
        raise StudioError("Видеолатент и аудиолатент относятся к разной временной сетке.")
    return frames


def merge_endpoint_guides(conditioning, context_guides, sampled_frames, context_frames, *, preserve_endpoint=False):
    """Keep the explicit final image guide and append native AV context guides.

    Each conditioning branch has its own metadata; never overwrite existing
    references or mutate the input. Endpoint mode accepts only one single-frame
    image at the actual last sampled frame, outside the carried head.
    """
    result = []
    for embedding, extra in conditioning:
        prior = extra.get('minimax_keyframes') or []
        if preserve_endpoint:
            if (len(prior) != 1 or prior[0].get('resolved_frame_index') != sampled_frames - 1
                    or sampled_frames - 1 < context_frames or 'audio_latent' in prior[0]
                    or getattr(prior[0].get('latent'), 'ndim', len(getattr(prior[0].get('latent'), 'shape', ()))) != 5
                    or prior[0]['latent'].shape[2] != 1):
                raise StudioError('Конечный якорь не совпал с последним кадром целевого латента.')
        elif prior:
            raise StudioError('Вход уже содержит keyframe-якоря: нельзя молча заменить их контекстом.')
        metadata = extra.copy()
        metadata['minimax_keyframes'] = list(prior) + list(context_guides)
        result.append([embedding, metadata])
    return result


def native_guides(source_video, source_audio, target_video, target_audio, context_frames, *, ops, video_context=None):
    """Return copied guide blocks and exact coordinates; target is untouched."""
    source_frames = _validate_av(source_video, source_audio)
    target_frames = _validate_av(target_video, target_audio)
    context_video = source_video if video_context is None else video_context
    if tuple(context_video.shape[3:]) != tuple(target_video.shape[3:]):
        raise StudioError("Видеоконтекст должен быть подготовлен в разрешении текущего прохода.")
    plan = plan_extender_pair(source_frames, target_frames, context_frames,
                             previous_audio_tokens=int(source_audio.shape[-1]))
    if video_context is not None and tuple(video_context.shape[:3]) != (1, 24, plan.context_tokens):
        raise StudioError('Изменение размера контекста нарушило временную сетку H3.')
    guides = []
    h, w = map(int, target_video.shape[3:])
    for n, offset in enumerate(plan.keyframe_offsets):
        start = plan.previous_tail_start_t + n
        block = context_video[:, :, start:start + 1].clone() if video_context is None else video_context[:, :, n:n + 1].clone()
        if h % 2 or w % 2:
            block = ops.nn.functional.pad(block, (0, w % 2, 0, h % 2))
        guides.append({"resolved_frame_index": offset, "latent": block})
    audio_tail = source_audio[..., -plan.audio_context_tokens:].clone()
    # Keep both native roundings on their original timelines.  Rounding the
    # relative position again loses up to half an audio token of phase.
    audio_start_token = int(source_audio.shape[-1]) - plan.audio_context_tokens
    video_tail_audio_coordinate = Fraction((source_frames - context_frames) * 5, 3)
    relative_audio_tokens = Fraction(audio_start_token) - video_tail_audio_coordinate
    start_frame = relative_audio_tokens * Fraction(3, 5)
    guides.append({"resolved_frame_index": float(start_frame), "audio_latent": audio_tail})
    placement = {"schema": "studio.native_guides.v1", "video_offsets": list(plan.keyframe_offsets),
                 "source_video_start_token": plan.previous_tail_start_t,
                 "audio_tokens": plan.audio_context_tokens, "audio_start_frame": str(start_frame),
                 "source_audio_start_token": audio_start_token,
                 "source_audio_phase_tokens": str(relative_audio_tokens)}
    return guides, placement


def join_pair_latents(previous_video, previous_audio, current_video, current_audio, context_frames, *, ops):
    previous_frames = _validate_av(previous_video, previous_audio)
    current_frames = _validate_av(current_video, current_audio)
    if tuple(previous_video.shape[3:]) != tuple(current_video.shape[3:]):
        raise StudioError("Геометрия латентов пары различается.")
    plan = plan_extender_pair(previous_frames, current_frames, context_frames,
                             previous_audio_tokens=int(previous_audio.shape[-1]), seam_shift=0)
    video = ops.cat((previous_video, current_video[:, :, plan.next_decode_start_t:]), dim=2)
    wanted_audio_t = audio_tokens(plan.decode_frames)
    audio_start_t = int(previous_audio.shape[-1]) + int(current_audio.shape[-1]) - wanted_audio_t
    if not 0 <= audio_start_t < int(current_audio.shape[-1]):
        raise StudioError("Неверное начало аудиоконтекста совместного декодирования.")
    audio = ops.cat((previous_audio, current_audio[..., audio_start_t:]), dim=-1)
    if video_frames(int(video.shape[2])) != plan.decode_frames or int(audio.shape[-1]) != wanted_audio_t:
        raise StudioError("Совместный латент не совпал с расчётом временной сетки.")
    return video, audio, plan, audio_start_t


def audio_crop_plan(plan, sample_rate):
    if type(sample_rate) is not int or not 8000 <= sample_rate <= 192000:
        raise StudioError("Неизвестная частота декодированного звука.")
    start = round(Fraction(plan.crop_start * sample_rate, 24))
    count = round(Fraction(plan.delivered_frames * sample_rate, 24))
    return {"start_sample": start, "end_sample": start + count, "samples": count,
            "sample_rate": sample_rate, "timeline": "pair_decode_24fps"}


def validate_pair_delivery(metadata, sampled_frames, context_frames, delivered_frames, audio_samples, sample_rate,
                           *, expected_parent_take_id=None, expected_previous_frames=None, expected_previous_trim=None):
    """Verify the pair node's receipt before saving already-trimmed media."""
    if (not isinstance(metadata, dict) or metadata.get("schema") != "studio.decode_result.v1"
            or metadata.get("policy") != "extender-pair-native-v1-shift0" or metadata.get("seam_shift") != 0):
        raise StudioError("Неизвестный результат совместного декодирования.")
    pair = metadata.get("pair")
    if not isinstance(pair, dict):
        raise StudioError("Нет точных координат совместного декодирования.")
    previous_frames = pair.get("previous_frames")
    if expected_parent_take_id is not None and metadata.get("parent_take_id") != expected_parent_take_id:
        raise StudioError("Результат продолжения относится к другому исходному дублю.")
    if expected_previous_frames is not None and previous_frames != expected_previous_frames:
        raise StudioError("Длина исходного дубля не совпала с зафиксированным заданием.")
    gain = metadata.get("audio_timeline_gain")
    gain_limit = 10.0 ** (12.0 / 20.0)
    if (metadata.get("audio_seam_correction") != "accepted-pcm-rms-v1"
            or type(gain) not in (int, float) or not math.isfinite(gain)
            or not 1.0 / gain_limit <= gain <= gain_limit
            or (expected_previous_trim is not None and metadata.get("previous_trim_frames") != expected_previous_trim)):
        raise StudioError("Звук продолжения не привязан к PCM принятого дубля.")
    expected = plan_extender_pair(previous_frames, sampled_frames, context_frames,
                                 previous_audio_tokens=audio_tokens(previous_frames))
    normalized_plan = json.loads(json.dumps(expected.to_dict()))
    if pair != normalized_plan or metadata.get("endpoint") != expected.endpoint:
        raise StudioError("Результат декодирования расходится с исходным frame budget.")
    expected_audio = audio_crop_plan(expected, sample_rate)
    if (metadata.get("audio_crop") != expected_audio or delivered_frames != expected.delivered_frames
            or audio_samples != expected_audio["samples"]):
        raise StudioError("Готовые кадры/звук расходятся с обрезкой; повторное удаление контекста запрещено.")


def validate_decode_assignment(decode_info, config, sampled_frames, context_frames,
                               delivered_frames, audio_samples, sample_rate):
    """Bind a renderer receipt to the immutable request before writing files."""
    if not isinstance(config, dict):
        raise StudioError("Нет зафиксированного задания дубля.")
    spec = config.get("render_spec", {})
    timing = spec.get("timing", {}) if isinstance(spec, dict) else {}
    if timing and (timing.get("sampled_frames") != sampled_frames or timing.get("context_frames") != context_frames):
        raise StudioError("Кадровый бюджет результата не совпал с заданием.")
    policy = spec.get("decode_policy", "studio-independent-trim-v1") if isinstance(spec, dict) else "studio-independent-trim-v1"
    native = policy == "extender-pair-native-v1-shift0"
    if native != bool(decode_info):
        raise StudioError("Режим декодирования результата не совпал с заданием; скрытая повторная обрезка запрещена.")
    if not native:
        return None
    try:
        metadata = json.loads(decode_info)
    except (TypeError, ValueError) as exc:
        raise StudioError("Движок вернул повреждённый отчёт о продолжении.") from exc
    pin = config.get("source_pin", {})
    pin_header = pin.get("header", {}) if isinstance(pin, dict) else {}
    parent = spec.get("parent_take_id")
    previous_frames = pin_header.get("sampled_frames") if isinstance(pin_header, dict) else None
    previous_trim = pin_header.get("trim_frames") if isinstance(pin_header, dict) else None
    if not isinstance(parent, str) or not parent or type(previous_frames) is not int or type(previous_trim) is not int:
        raise StudioError("В задании нет точных координат исходного дубля.")
    validate_pair_delivery(
        metadata, sampled_frames, context_frames, delivered_frames, audio_samples, sample_rate,
        expected_parent_take_id=parent, expected_previous_frames=previous_frames,
        expected_previous_trim=previous_trim)
    if (not isinstance(pin, dict) or pin.get("take_id") != parent
            or config.get("previous_take_id") != parent):
        raise StudioError("Исходник результата не совпал с зафиксированным родителем.")
    return metadata


def _stable_audio_level(waveform, sample_rate, *, ops):
    samples = int(waveform.shape[-1])
    edge = min(round(sample_rate / 10), max(0, samples // 4))
    section = waveform[..., edge:samples - edge] if samples - 2 * edge >= max(32, round(sample_rate / 4)) else waveform
    level = float(ops.std(section.detach().float()).item())
    return level if math.isfinite(level) and level >= 1.0e-5 else None


def match_accepted_audio_gain(accepted, pair_previous, sample_rate, *, ops):
    """Match the re-decoded parent interval to its immutable accepted PCM."""
    common = min(int(accepted.shape[-1]), int(pair_previous.shape[-1]))
    if common < max(32, round(sample_rate / 4)):
        return 1.0
    reference_level = _stable_audio_level(accepted[..., -common:], sample_rate, ops=ops)
    candidate_level = _stable_audio_level(pair_previous[..., -common:], sample_rate, ops=ops)
    if reference_level is None or candidate_level is None:
        return 1.0
    limit = 10.0 ** (12.0 / 20.0)
    return max(1.0 / limit, min(limit, reference_level / candidate_level))


def decode_pair(previous_video, previous_audio, current_video, current_audio, context_frames, video_vae, audio_vae, *,
                accepted_audio, accepted_sample_rate, previous_trim_frames, ops):
    video, audio_latent, plan, audio_start_t = join_pair_latents(
        previous_video, previous_audio, current_video, current_audio, context_frames, ops=ops)
    images = video_vae.decode(video)
    if images.ndim == 5:
        images = images.reshape(-1, *images.shape[-3:])
    if int(images.shape[0]) != plan.decode_frames:
        raise StudioError("VAE вернул другую длину видео; дубль не сохранён.")
    current = images[plan.crop_start:plan.crop_end]
    waveform = audio_vae.decode(audio_latent).movedim(-1, 1)
    if waveform.ndim != 3 or int(waveform.shape[0]) != 1:
        raise StudioError("VAE вернул некорректный аудиопоток.")
    waveform = waveform / (ops.std(waveform, dim=[1, 2], keepdim=True) * 5.0).clamp(min=1.0)
    sr = int(getattr(audio_vae, "audio_sample_rate_output", getattr(audio_vae, "audio_sample_rate", 32000)))
    if int(accepted_sample_rate) != sr:
        raise StudioError("Частота WAV принятого дубля не совпала с декодером H3.")
    if type(previous_trim_frames) is not int or not 0 <= previous_trim_frames < plan.previous_frames:
        raise StudioError("Неизвестна обрезка принятого дубля.")
    previous_start = round(Fraction(previous_trim_frames * sr, 24))
    previous_end = round(Fraction(plan.previous_frames * sr, 24))
    pair_previous = waveform[..., previous_start:previous_end]
    expected_accepted = round(Fraction((plan.previous_frames - previous_trim_frames) * sr, 24))
    if int(accepted_audio.shape[-1]) != expected_accepted:
        raise StudioError("Длина WAV принятого дубля не совпала с его кадрами.")
    gain = match_accepted_audio_gain(accepted_audio, pair_previous, sr, ops=ops)
    crop = audio_crop_plan(plan, sr)
    raw_samples = int(waveform.shape[-1])
    pad = max(0, crop["end_sample"] - raw_samples)
    # Native nearest audio rounding can be slightly shorter than video. Refuse
    # a major decode failure instead of silently manufacturing long silence.
    if pad > (sr + 39) // 40:
        raise StudioError("VAE вернул слишком короткий звук; дубль не сохранён.")
    if pad:
        waveform = ops.nn.functional.pad(waveform, (0, pad))
    sound = {"waveform": waveform[..., crop["start_sample"]:crop["end_sample"]] * gain, "sample_rate": sr}
    result = {"schema": "studio.decode_result.v1", "policy": "extender-pair-native-v1-shift0",
              "endpoint": plan.endpoint, "pair": plan.to_dict(), "audio_crop": crop,
              "audio_decode_start_token": audio_start_t, "audio_raw_samples": raw_samples,
              "audio_padded_samples": pad, "photometric_correction": "none",
              "audio_seam_correction": "accepted-pcm-rms-v1", "audio_timeline_gain": gain,
              "previous_trim_frames": previous_trim_frames, "seam_shift": 0}
    return current, sound, result
