"""Narrow native character controls, with whole-photo padding and originals kept."""
import json
from pathlib import Path
import tempfile

from . import refmods
from .media_inputs import IMAGE_EXTENSIONS, INPUT_OPTIONS, run_media
from .storage import StudioError


def dispatch(console, action, pid, data):
    service = console.service
    if action == 'refmod_create':
        return refmods.create(service, data)
    if action == 'refmod_resize':
        return refmods.resize(service, pid, data)
    if action == 'refmod_build':
        return refmods.run(service, pid, data)
    if action == 'refmod_remove_source':
        return refmods.remove(service, pid, data)
    if action in ('refmod_add_video', 'refmod_import'):
        path = Path(data.get('path', '')).expanduser().resolve()
        allowed = ('.mp4', '.mov', '.mkv', '.webm', '.avi', '.m4v') if action == 'refmod_add_video' else ('.safetensors',)
        if not path.is_file() or path.suffix.lower() not in allowed:
            raise StudioError('Выберите существующий файл поддерживаемого формата.')
        with path.open('rb') as handle:
            content = handle.read(refmods.MAX_FILE + 1)
        if not content or len(content) > refmods.MAX_FILE:
            raise StudioError('Пустой файл или больше 256 МиБ.', 413)
        files = {'file': (path.name, content)}
        fields = {'revision': data.get('revision')}
        if action == 'refmod_import':
            if data.get('preview_path'):
                preview = Path(data['preview_path']).expanduser().resolve()
                if not preview.is_file() or preview.suffix.lower() not in IMAGE_EXTENSIONS:
                    raise StudioError('Выберите фотографию для превью.')
                with preview.open('rb') as handle:
                    photo = handle.read(refmods.MAX_FILE + 1)
                if not photo or len(photo) > refmods.MAX_FILE:
                    raise StudioError('Пустое превью или больше 256 МиБ.', 413)
                files['original_file'] = (preview.name, photo)
            return refmods.import_mod(service, pid, fields, files)
        fields.update(crop=json.dumps(data.get('crop', {'mode': 'pad', 'x': 0, 'y': 0, 'width': 1, 'height': 1})),
                      start=data.get('start', 0), frames=data.get('frames', 22))
        return refmods.upload(service, pid, fields, files)
    if action != 'refmod_add_photo':
        raise StudioError('Неизвестное действие персонажа.')
    card = refmods.editable(service, pid, data.get('revision'))
    path = Path(data.get('path', '')).expanduser().resolve()
    if path.suffix.lower() not in IMAGE_EXTENSIONS or not path.is_file():
        raise StudioError('Выберите фотографию PNG, JPG или WebP.')
    with path.open('rb') as handle:
        content = handle.read(refmods.MAX_FILE + 1)
    if not content or len(content) > refmods.MAX_FILE:
        raise StudioError('Пустой файл или больше 256 МиБ.', 413)
    w, h = card['refmod']['width'], card['refmod']['height']
    tmp = console.store.root / 'runtime/tmp'
    tmp.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='character-', dir=tmp) as folder:
        source, prepared = Path(folder) / ('source' + path.suffix.lower()), Path(folder) / 'photo.png'
        source.write_bytes(content)
        run_media(['ffmpeg.exe', '-v', 'error', '-nostdin', *INPUT_OPTIONS, '-i', source,
                   '-vf', f'scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=0x808080,setsar=1',
                   '-frames:v', '1', '-update', '1', prepared], root=console.store.root)
        return refmods.upload(service, pid,
                              {'revision': data['revision'], 'crop': json.dumps({'mode': 'pad', 'x': 0, 'y': 0, 'width': 1, 'height': 1})},
                              {'file': ('photo.png', prepared.read_bytes()), 'original_file': (path.name, content)})
