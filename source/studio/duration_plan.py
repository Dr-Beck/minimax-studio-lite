"""Split the requested OUTPUT clock; H3 context is additional sampling work."""
import math


def split_total(seconds):
    from .storage import StudioError
    if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds < 2:
        raise StudioError('Укажите длительность всего видео от 2 секунд.')
    frames = round(seconds * 24)
    # 22 repeated frames fit alongside <=14 seconds of new action on the
    # 5+17N sampling grid. They are removed by continuation decode, not added
    # to the requested output duration or blended over the original audio.
    count = 1 if frames <= 15 * 24 else math.ceil(frames / (14 * 24))
    if count > 60:
        raise StudioError('Этот сценарий требует больше 60 сцен. Создайте первую часть и используйте «Продолжить фильм», чтобы сохранить всю длительность.')
    # Prefer whole-second scene clocks (40s -> 14+13+13), putting any requested
    # fractional frame remainder in one scene instead of repeating long floats.
    base = (frames // (24 * count)) * 24
    remainder = frames - base * count
    durations = []
    for _ in range(count):
        extra = min(24, remainder)
        durations.append((base + extra) / 24)
        remainder -= extra
    return {'frames': frames, 'seconds': frames / 24, 'context_frames': 22,
            'durations': durations}


def normalize(payload, current=None):
    """Return a copy; legacy/manual API requests retain their existing meaning."""
    from .storage import StudioError
    values = dict(payload)
    mode = values.get('duration_mode', (current or {}).get('duration_mode', 'scenes'))
    if mode not in ('scenes', 'total'):
        raise StudioError('Выберите длительность всего видео или одной сцены.')
    if current and mode == current.get('duration_mode') == 'total' and current.get('total_duration') is not None and values.get('total_duration', current['total_duration']) == current['total_duration']:
        # Saving a take must not repartition an extended film from its old clock.
        values.pop('scene_count', None)
        values.pop('scene_duration', None)
        values['total_duration'] = sum(scene['duration'] for scene in current['scenes'])
        return values, None
    timing_change = current is None or any(k in payload and payload[k] != current.get(k) for k in ('duration_mode', 'total_duration', 'scene_count', 'scene_duration'))
    if mode == 'total' and timing_change:
        plan = split_total(values.get('total_duration', (current or {}).get('total_duration')))
        values.update(scene_count=len(plan['durations']), scene_duration=plan['durations'][0],
                      total_duration=plan['seconds'])
        return values, plan
    return values, None
