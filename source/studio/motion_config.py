"""Explicit, local-only configuration of a user-trusted Kimodo installation."""
import os
from pathlib import Path
import re

from .storage import StudioError, atomic_json, read_json

REQUIRED = ('env/Scripts/python.exe', 'mcp-env/Scripts/python.exe',
            'scenes/phone-palm/selected.npz', 'scenes/phone-orbit/actor.npz')
FREE_REQUIRED = ('env/Scripts/python.exe', 'mcp-env/Scripts/python.exe',
                 'agent-mcp/src/kimodo_mcp/worker.py',
                 'models/models--unsloth--llama-3-8b-Instruct-bnb-4bit/refs/main')
MODEL_FILES = {
    'nvidia--Kimodo-SOMA-RP-v1.2': ('config.yaml', 'model.safetensors'),
    'unsloth--llama-3-8b-Instruct-bnb-4bit': ('config.json', 'model.safetensors', 'tokenizer.json'),
    'McGill-NLP--LLM2Vec-Meta-Llama-3-8B-Instruct-mntp': ('config.json', 'adapter_config.json', 'adapter_model.safetensors', 'tokenizer.json'),
    'McGill-NLP--LLM2Vec-Meta-Llama-3-8B-Instruct-mntp-supervised': ('adapter_config.json', 'adapter_model.safetensors'),
}
PHONE_MODULES = {'env': ('torch', 'numpy', 'scipy'),
                 'mcp-env': ('av', 'cv2', 'moderngl', 'numpy', 'scipy', 'trimesh', 'PIL')}


def free_missing(root):
    missing = [name for name in FREE_REQUIRED if not (root / name).is_file()]
    if not (root / 'source/kimodo').is_dir():
        missing.append('source/kimodo/')
    component_paths = (root / 'env/Lib/site-packages/motion_correction/_motion_correction.cp312-win_amd64.pyd',
                       root / 'source/MotionCorrection/python/motion_correction/_motion_correction.cp312-win_amd64.pyd')
    if not any(path.is_file() for path in component_paths):
        missing.append('motion_correction: CPython 3.12 Windows extension')
    for env, modules in (('env', ('torch', 'numpy', 'scipy', 'bitsandbytes', 'transformers', 'peft', 'viser')),
                         ('mcp-env', ('av', 'cv2', 'moderngl', 'numpy', 'scipy', 'trimesh', 'PIL'))):
        for name in modules:
            if not (root / env / 'Lib/site-packages' / name).exists():
                missing.append(env + ': ' + name)
    for repo, files in MODEL_FILES.items():
        folder = root / 'models' / ('models--' + repo)
        try:
            revision = (folder / 'refs/main').read_text(encoding='utf-8').strip()
        except (OSError, UnicodeError):
            revision = ''
        if not re.fullmatch(r'[0-9a-fA-F]{40,64}', revision):
            missing.append(repo + ': refs/main')
            continue
        for name in files:
            file = folder / 'snapshots' / revision / name
            try:
                present = file.is_file() and file.stat().st_size > 0
            except OSError:
                present = False
            if not present:
                missing.append(repo + ': ' + name)
    return missing


def _discover(service):
    """Look only in conventional locations; never scan a user's drives."""
    studio = Path(service.store.root).resolve()
    candidates = [studio.parent / 'Kimodo', studio.parent / 'Kimodo-Studio', studio / 'runtime/kimodo-local', studio.parent / 'runtime/kimodo-local']
    found = [path for path in candidates if (path / 'source/kimodo').is_dir()
             and (path / 'env/Scripts/python.exe').is_file()]
    if found:
        for path in found:
            if not free_missing(path):
                return str(path.resolve())
        # Prefer the installation that can actually generate over a partial copy.
        path = max(found, key=lambda candidate: (
            sum((candidate / name).is_file() for name in FREE_REQUIRED),
            sum((candidate / 'mcp-env/Lib/site-packages' / name).exists()
                for name in ('av', 'cv2', 'moderngl', 'numpy', 'scipy', 'trimesh', 'PIL'))))
        return str(path.resolve())
    return ''


def _path(service):
    return service.store.data / 'private' / 'motion-local.json'


def get(service):
    with service.store.lock:
        saved = read_json(_path(service), {})
    # A saved empty root intentionally disables any environment fallback.
    if isinstance(saved, dict) and 'root' in saved:
        raw, source = saved['root'], 'settings'
        if isinstance(raw, str) and raw and Path(raw).is_absolute() and not Path(raw).is_dir():
            discovered = _discover(service)
            if discovered and not free_missing(Path(discovered)):
                raw, source = discovered, 'discovered'
    else:
        raw = os.environ.get('STUDIO_MOTION_KIMODO_ROOT', '') or os.environ.get('KIMODO_ROOT', '')
        source = 'environment' if raw else 'discovered'
        raw = raw or _discover(service)
    installation = dict(getattr(service, '_motion_install_state', {'status': 'idle', 'message': ''}))
    if not isinstance(raw, str) or not raw:
        return {'root': '', 'configured': False, 'ready': False, 'missing': [], 'free_ready': False, 'free_missing': [], 'source': 'none', 'installation': installation}
    path = Path(raw).expanduser()
    if not path.is_absolute():
        return {'root': raw, 'configured': True, 'ready': False, 'missing': ['Абсолютный путь к Kimodo'], 'free_ready': False, 'free_missing': ['Абсолютный путь к Kimodo'], 'source': source, 'installation': installation}
    root = path.resolve()
    missing = [name for name in REQUIRED if not (root / name).is_file()]
    if not root.is_dir():
        missing.insert(0, 'Каталог Kimodo')
    if not (root / 'source/kimodo').is_dir():
        missing.append('source/kimodo/')
    for env, modules in PHONE_MODULES.items():
        for name in modules:
            if not (root / env / 'Lib/site-packages' / name).exists():
                missing.append(env + ': ' + name)
    unavailable = free_missing(root)
    return {'root': str(root), 'configured': True, 'ready': not missing, 'missing': missing,
            'free_ready': not unavailable, 'free_missing': unavailable, 'source': source, 'installation': installation}


def set_root(service, data):
    value = data.get('root')
    if not isinstance(value, str) or len(value) > 4096 or '\x00' in value:
        raise StudioError('Укажите путь к локальной установке Kimodo.')
    value = value.strip()
    if value:
        path = Path(value).expanduser()
        if not path.is_absolute() or not path.is_dir():
            raise StudioError('Укажите абсолютный путь к существующей папке Kimodo.', 400)
        path = path.resolve()
        if path.name == 'source' and (path.parent / 'env/Scripts/python.exe').is_file():
            path = path.parent
        if not ((path / 'kimodo/__init__.py').is_file() or (path / 'source/kimodo').is_dir()
                or (path / 'env/Scripts/python.exe').is_file()):
            children = [child for child in path.iterdir() if child.is_dir() and
                        ((child / 'kimodo/__init__.py').is_file() or (child / 'source/kimodo').is_dir())]
            if len(children) == 1:
                path = children[0]
        if (path / 'kimodo/__init__.py').is_file() and (path / 'pyproject.toml').is_file():
            from .motion_install import start
            return start(service, {}, source_root=path)
        if (path / 'source/kimodo/__init__.py').is_file() and free_missing(path):
            from .motion_install import start
            return start(service, {}, source_root=path / 'source')
        if not ((path / 'source/kimodo').is_dir() or (path / 'kimodo').is_dir()
                or (path / 'env/Scripts/python.exe').is_file()):
            raise StudioError('В папке не найдена установка Kimodo. Для новой установки выберите её в установщике.', 400)
        current = get(service)
        if current['free_ready'] and free_missing(path):
            raise StudioError('В выбранной папке неполная установка Kimodo. Прежнее подключение сохранено; установите недостающие компоненты.', 400)
        value = str(path.resolve())
    with service.store.lock:
        atomic_json(_path(service), {'root': value, 'confirmed': True})
    return get(service)
