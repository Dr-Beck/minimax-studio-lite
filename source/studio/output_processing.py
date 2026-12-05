"""One saved policy for processing a ready take or assembling a film."""
from .storage import StudioError


def validate(value=None):
    value = {} if value is None else value
    if not isinstance(value, dict) or set(value) - {'rtx', 'fps'}:
        raise StudioError('Некорректные настройки обработки видео.')
    rtx, fps = value.get('rtx', False), value.get('fps', 24)
    if type(rtx) is not bool or type(fps) is not int or fps not in (24, 48, 60, 72, 96):
        raise StudioError('Обработка: RTX включён/выключен; RIFE — 48, 60, 72 или 96 fps.')
    return {'rtx': rtx, 'fps': fps}
