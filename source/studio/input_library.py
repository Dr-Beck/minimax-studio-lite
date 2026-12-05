"""Content-addressed originals in the visible Input folder; projects own references."""
import copy
import hashlib
import os
from pathlib import Path

from .storage import StudioError, atomic_json, contained, identifier, read_json, uid


class InputAsset:
    def __init__(self, store, input_id):
        self.row = get(store, input_id)
        self.path = contained(store.root / 'Input', self.row['input_path'])

    def __len__(self):
        return self.row['size']


def folder(store):
    value = contained(store.root, 'Input')
    if value.is_symlink() or getattr(value, 'is_junction', lambda: False)():
        raise StudioError('Папка Input заменена внешней ссылкой.', 409)
    value.mkdir(exist_ok=True)
    return value


def index(store):
    return store.data / 'input-library'


def get(store, input_id):
    row = read_json(index(store) / (identifier(input_id) + '.json'))
    if not row or row.get('input_id') != input_id:
        raise StudioError('Файл Input не найден.', 404, code='input_not_found', input_id=input_id)
    path = contained(folder(store), row['input_path'])
    if not path.is_file() or path.stat().st_size != row['size']:
        raise StudioError('Файл Input удалён или изменён. Загрузите актуальную версию.', 409, input_id=input_id)
    stat = path.stat()
    signature = (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino)
    verified = getattr(store, '_verified_inputs', {})
    if verified.get(input_id) != signature:
        with path.open('rb') as source:
            if hashlib.file_digest(source, 'sha256').hexdigest() != input_id:
                raise StudioError('Оригинал Input изменён извне. Загрузите изменённый файл как новую версию.', 409, code='input_changed', input_id=input_id)
        verified[input_id] = signature
        store._verified_inputs = verified
    return row


def publish(store, asset, path, *, move=False):
    """Caller has validated media. Publish original before removing its staging file."""
    from .reference_library import _safe_name
    with store.lock:
        if asset.get('input_id'):
            row = get(store, asset['input_id'])
            if path.resolve() == contained(folder(store), row['input_path']).resolve():
                asset.update(input_path=row['input_path'])
                return asset
        with path.open('rb') as source:
            digest = hashlib.file_digest(source, 'sha256').hexdigest()
        if asset.get('sha256') and asset['sha256'] != digest:
            raise StudioError('Исходный файл изменён после загрузки. Загрузите актуальную версию.', 409, code='input_changed')
        metadata_path = index(store) / (digest + '.json')
        existing = read_json(metadata_path)
        if existing:
            destination = contained(folder(store), existing['input_path'])
            # A missing original can be restored from the newly verified bytes;
            # never overwrite an existing (possibly user-modified) file.
            if not destination.exists():
                if existing.get('input_id') != digest or existing.get('size') != path.stat().st_size:
                    raise StudioError('Метаданные Input не соответствуют исходнику.', 409)
                destination.parent.mkdir(parents=True, exist_ok=True)
                created = False
                try:
                    with destination.open('xb') as target, path.open('rb') as source:
                        created = True
                        import shutil
                        shutil.copyfileobj(source, target, 1024 * 1024)
                except Exception:
                    if created:
                        destination.unlink(missing_ok=True)
                    raise
            existing = get(store, digest)
            row = existing
        else:
            stem, suffix = _safe_name(asset.get('name'), path.suffix)
            relative = {'image': 'Фото', 'video': 'Видео', 'audio': 'Аудио'}[asset['kind']] + '/' + stem + ' — ' + digest[:12] + suffix
            destination = contained(folder(store), relative)
            destination.parent.mkdir(exist_ok=True)
            if destination.exists():
                relative = str(Path(relative).with_name(stem + ' — ' + digest + suffix)).replace('\\', '/')
                destination = contained(folder(store), relative)
            # Exclusive publication never overwrites files placed by the user.
            with destination.open('xb') as target, path.open('rb') as source:
                import shutil
                shutil.copyfileobj(source, target, 1024 * 1024)
            row = {k: copy.deepcopy(asset[k]) for k in ('name', 'kind', 'width', 'height', 'duration', 'has_audio', 'sha256', 'size') if k in asset}
            row.update(input_id=digest, input_path=relative, sha256=digest, size=destination.stat().st_size)
            preview = path.with_name(asset['id'] + '-preview.jpg')
            if preview.is_file():
                import shutil
                thumb = index(store) / (digest + '.jpg')
                thumb.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(preview, thumb)
            atomic_json(metadata_path, row)
        asset.update(input_id=digest, input_path=row['input_path'])
        if move and path.resolve() != destination.resolve():
            path.unlink()
            # Backwards-compatible path for old native graphs, with exactly one
            # physical file on NTFS. Portable filesystems without hardlinks use
            # the metadata resolver instead; never create another byte copy.
            try:
                os.link(destination, path)
            except OSError:
                pass
        return asset


def attach(store, project, source, purpose):
    row = source.row
    kind = row['kind']
    if purpose in ('first_frame', 'last_frame') and kind != 'image' or purpose == 'source_video' and kind != 'video':
        raise StudioError('Назначение не соответствует типу выбранного файла.', 415)
    if project.get('workspace') == 'clip_edit' and kind != 'image' and not project.get('_prepared_video_reference'):
        raise StudioError('Для видеореференса сначала выберите участок.', 409)
    if purpose == 'reference' and sum(a['kind'] == kind for a in project['references']) >= (32 if project.get('workspace') == 'refmod' else 9 if kind == 'image' else 3):
        raise StudioError('Достигнуто число референсов H3 для этого типа.', 409)
    aid = uid()
    extension = Path(row['input_path']).suffix
    asset = {**copy.deepcopy(row), 'id': aid, 'filename': aid + extension,
             'url': f'/media/{project["id"]}/assets/{aid}{extension}'}
    if kind != 'audio':
        asset['preview_url'] = '/api/input/' + row['input_id'] + '/preview'
    atomic_json(store.project_dir(project['id']) / 'assets' / (aid + '.json'), asset)
    try:
        os.link(source.path, store.project_dir(project['id']) / 'assets' / asset['filename'])
    except OSError:
        pass
    return asset


def migrate(store):
    """Import assigned legacy originals. Keep old files for historical consumers."""
    from .media_inputs import asset_path
    warnings = []
    for item in store.list() + store.list(trashed=True):
        try:
            project = store.get(item['id'])
            if project.get('active_job_id'):
                continue
            assets = [*project.get('references', []), *[a for s in project['scenes'] for a in s.get('media', {}).values() if a]]
            for assigned in assets:
                asset = copy.deepcopy(assigned.get('original') or assigned)
                meta = store.project_dir(project['id']) / 'assets' / (asset['id'] + '.json')
                current = read_json(meta, asset)
                if current.get('input_id'):
                    continue
                path = asset_path(store, project['id'], asset)
                if not path.is_file():
                    continue
                publish(store, asset, path)
                atomic_json(meta, {**current, 'input_id': asset['input_id'], 'input_path': asset['input_path']})
        except (StudioError, OSError, KeyError, ValueError) as exc:
            warnings.append(str(exc))
    return list(dict.fromkeys(warnings))


def catalog(store, *, search='', kind=''):
    folder(store)
    warnings = migrate(store)
    items = []
    for path in index(store).glob('*.json'):
        try:
            row = get(store, path.stem)
            if (not kind or row['kind'] == kind) and search.casefold() in row['name'].casefold():
                items.append({**row, 'path': str(contained(folder(store), row['input_path'])),
                              'url': '/api/input/' + row['input_id'] + '/file',
                              'preview_url': '/api/input/' + row['input_id'] + '/preview'})
        except (StudioError, OSError, ValueError):
            continue
    return {'schema': 'studio.input.v1', 'path': str(folder(store)), 'items': items, 'warnings': warnings}


def route(handler, path, method):
    import re
    from urllib.parse import parse_qs, urlsplit
    store = handler.service.store
    if path == '/api/input' and method == 'GET':
        query = parse_qs(urlsplit(handler.path).query)
        handler.send_json(catalog(store, search=query.get('search', [''])[0], kind=query.get('kind', [''])[0]))
        return True
    match = re.fullmatch(r'/api/input/([a-f0-9]{64})/(file|preview)', path)
    if match and method == 'GET':
        row = get(store, match[1])
        target = contained(folder(store), row['input_path'])
        thumb = index(store) / (match[1] + '.jpg')
        handler.file(thumb if match[2] == 'preview' and thumb.is_file() else target, media=True)
        return True
    if path == '/api/input/open' and method == 'POST':
        handler.json_body()
        target = folder(store)
        from .shell_open import open_path
        handler.send_json(open_path(target, root=store.root))
        return True
    if path == '/api/input/reuse' and method == 'POST':
        data = handler.json_body()
        handler.send_json(reuse(handler.service, data), 201)
        return True
    return False


def reuse(service, data):
    from .media_inputs import upload_asset
    pid = data['project_id']
    source = InputAsset(service.store, data['input_id'])
    options = {k: data[k] for k in ('scene_index', 'description', 'upload_id', 'frame_fit', 'video_edit') if k in data}
    asset = upload_asset(service.store, pid, data['revision'], source, source.row['name'], data.get('purpose', 'reference'), **options)
    return {'asset': asset, 'project_id': pid, 'revision': service.store.get(pid)['revision'], 'reused': True}
