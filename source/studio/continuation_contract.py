"""Offline contracts for the proposed Extender adapter; no runtime activation.

This module deliberately imports neither torch nor ComfyUI. It plans temporal
coordinates and validates metadata, not pixels or artistic continuity. The
reference grid/pair equations are verified against installed Extender helpers
by tests/test_continuation_contract.py without importing that node package.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from fractions import Fraction
from typing import Mapping

from .take_dependencies import uses_previous, needs_previous
from .storage import StudioError


FPS = 24
CONTEXT_CHOICES = (5, 22, 39, 56)


def _positive_int(value, name):
    if type(value) is not int or value < 1:
        raise StudioError(f"{name}: требуется положительное целое число.")
    return value


def video_tokens(frames):
    _positive_int(frames, "Кадры H3")
    if frames < 5 or (frames - 5) % 17:
        raise StudioError("Число кадров H3 должно соответствовать сетке 5 + 17 × N.")
    return 2 + 5 * ((frames - 5) // 17)


def video_frames(tokens):
    _positive_int(tokens, "Временные блоки H3")
    if tokens < 2 or (tokens - 2) % 5:
        raise StudioError("Некорректная временная сетка видеолатента H3.")
    return 5 + 17 * ((tokens - 2) // 5)


def _span(tokens):
    # Span starting at cycle zero, including partial five-token cycles.
    return (tokens // 5) * 17 + sum((1, 4, 4, 4, 4)[:tokens % 5])


def audio_tokens(frames):
    video_tokens(frames)
    # Native nodes_minimax_h3.temporal_shape uses nearest, not ceiling.
    return round(Fraction(frames * 5, 3))


def endpoint_mapping(sampled_frames, seam_shift=0):
    video_tokens(sampled_frames)
    if type(seam_shift) is not int or seam_shift not in (-2, -1, 0):
        raise StudioError("Неизвестный сдвиг конца принятого дубля.")
    return {"schema": "studio.sampled_endpoint.v1", "sampled_frames": sampled_frames,
            "delivered_end_frame_exclusive": sampled_frames + seam_shift, "seam_shift": seam_shift}


def require_native_endpoint(mapping, sampled_frames):
    """Strict initial policy: never extend a shifted or unknown displayed end.

    Endpoint metadata must come from a verified DecodeResult or an explicit
    legacy adapter, never from this helper guessing missing historical fields.
    """
    expected = endpoint_mapping(sampled_frames)
    if not isinstance(mapping, Mapping) or any(mapping.get(key) != value for key, value in expected.items()):
        raise StudioError("Конец принятого видео не подтверждён как конец исходного латента. Нужно согласованное декодирование; скрытое продолжение запрещено.", 409)
    if any(type(mapping[key]) is not int for key in ("sampled_frames", "delivered_end_frame_exclusive", "seam_shift")):
        raise StudioError("Некорректные координаты конца исходного дубля.", 409)


@dataclass(frozen=True)
class PairDecodePlan:
    schema: str
    previous_frames: int
    sampled_frames: int
    context_frames: int
    previous_tail_start_t: int
    context_tokens: int
    keyframe_offsets: tuple[int, ...]
    next_decode_start_t: int
    warmup_frames: int
    decode_frames: int
    crop_start: int
    crop_end: int
    delivered_frames: int
    audio_context_tokens: int
    audio_tail_overhang: str
    endpoint: dict

    def to_dict(self):
        return asdict(self)


def plan_extender_pair(previous_frames, sampled_frames, context_frames, *, previous_audio_tokens, seam_shift=0):
    """Plan ORIGINAL sampled-latent chaining and joint VAE crop, not RGB reuse.

    sampled_frames INCLUDES the repeated context. seam_shift is an observed
    decoder decision, not a creative preference; 0 is the pre-render plan.
    Audio overhang is recorded exactly; waveform joining is a separate adapter.
    """
    previous_t, next_t = video_tokens(previous_frames), video_tokens(sampled_frames)
    if type(context_frames) is not int or context_frames not in CONTEXT_CHOICES:
        raise StudioError("Контекст Extender: 5, 22, 39 или 56 кадров.")
    trim_t = video_tokens(context_frames)
    if context_frames > previous_frames or context_frames >= sampled_frames:
        raise StudioError("Недостаточно кадров для контекста или продолжение целиком состоит из контекста.")
    tail_start = previous_t - trim_t
    decode_start = trim_t - (5 if trim_t >= 7 else 0)
    warmup = context_frames - _span(decode_start)
    if tail_start % 5 or (previous_t - decode_start) % 5:
        raise StudioError("Фаза временной сетки продолжения не совпадает с исходным дублем.")
    total = video_frames(previous_t + next_t - decode_start)
    if total != previous_frames + sampled_frames - _span(decode_start):
        raise StudioError("Не сошлась длина совместного декодирования.")
    if type(seam_shift) is not int or seam_shift not in (-2, -1, 0) or -seam_shift > warmup:
        raise StudioError("Смещение стыка выходит за подтверждённый запас декодирования.")
    start = previous_frames + warmup + seam_shift
    delivered = sampled_frames - context_frames
    if start < previous_frames or start + delivered > total:
        raise StudioError("Обрезка продолжения выходит за границы совместного декодирования.")
    _positive_int(previous_audio_tokens, "Временные блоки аудио")
    overhang = Fraction(previous_audio_tokens) - Fraction(previous_frames * 5, 3)
    if previous_audio_tokens != audio_tokens(previous_frames):
        # Preserve native signed roundoff (-1/3, 0, +1/3), unlike Extender's
        # legacy assumption that every native audio grid was rounded upward.
        raise StudioError("Аудиоконтекст несовместим с временной сеткой исходного H3-дубля.")
    return PairDecodePlan(
        "studio.extender_pair.v1", previous_frames, sampled_frames, context_frames,
        tail_start, trim_t, tuple(_span(i) for i in range(trim_t)), decode_start,
        warmup, total, start, start + delivered, delivered,
        audio_tokens(context_frames), str(overhang), endpoint_mapping(sampled_frames, seam_shift),
    )


def validate_source_take(project: Mapping, scene_index: int, *, width: int, height: int, context_frames: int, require_endpoint=True):
    """Resolve the accepted predecessor and refuse ambiguous or stale metadata.

    This validates project metadata only. Artifact existence/checksums and
    checkpoint tensor headers must additionally be verified by the IO adapter.
    Never substitute the latest preview, an export, or an upscaled video.
    """
    scenes = project.get("scenes", [])
    if type(scene_index) is not int or not 0 < scene_index < len(scenes):
        raise StudioError("Для продолжения нужна предшествующая сцена.")
    _positive_int(width, "Ширина")
    _positive_int(height, "Высота")
    if type(context_frames) is not int or context_frames not in CONTEXT_CHOICES:
        raise StudioError("Некорректная длина контекста.")
    previous_scene = scenes[scene_index - 1]
    selected = previous_scene.get("accepted_take_id")
    matches = [take for take in previous_scene.get("takes", []) if take.get("id") == selected and selected]
    if len(matches) != 1:
        raise StudioError("Принятый исходный дубль не найден однозначно.", 409)
    source = matches[0]
    if source.get("status") != "completed" or source.get("stale"):
        raise StudioError("Предыдущий принятый дубль не готов или устарел.", 409)
    config = source.get("config", {})
    _positive_int(config.get('width'), 'Ширина исходного дубля')
    _positive_int(config.get('height'), 'Высота исходного дубля')
    # The renderer explicitly VAE-encodes resized video context when needed.
    # Artifact headers must still match the source's own dimensions.
    frames = config.get("frames")
    video_tokens(frames)
    if require_endpoint:
        decode = source.get("decode", {})
        require_native_endpoint(decode.get("endpoint") if isinstance(decode, Mapping) else None, frames)
    trim = config.get("context_frames", 0)
    if type(trim) is not int or trim not in (0, *CONTEXT_CHOICES) or frames - trim < context_frames:
        raise StudioError("У принятого дубля недостаточно собственных кадров для выбранного контекста.", 409)
    if scene_index > 1 and uses_previous(config):
        expected = scenes[scene_index - 2].get("accepted_take_id")
        if not expected or config.get("previous_take_id") != expected:
            raise StudioError("Цепочка исходных дублей изменилась; продолжение требует пересъёмки.", 409)
    return source
