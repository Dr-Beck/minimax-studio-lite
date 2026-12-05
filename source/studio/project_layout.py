"""Place idle projects and their videos together, preserving existing media."""
import hashlib
import re
from pathlib import Path

from .storage import StudioError, available_folder, identifier, idea_title, read_json


def _inside(path, parent):
    try:
        return Path(path).resolve().is_relative_to(Path(parent).resolve())
    except (OSError, ValueError, TypeError):
        return False


def linked_sources(store):
    """Do not move a folder or remove an export still linked as an editor source."""
    rows = []
    for row in store.list() + store.list(trashed=True):
        try:
            project = store.get(row['id'])
            source = project.get('clip_editor', {}).get('source', {})
            if source.get('storage_mode') == 'linked' and source.get('external_path'):
                rows.append(Path(source['external_path']))
        except (StudioError, OSError, ValueError, TypeError, AttributeError):
            continue
    return rows


def has_linked_source(store, folder):
    return any(_inside(path, folder) for path in linked_sources(store))


def remap_saved_paths(value, old, new):
    """Only update paths that actually lived inside the folder just moved."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key == 'saved_path' and isinstance(item, str) and _inside(item, old):
                value[key] = str(new / Path(item).resolve().relative_to(old.resolve()))
            else:
                remap_saved_paths(item, old, new)
    elif isinstance(value, list):
        for item in value:
            remap_saved_paths(item, old, new)


def _sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _recorded_outputs(project, folder):
    for scene in project.get('scenes', []):
        for take in scene.get('takes', []):
            take_id = take.get('id', '')
            if not take_id or take.get('status') != 'completed':
                continue
            try:
                identifier(take_id)
            except StudioError:
                continue
            directory = folder / 'takes' / take_id
            result = take.get('clip_result')
            if isinstance(result, dict):
                yield result, directory / 'full-video.mp4', take_id
            else:
                name = 'composite.mp4' if take.get('composite') else 'video.mp4'
                yield take, directory / name, take_id
    for export in project.get('exports', []):
        export_id = export.get('id', '')
        if export_id:
            try:
                identifier(export_id)
            except StudioError:
                continue
            yield export, folder / 'exports' / (export_id + '.mp4'), export_id


def _reconcile_flat_outputs(store, project, folder, linked):
    """Remove only registered, byte-identical old copies; keep altered versions."""
    changed = False
    for record, canonical, media_id in _recorded_outputs(project, folder):
        if record.get('saved_location') == 'source_directory':
            continue
        saved = record.get('saved_path')
        if (not isinstance(saved, str) or not canonical.is_file() or not _inside(canonical, folder)
                or any(part.is_symlink() or getattr(part, 'is_junction', lambda: False)()
                       for part in (canonical, canonical.parent, canonical.parent.parent))):
            continue
        old = Path(saved)
        if media_id[:8] not in old.stem:
            continue
        relocated = old.parent.resolve() != store.named_projects.resolve()
        if relocated:
            if old.parent.name.casefold() != 'output':
                continue
            # The installation may have been moved since saved_path was written.
            # Only a verified identical file in this installation is eligible.
            old = store.named_projects / old.name
            if not old.is_file():
                continue
        if not old.exists():
            record['saved_path'] = str(canonical)
            changed = True
            continue
        if old.is_symlink() or not old.is_file() or any(_inside(path, old) for path in linked):
            continue
        before, original = old.stat(), canonical.stat()
        identical = before.st_size == original.st_size and _sha(old) == _sha(canonical)
        after, current = old.stat(), canonical.stat()
        if ((before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns)
                or (original.st_size, original.st_mtime_ns) != (current.st_size, current.st_mtime_ns)):
            continue
        if relocated and not identical:
            continue
        if identical:
            old.unlink()
            record['saved_path'] = str(canonical)
        else:
            # An edited output is a distinct user version, not a duplicate.
            extra = folder / 'Дополнительные версии'
            extra.mkdir(exist_ok=True)
            destination = extra / old.name
            number = 2
            while destination.exists():
                destination = extra / f'{old.stem} ({number}){old.suffix}'
                number += 1
            old.rename(destination)
            record['saved_path'] = str(destination)
        changed = True
    return changed


def migrate(store, jobs):
    """Move only idle, safe project folders on the same volume; retry on next launch."""
    from .character_library import check
    warnings = []
    with store.lock:
        linked = linked_sources(store)
        paths = [*store.projects.glob('*/project.json'), *store.legacy_named_projects.glob('*/project.json'),
                 *store.named_projects.glob('*/project.json')]
        counts = {}
        for file in paths:
            try:
                value = read_json(file, {})
                pid = identifier(value.get('id'))
                counts[pid] = counts.get(pid, 0) + 1
            except (OSError, ValueError, TypeError, AttributeError, StudioError):
                continue
        for file in paths:
            try:
                project = read_json(file, {})
                pid = project.get('id')
                if not pid or project.get('workspace') == 'refmod':
                    continue
                identifier(pid)
                if counts.get(pid, 0) > 1:
                    warnings.append(f'Проект {pid} найден в нескольких папках; все папки оставлены на месте.')
                    continue
                if project.get('active_job_id') or any(
                    job.get('project_id') == pid and (job.get('status') in ('queued', 'running', 'cancelling')
                        or job.get('status') == 'interrupted' and job.get('submitted'))
                    for job in jobs.values()):
                    continue
                folder = file.parent
                moved = False
                title = str(project.get('title') or '')
                generic = re.fullmatch(r'нов(ый|ое) (проект|фильм)(?:\s*[·(].*)?', title, re.I)
                new_title = bool(generic and project.get('auto_title', True) and str(project.get('idea') or '').strip())
                if new_title:
                    project['title'] = store.unique_title(idea_title(project['idea']), pid)
                if folder.parent != store.named_projects or new_title:
                    if any(_inside(path, folder) for path in linked):
                        warnings.append(f"Папка проекта «{project.get('title', pid)}» пока оставлена на месте: на неё ссылается видеоредактор.")
                        continue
                    check(store.root, folder)
                    for path in folder.rglob('*'):
                        check(store.root, path)
                    store.named_projects.mkdir(exist_ok=True)
                    destination = available_folder(store.named_projects, project.get('title'))
                    folder.rename(destination)
                    remap_saved_paths(project, folder, destination)
                    folder, moved = destination, True
                changed = _reconcile_flat_outputs(store, project, folder, linked)
                if moved or changed:
                    store.save(project, 'project_layout_migrated')
            except (OSError, ValueError, TypeError, AttributeError, StudioError) as error:
                warnings.append(f'Не удалось перенести один проект: {error}. Его файлы сохранены.')
    return warnings
