"""Read-only model libraries. Only Studio's own path registry is written."""
from pathlib import Path

from .storage import StudioError, atomic_json, read_json

CATEGORIES = ('diffusion_models', 'text_encoders', 'vae', 'loras', 'frame_interpolation', 'latent_upscale_models')


def sources(root):
    return read_json(Path(root) / 'data/model-sources.json', {}).get('sources', [])


def identify_candidates(root, value):
    if not isinstance(value, str) or not value.strip() or len(value) > 2048 or '\x00' in value:
        raise StudioError('Выберите папку models, ComfyUI или portable-сборки ComfyUI.')
    path = (Path(root) / value.strip().strip('"')).resolve()
    if path.is_file():path=path.parent
    if not path.is_dir():
        raise StudioError('Папка не найдена: ' + str(path))
    def is_comfy(candidate):
        return (candidate / 'main.py').is_file() and (candidate / 'comfy').is_dir()
    if is_comfy(path):
        return [{'path': str(path), 'kind': 'comfy'}]
    if path.name in (*CATEGORIES,'unet','clip'):
        path=path.parent
    candidates = []
    for parent in (path, path / 'MiniMaxRuntime'):
        if not parent.is_dir():
            continue
        try:
            for candidate in parent.iterdir():
                if candidate.is_dir() and not candidate.is_symlink() and not getattr(candidate, 'is_junction', lambda: False)() and is_comfy(candidate):
                    candidates.append({'path': str(candidate.resolve()), 'kind': 'comfy'})
        except OSError:
            continue
    if candidates:
        return sorted(candidates, key=lambda row: row['path'].casefold())
    for candidate in (path, path / 'models'):
        if any((candidate / name).is_dir() for name in (*CATEGORIES, 'unet', 'clip')):
            return [{'path': str(candidate), 'kind': 'models'}]
    raise StudioError('В этой папке нет каталогов моделей. Выберите models с папками diffusion_models (или unet), text_encoders (или clip), vae и loras либо папку ComfyUI.')


def identify(root, value):
    candidates = identify_candidates(root, value)
    if len(candidates) != 1:
        raise StudioError('Найдено несколько установок ComfyUI. Выберите нужную папку из списка.')
    return candidates[0]


def status(service):
    from .discovery import installation_paths, inspect_installation
    root = service.store.root
    settings = service.settings.get()
    candidates = installation_paths(root, settings['comfy_path'])
    linked = sources(root)
    from .h3_models import inventory
    found=inventory(root,settings)
    installation = inspect_installation(root, (root / settings['comfy_path']).resolve(), settings['python_path'], settings.get('text_encoder', ''))
    return {'inventory':{'models':found['models'],'encoders':found['encoders'],'video_vaes':found['video_vaes'],'loras':found['loras']},'sources': [dict(s, exists=(root / s['path']).is_dir()) for s in linked],
            'suggestions': [str(p) for p in candidates if str(p) not in {s['path'] for s in linked}],
            'installation': installation,
            'summary': summary(service, settings, found, installation),
            'message': 'Модели читаются из исходных папок. Studio не копирует и не изменяет их.'}


def summary(service, settings, inventory, installation):
    """Describe the active engine and its real resolved files, per mode."""
    from .model_paths import resolve_model
    from .model_downloads import CATALOG, COMPACT_CATALOG
    from .h3_models import FIELDS, effective_model, inspect as inspect_model
    root = Path(service.store.root).resolve()
    comfy = (root / settings['comfy_path']).resolve()
    catalog = {(category, name.casefold()): size for category, name, size, _ in (*CATALOG, *COMPACT_CATALOG)}
    linked = sources(root)

    def origin(path):
        path = Path(path).resolve()
        # A connected library can itself be nested under Studio.
        for source in linked:
            base = (root / source['path']).resolve()
            if path.is_relative_to(base):
                return str(base)
        return 'В комплекте' if path.is_relative_to(root) else str(comfy)

    def describe(role, category, name, selected=True):
        found = resolve_model(comfy, category, name, studio_root=root)
        path = found[1] if found else None
        return {'role': role, 'name': Path(name.replace('\\', '/')).name,
                'id': name.replace('\\', '/'), 'path': str(path) if path else None,
                'source': origin(path) if path else None, 'selected': selected,
                'bytes': path.stat().st_size if path else catalog.get((category, Path(name.replace('\\', '/')).name.casefold()))}

    configured_encoder = settings.get('text_encoder', '')
    resolved_encoder = resolve_model(comfy, 'text_encoders', configured_encoder, studio_root=root) if configured_encoder else None
    default_encoder = next(name for category, name, _, _ in CATALOG if category == 'text_encoders')
    pending_default = (not installation['encoders'] and
                       Path(configured_encoder.replace('\\', '/')).name.casefold() == default_encoder.casefold())
    stale_encoder = bool(configured_encoder and not resolved_encoder and not pending_default)
    selected_encoder = (resolved_encoder[0] if resolved_encoder else installation['encoder'] or '') if not stale_encoder else ''
    selected_encoder = selected_encoder.replace('\\', '/')
    encoders = [dict(describe('encoder', 'text_encoders', e['id'], e['id'].replace('\\', '/') == selected_encoder.replace('\\', '/')),
                     verified=e['verified']) for e in installation['encoders']]
    files = []
    for model in inventory['models']:
        files.append(describe('model', 'diffusion_models', model['id'], False))
    for encoder in encoders:
        files.append(dict(encoder))
    for vae in inventory['video_vaes']:
        files.append(describe('video_vae', 'vae', vae['id'], False))

    modes = {}
    for key, mode in (('standard', 'ref2va'), ('keyframes', 'fl2va')):
        profile = installation['profiles'][key]
        rows = []
        error = None
        for f in profile['files']:
            name = f['name']
            if f['key'] == 'model' and settings.get(FIELDS[mode]):
                try:
                    name = effective_model(comfy, settings, mode, studio_root=root)
                except StudioError as exc:
                    name = settings[FIELDS[mode]]
                    error = str(exc)
            if f['key'] == 'video_vae' and settings.get('h3_video_vae'):
                name = settings['h3_video_vae']
            rows.append(describe(f['key'], f['folder'], name))
            if f['key'] == 'model' and rows[-1]['path']:
                try:
                    details = inspect_model(Path(rows[-1]['path']))
                    if mode not in details['modes']:
                        error = 'Выбранная модель не поддерживает этот режим.'
                except (OSError, ValueError, TypeError):
                    error = 'Не удалось прочитать модель H3. Проверьте файл или выберите другую модель.'
        if stale_encoder:
            rows.append(describe('encoder', 'text_encoders', configured_encoder))
            error = error or 'Выбранный энкодер больше не найден. Выберите доступный энкодер или подключите его папку.'
        elif selected_encoder:
            rows.append(describe('encoder', 'text_encoders', selected_encoder))
        else:
            rows.append(describe('encoder', 'text_encoders', default_encoder))
        missing = [row for row in rows if not row['path']]
        checks = [dict(c) for c in installation['checks'] if not c['ok'] and c['name'] != 'Текстовый энкодер MiniMax H3']
        modes[key] = {'ready': not missing and not checks and not error, 'files': rows,
                      'missing': missing, 'checks': checks, 'error': error,
                      'download_bytes': sum(row['bytes'] for row in missing) if all(row['bytes'] is not None for row in missing) else None}
        for row in rows:
            if row['path'] and not any(x['role'] == row['role'] and x['path'] == row['path'] for x in files):
                files.append(dict(row))
            else:
                for existing in files:
                    if existing['role'] == row['role'] and existing['path'] == row['path']:
                        existing['selected'] = True
    return {'engine': {'path': str(comfy)}, 'modes': modes, 'files': files,
            'encoders': encoders, 'selected_encoder': selected_encoder,
            'configured_encoder': configured_encoder, 'encoder_error': error if stale_encoder else None}


def inspect(service, payload):
    """Preview only the requested folder. Do not connect it or alter settings."""
    from .model_paths import model_bases, iter_model_files, safe_model_file
    from .h3_models import inspect as inspect_model, VIDEO_VAES
    candidates = identify_candidates(service.store.root, payload.get('path'))
    if len(candidates) != 1:
        return {'source': None, 'candidates': candidates, 'files': []}
    item = candidates[0]
    base = Path(item['path'])
    rows = []
    for category, role in (('diffusion_models', 'model'), ('text_encoders', 'encoder'), ('vae', 'vae'), ('loras', 'lora')):
        aliases = {'diffusion_models': ('unet', 'diffusion_models'), 'text_encoders': ('text_encoders', 'clip')}
        folders = model_bases(base, category) if item['kind'] == 'comfy' else [base / x for x in aliases.get(category, (category,))]
        for folder in folders:
            if not folder.is_dir():
                continue
            for path in iter_model_files(folder):
                if not path.name.lower().endswith('.safetensors'):
                    continue
                if not safe_model_file(path, folder):
                    continue
                name = path.name.lower()
                if role == 'model':
                    try:
                        inspect_model(path)
                    except (OSError, ValueError, TypeError):
                        continue
                elif role == 'encoder' and ('minimax' not in name or 'h3' not in name):
                    continue
                elif role == 'vae' and name not in {v.lower() for v in VIDEO_VAES} and 'minimax_h3_audio_vae' not in name:
                    continue
                elif role == 'lora' and 'minimax' not in name and 'h3' not in name:
                    continue
                rows.append({'role': role, 'name': path.name, 'path': str(path.resolve()),
                             'source': item['path'], 'bytes': path.stat().st_size})
    return {'source': item, 'files': rows}


def update(service, payload):
    # Reject a mistyped path immediately, before probing the engine over HTTP.
    item = None if payload.get('remove') is True else identify(service.store.root, payload.get('path'))
    with service.store.lock:
        if any(j.get('status') in ('queued', 'running', 'cancelling') for j in service.jobs.values()):
            raise StudioError('Дождитесь завершения задания перед подключением папок моделей.', 409)
        if service.model_downloads.status()['status'] in ('downloading', 'cancelling'):
            raise StudioError('Сначала дождитесь или остановите скачивание моделей.', 409)
        engine = service.engine.status(True)
        if engine['status'] in ('ready', 'starting', 'stopping', 'switching', 'configuration_changed'):
            raise StudioError('Сначала остановите движок MiniMax в настройках. После подключения папки запустите его снова.', 409)
        root = service.store.root
        current = sources(root)
        if payload.get('remove') is True:
            updated = [s for s in current if s['path'] != payload.get('path')]
        else:
            if item['kind'] == 'comfy':
                from .model_paths import model_bases
                for category in CATEGORIES:
                    model_bases(root / item['path'], category)
            updated = current if item in current else current + [item]
            if len(updated) > 16:
                raise StudioError('Можно подключить до 16 папок моделей.')
        atomic_json(root / 'data/model-sources.json', {'schema': 1, 'sources': updated})
        # Select an encoder automatically when a compatible one was discovered.
        from .discovery import encoders
        settings=service.settings.get()
        if payload.get('remove') is not True and item['kind']=='comfy' and not (root/settings['comfy_path']/'main.py').is_file():
            from .discovery import inspect_installation
            installation=inspect_installation(root,item['path'],settings.get('python_path',''))
            if installation['python_path']:
                service.settings.update({'comfy_path':item['path'],'python_path':installation['python_path']})
                settings=service.settings.get()
        choices=encoders(root/settings['comfy_path'],studio_root=root)
        selected = settings.get('text_encoder', '')
        from .model_paths import resolve_model
        if not selected or not resolve_model(root/settings['comfy_path'], 'text_encoders', selected, studio_root=root):
            selected = next((v['id'] for v in choices if v['verified']), choices[0]['id'] if choices else '')
            if selected != settings.get('text_encoder', ''):
                service.settings.update({'text_encoder': selected})
        service.discovery.cached = None
    return status(service)


def engine_config(root, comfy):
    from .model_paths import model_bases
    # ComfyUI prepends is_default entries. Reverse to reproduce resolver priority.
    return {'studio_model_libraries': {'is_default': True, **{
        category: '\n'.join(p.as_posix() for p in reversed(model_bases(comfy, category, studio_root=root)))
        for category in CATEGORIES}}}
