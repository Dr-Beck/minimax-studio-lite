"""Private gallery filters; model files and existing scene selections stay intact."""
from pathlib import Path
from .storage import StudioError, atomic_json, read_json


def settings(root):
    value = read_json(Path(root) / 'data/lora-filters.json', {})
    return {'include_external': value.get('include_external') is True,
            'hide_incompatible': value.get('hide_incompatible') is True,
            'folders': value.get('folders', [])}


def folders(root):
    return [(Path(root) / path).resolve() for path in settings(root)['folders']]


def model_roots(root):
    # Display filtering must not disconnect adapters referenced by saved projects.
    value = read_json(Path(root) / 'data/lora-filters.json', {})
    return [(Path(root) / path).resolve() for path in value.get('model_roots', value.get('folders', []))]


def scan_roots(root, comfy):
    from .model_paths import model_bases
    root = Path(root).resolve()
    own = root / 'engine/models/loras'
    config = settings(root)
    bases = model_bases(comfy, 'loras', studio_root=root)
    if config['include_external']:
        return [(base, base) for base in bases]
    scans = [(own, own)]
    raw = read_json(root / 'data/lora-filters.json', {})
    if 'include_external' not in raw:
        # The setup wizard explicitly connects these libraries. Discover their
        # H3 effects by default; an explicit filter continues to take precedence.
        from .model_sources import sources
        for source in sources(root):
            source_path = (root / source['path']).resolve()
            source_bases = model_bases(source_path, 'loras') if source['kind'] == 'comfy' else [source_path / 'loras']
            for base in source_bases:
                base = base.resolve()
                if not any(base == scan for _, scan in scans):
                    scans.append((base, base))
    for folder in folders(root):
        if folder.is_relative_to(own):
            continue
        # Preserve the loader's relative name when choosing one ComfyUI subfolder.
        base = next((base for base in bases if folder.is_relative_to(base)), folder)
        if not any(folder.is_relative_to(scan) for _, scan in scans):
            scans.append((base, folder))
    return scans


def view(service):
    root = service.store.root
    return {**settings(root), 'studio_folder': str(root / 'engine/models/loras')}


def update(service, payload):
    if not isinstance(payload, dict) or set(payload) - {'include_external', 'hide_incompatible', 'folders'}:
        raise StudioError('Некорректный фильтр папок LoRA.')
    previous = read_json(Path(service.store.root) / 'data/lora-filters.json', {})
    config = {**settings(service.store.root), **payload}
    if any(type(config[key]) is not bool for key in ('include_external', 'hide_incompatible')):
        raise StudioError('Переключатели фильтра LoRA должны быть включены или выключены.')
    if not isinstance(config['folders'], list) or len(config['folders']) > 16:
        raise StudioError('Можно выбрать до 16 папок LoRA.')
    root = service.store.root.resolve()
    chosen = []
    for value in config['folders']:
        if not isinstance(value, str) or not value.strip() or len(value) > 2048 or any(ord(c) < 32 for c in value):
            raise StudioError('Укажите путь к папке LoRA.')
        folder = (root / value.strip().strip('"')).resolve()
        if not folder.is_dir():
            raise StudioError('Папка LoRA не найдена: ' + str(folder))
        if folder not in chosen:
            chosen.append(folder)
    with service.store.lock:
        if any(j.get('status') in ('queued', 'running', 'cancelling') for j in service.jobs.values()):
            raise StudioError('Дождитесь завершения задания перед изменением библиотеки LoRA.', 409)
        from .model_paths import model_bases
        bases = model_bases(root / service.settings.get()['comfy_path'], 'loras', studio_root=root)
        new_roots = [folder for folder in chosen if not any(folder.is_relative_to(base) for base in bases)]
        if new_roots and service.engine.status(True)['status'] in ('ready', 'starting', 'stopping', 'switching', 'configuration_changed'):
            raise StudioError('Новая папка подключится при запуске движка. Остановите MiniMax этой Studio в «Подключениях» и повторите. Фильтр уже подключённых папок не требует остановки.', 409)
        config['folders'] = [folder.relative_to(root).as_posix() if folder.is_relative_to(root) else str(folder) for folder in chosen]
        registered = list(dict.fromkeys([*model_roots(root), *new_roots]))
        config['model_roots'] = [folder.relative_to(root).as_posix() if folder.is_relative_to(root) else str(folder) for folder in registered]
        if 'include_external' not in previous and 'include_external' not in payload:
            config.pop('include_external')
        atomic_json(root / 'data/lora-filters.json', config)
    return view(service)
