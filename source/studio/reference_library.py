"""Reusable reference inputs and short-lived grants from the native picker."""
import hashlib
import os
import re
import shutil
import threading
import time
from pathlib import Path

from .storage import StudioError, contained, uid


def _sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _safe_name(name, suffix):
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', Path(str(name or '')).stem).strip(' .')[:100] or 'Референс'
    if stem.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))}:
        stem = 'Референс ' + stem
    return stem, suffix.lower()


def catalog(store):
    """Read-only inventory for the local agent; no copies or model calls."""
    from .media_inputs import asset_path, validate_asset
    items = []
    with store.lock:
        for row in store.list(public=True) + store.list(trashed=True, public=True):
            try:
                project = store.get(row['id'])
            except (StudioError, OSError, ValueError, TypeError):
                continue
            for ref in project.get('references', []):
                try:
                    asset = ref.get('original') if isinstance(ref.get('original'), dict) else ref
                    validate_asset(asset)
                    path = asset_path(store, project['id'], asset)
                    if path.is_file():
                        items.append({'project_id': project['id'], 'project_title': project['title'],
                                      'asset_id': ref['id'], 'name': asset.get('name', path.name),
                                      'kind': asset['kind'], 'path': str(path)})
                except (StudioError, OSError, ValueError, TypeError):
                    continue
    return {'items': items}


def sync(store):
    """Collect previously attached originals without modifying project assets."""
    from .media_inputs import asset_path, validate_asset
    folder = store.root / 'Референсы'
    contained(store.root, 'Референсы')
    if folder.is_symlink() or getattr(folder, 'is_junction', lambda: False)():
        raise StudioError('Папка референсов заменена ссылкой.', 409)
    folder.mkdir(exist_ok=True)
    warnings = []
    with store.lock:
        rows = store.list() + store.list(trashed=True)
        sources = []
        for row in rows:
            try:
                project = store.get(row['id'])
            except (StudioError, OSError, ValueError):
                continue
            for ref in project.get('references', []):
                try:
                    asset = ref.get('original') if isinstance(ref.get('original'), dict) else ref
                    validate_asset(asset)
                    sources.append((asset, asset_path(store, project['id'], asset)))
                except (OSError, ValueError, TypeError, StudioError) as error:
                    warnings.append(f'Не удалось добавить один референс в общую папку: {error}')
    # Copying a long video must not hold the project lock or pause rendering.
    for asset, source in sources:
        try:
            if not source.is_file() or source.is_symlink():
                continue
            before = source.stat()
            sha = _sha(source)
            if asset.get('sha256') and asset['sha256'] != sha:
                warnings.append('Один изменённый референс пропущен; оригинал в проекте сохранён.')
                continue
            stem, suffix = _safe_name(asset.get('name'), source.suffix)
            existing = [path for path in folder.iterdir() if path.is_file() and not path.is_symlink()
                        and path.suffix.lower() == suffix and f' — {sha[:8]}' in path.stem
                        and path.stat().st_size == before.st_size]
            if any(_sha(path) == sha for path in existing):
                continue
            base = f'{stem} — {sha[:8]}'
            target = folder / (base + suffix)
            number = 2
            while target.exists():
                if target.is_file() and not target.is_symlink() and target.stat().st_size == before.st_size and _sha(target) == sha:
                    break
                target = folder / f'{base} ({number}){suffix}'
                number += 1
            if target.exists():
                continue
            partial = folder / (uid() + '.partial')
            try:
                shutil.copyfile(source, partial)
                after = source.stat()
                if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns) or _sha(partial) != sha:
                    raise StudioError('Референс изменился во время сохранения.', 409)
                if os.name == 'nt':
                    os.rename(partial, target)
                else:
                    os.link(partial, target)
            finally:
                partial.unlink(missing_ok=True)
        except (OSError, ValueError, TypeError, StudioError) as error:
            warnings.append(f'Не удалось добавить один референс в общую папку: {error}')
    return folder, list(dict.fromkeys(warnings))


class ReferencePicker:
    def __init__(self, store):
        self.store = store
        self.lock = threading.Lock()
        self.grants = {}

    def choose(self):
        from .file_picker import choose_references
        from .media_inputs import EXTENSIONS
        folder, warnings = sync(self.store)
        paths = choose_references(folder)
        if paths is None:
            return {'cancelled': True, 'files': [], 'warnings': warnings}
        files = []
        with self.lock:
            now = time.monotonic()
            self.grants = {key: value for key, value in self.grants.items() if value['expires'] > now}
            for value in paths:
                path = Path(value).resolve()
                if path.suffix.lower() not in EXTENSIONS or not path.is_file():
                    warnings.append(f'Файл {path.name} не поддерживается или недоступен.')
                    continue
                info = path.stat()
                token = uid()
                self.grants[token] = {'path': path, 'size': info.st_size, 'mtime_ns': info.st_mtime_ns, 'expires': now + 600}
                files.append({'token': token, 'name': path.name, 'size': info.st_size})
        return {'cancelled': False, 'files': files, 'warnings': list(dict.fromkeys(warnings))}

    def selected(self, token):
        with self.lock:
            grant = self.grants.get(token)
            if not grant or grant['expires'] <= time.monotonic():
                raise StudioError('Выбор файлов устарел. Выберите референсы снова.', 404)
            path = grant['path']
            try:
                info = path.stat()
            except OSError as error:
                raise StudioError('Выбранный файл больше недоступен.', 404) from error
            if (info.st_size, info.st_mtime_ns) != (grant['size'], grant['mtime_ns']):
                raise StudioError('Выбранный файл изменился. Выберите его снова.', 409)
            return path
