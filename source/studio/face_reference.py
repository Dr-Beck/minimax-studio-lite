"""Freeze a face identity source from the selected take, never the current scene."""
import shutil
import math

from .storage import StudioError, atomic_json, read_json, identifier, contained
from .media_inputs import asset_path, validate_asset
from .take_edit import digest


def choices(request):
    contract = request.get('config', {}).get('render_spec', {}).get('input_contract', {})
    mods = contract.get('refmods') or request.get('scene', {}).get('refmods', [])
    rows = [dict(id=r['id'], kind='refmod', name=r.get('name', 'Персонаж'), asset=r) for r in mods]
    seen = {r['id'] for r in rows}
    for asset in contract.get('pictures', []) + contract.get('videos', []):
        if asset.get('kind') in ('image', 'video') and asset.get('id') not in seen:
            rows.append(dict(id=asset['id'], kind='asset', name=asset.get('name', 'Референс'), asset=asset))
            seen.add(asset['id'])
    return rows


def select(request, selected=None):
    rows = choices(request)
    if selected == 'video':
        return None
    if selected:
        identifier(selected)
        row = next((r for r in rows if r['id'] == selected), None)
        if not row:
            raise StudioError('Этот референс не принадлежит выбранному дублю.', 409)
        return row
    if sum(r['kind'] == 'refmod' for r in rows) > 1:
        # Auto mode must not block the primary render or guess whose portrait to use.
        return None
    contract = request.get('config', {}).get('render_spec', {}).get('input_contract', {})
    labels = contract.get('labels') or []
    def roles(row):
        asset = row['asset']
        preparation = asset.get('video_reference') or {}
        values = [asset.get('role'), asset.get('reference_role'),
                  preparation.get('role') if isinstance(preparation, dict) else None]
        for label in labels:
            if label.get('asset_id') == row['id']:
                label_preparation = label.get('preparation') or {}
                values.extend((label.get('role'), label_preparation.get('role') if isinstance(label_preparation, dict) else None))
        return {v.strip().lower() for v in values if isinstance(v, str)}
    usable = []
    anchors = []
    for row in rows:
        role = roles(row)
        if row['asset'].get('kind') == 'video' and 'motion' in role and 'identity' not in role:
            continue
        (anchors if role.intersection(('first_frame', 'last_frame', 'source_endpoint')) else usable).append(row)
    return next(iter(usable or anchors), None)


def validate_region(value):
    """Normalized rectangle in the EXIF-oriented original image."""
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {'x', 'y', 'width', 'height'}:
        raise StudioError('Укажите прямоугольную область лица на фото.')
    values = [value[k] for k in ('x', 'y', 'width', 'height')]
    if any(type(v) not in (int, float) or not math.isfinite(v) for v in values):
        raise StudioError('Некорректные координаты области лица.')
    x, y, w, h = values
    if x < 0 or x >= 1 or y < 0 or y >= 1 or w <= 0 or h <= 0 or x + w > 1.0000001 or y + h > 1.0000001:
        raise StudioError('Область лица должна находиться внутри изображения.')
    return {'x': x, 'y': y, 'width': min(w, 1 - x), 'height': min(h, 1 - y)}


def freeze(store, project_id, take_id, cancelled=None):
    from .media_inputs import check_media_cancel
    target = store.project_dir(project_id) / 'takes' / take_id
    manifest = target / 'face-inputs.json'
    if manifest.exists():
        saved = read_json(manifest)
        for row in saved.get('files', []):
            check_media_cancel(cancelled)
            if digest(contained(target, row['file']), cancelled=cancelled) != row['sha256']:
                raise StudioError('Сохранённый референс лица изменён.', 409)
        return saved
    request = read_json(target / 'request.json', {})
    selection = request.get('config', {}).get('face_reference_id')
    chosen = select(request, selection)
    region = validate_region(request.get('config', {}).get('face_reference_region'))
    if region and (chosen is None or not request.get('config', {}).get('face_reference_asset_id')):
        raise StudioError('Для области лица выберите конкретное фото.', 409)
    if chosen is None:
        result = {'kind': 'source_video' if request.get('config', {}).get('clip_replacement') else 'generated_video',
                  'files': [], 'explicit': selection == 'video'}
        if not selection and sum(r['kind'] == 'refmod' for r in choices(request)) > 1:
            result['notice'] = 'Несколько персонажей: автоматическая доработка по кадру видео. Для фото выберите персонажа в готовом дубле.'
    else:
        owner = project_id
        if chosen['kind'] == 'refmod':
            owner = chosen['id']
            card = store.get(owner)
            if digest(store.project_dir(owner) / 'character.safetensors', cancelled=cancelled) != chosen['asset']['sha256']:
                raise StudioError('Мод выбранного дубля изменился. Исходный ролик сохранён.', 409)
            assets = card.get('references', [])
            if not assets:
                raise StudioError('В этом импортированном моде нет исходных фото/видео. Добавьте фото-референс; подмена кадром генерации не выполнена.', 409)
        else:
            assets = [chosen['asset']]
        requested_asset = request.get('config', {}).get('face_reference_asset_id')
        if requested_asset:
            identifier(requested_asset)
            assets = [a for a in assets if requested_asset in (a['id'], a.get('original', {}).get('id'))]
            if not assets:
                raise StudioError('Выбранного фото нет в этом источнике персонажа.', 409)
        result = {'kind': chosen['kind'], 'id': chosen['id'], 'name': chosen['name'], 'files': []}
        for asset in assets:
            check_media_cancel(cancelled)
            # Original photos retain the eyes' detail lost by the RefMod canvas resize.
            original = asset.get('original')
            a = original if original and original.get('kind') == 'image' else asset
            validate_asset(a)
            if a['kind'] not in ('image', 'video'):
                continue
            source = asset_path(store, owner, a)
            sha = digest(source, cancelled=cancelled)
            if not a.get('sha256') or sha != a['sha256']:
                raise StudioError('Исходный референс изменился; доработка лица остановлена.', 409)
            relative = 'face-inputs/' + a['filename']
            dest = contained(target, relative)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, dest)
            if digest(dest, cancelled=cancelled) != sha:
                raise StudioError('Не удалось сохранить точную копию референса лица.', 409)
            result['files'].append({'file': relative, 'kind': a['kind'], 'sha256': sha,
                                    'asset_id': a['id'], 'name': a.get('name', ''),
                                    'duration': a.get('duration', 0), 'role': asset.get('role', '')})
    if region:
        if len(result['files']) != 1 or result['files'][0]['kind'] != 'image':
            raise StudioError('Область лица можно выбрать на конкретном изображении.', 409)
        result['files'][0]['region'] = region
    atomic_json(manifest, result)
    return result
