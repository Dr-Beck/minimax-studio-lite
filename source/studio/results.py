"""User-facing paths to the single stored copy of each completed video."""
import os
import uuid
import hashlib
from pathlib import Path

from .storage import StudioError, contained
from .shell_open import open_path


class OutputExists(StudioError):
    def __init__(self, target):
        super().__init__(f'Путь экспорта уже занят: {target}', 409)


def result_path(store, project_id, take_id):
    project = store.get(project_id)
    take = next((t for scene in project['scenes'] for t in scene['takes'] if t['id'] == take_id), None)
    if not take:
        raise StudioError('Версия ролика не найдена.', 404)
    folder = contained(store.project_dir(project_id), f'takes/{take_id}')
    return next((folder / name for name in ('full-video.mp4', 'composite.mp4', 'video.mp4') if (folder / name).is_file()), folder / 'video.mp4')


def publish_clip(store, project_id, take_id, **options):
    source = contained(store.project_dir(project_id), f'takes/{take_id}/full-video.mp4')
    if not source.is_file():
        raise StudioError('Ролик ещё не собран.', 409)
    project = store.get(project_id)
    visited = {project_id}
    # A continuation uses the previous take as its input, but exports still
    # belong beside the user's original camera file.
    while project.get('clip_editor', {}).get('parent', {}).get('project_id'):
        parent = project['clip_editor']['parent']['project_id']
        if parent in visited:
            raise StudioError('Повреждена цепочка исходников проекта.', 409)
        visited.add(parent)
        project = store.get(parent)
    original = project.get('clip_editor', {}).get('source', {})
    external = original.get('external_path')
    if original.get('storage_mode') != 'linked' or not external:
        # Legacy browser uploads do not disclose the original directory.
        return publish_path(source, **options)
    original_path = Path(external)
    if not original_path.parent.is_dir():
        raise StudioError('Папка исходного видео недоступна. Результат сохранён в проекте.', 409)
    basename = f'{original_path.stem[:180]} — правка-{take_id[:8]}'
    number = 1
    while True:
        target = original_path.with_name(basename + (f' ({number})' if number > 1 else '') + '.mp4')
        try:
            return publish_copy(source, target, **options)
        except OutputExists:
            number += 1


def publish_take(store, project_id, take_id, **options):
    folder=contained(store.project_dir(project_id), f'takes/{take_id}')
    source=folder/('composite.mp4' if (folder/'composite.mp4').is_file() else 'video.mp4')
    return publish_path(source, **options)


def publish_export(store, project_id, export_id, **options):
    source=contained(store.project_dir(project_id),f'exports/{export_id}.mp4')
    return publish_path(source, **options)


def publish_path(source, *, cancelled=None, progress=None):
    from .media_inputs import check_media_cancel
    check_media_cancel(cancelled)
    if not source.is_file():
        raise StudioError('Готовый файл видео не найден.', 404)
    if progress:
        size = source.stat().st_size
        progress(size, size)
    return source


def publish_copy(source, target, *, cancelled=None, progress=None):
    """Create an explicit independent export without overwriting an existing file."""
    from .media_inputs import check_media_cancel
    check_media_cancel(cancelled)
    target.parent.mkdir(parents=True, exist_ok=True)
    def existing():
        if target.is_symlink() or not target.is_file() or target.samefile(source):
            raise OutputExists(target)
        def digest(path):
            value = hashlib.sha256()
            with path.open('rb') as reader:
                while chunk := reader.read(8 * 1024 * 1024):
                    check_media_cancel(cancelled)
                    value.update(chunk)
            return value.digest()
        if source.stat().st_size != target.stat().st_size or digest(source) != digest(target):
            raise OutputExists(target)
        return target
    if target.exists():
        return existing()
    partial = target.parent / (uuid.uuid4().hex + '.partial')
    try:
        total, copied = source.stat().st_size, 0
        with source.open('rb') as reader, partial.open('xb') as writer:
            while chunk := reader.read(8 * 1024 * 1024):
                check_media_cancel(cancelled)
                writer.write(chunk)
                copied += len(chunk)
                if progress:
                    progress(copied, total)
            writer.flush()
            os.fsync(writer.fileno())
        check_media_cancel(cancelled)
        try:
            if os.name == 'nt':
                os.rename(partial, target)
            else:
                os.link(partial, target)
        except FileExistsError:
            return existing()
    finally:
        partial.unlink(missing_ok=True)
    return target


def open_results(store):
    folder = store.root / 'Output'
    folder.mkdir(exist_ok=True)
    return open_path(folder, root=store.root)


def reveal_take(store, project_id, take_id):
    project = store.get(project_id)
    take = next((t for scene in project['scenes'] for t in scene['takes'] if t['id'] == take_id), None)
    if not take or take.get('status') != 'completed':
        raise StudioError('Выберите готовое видео.', 409)
    folder = contained(store.project_dir(project_id), f'takes/{take_id}')
    source = next((folder / name for name in ('full-video.mp4', 'composite.mp4', 'video.mp4') if (folder / name).is_file()), None)
    if source is None:
        raise StudioError('Файл готового видео не найден.', 404)
    saved = take.get('clip_result', {}).get('saved_path') or take.get('saved_path')
    target = Path(saved) if saved and Path(saved).is_file() else source
    return open_path(target, root=store.root, select=True)


def reveal_export(store, project_id, export_id):
    project = store.get(project_id)
    from .single_film import add_single_films, source_path
    add_single_films(project, store.project_dir(project_id))
    export = next((e for e in project.get('exports', []) if e.get('id') == export_id), None)
    if not export:
        raise StudioError('Выберите собранный фильм.', 404)
    target = source_path(store.project_dir(project_id), export)
    if not target.is_file():
        raise StudioError('Файл фильма не найден.', 404)
    return open_path(target, root=store.root, select=True)
