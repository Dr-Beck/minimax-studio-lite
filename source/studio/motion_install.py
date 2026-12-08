"""Background installer for an independent Studio-managed Kimodo module."""
import json
import hashlib
import os
from pathlib import Path
import subprocess
import threading
import time
import urllib.request
import zipfile

from .storage import StudioError, read_json

SOURCE_REV = 'e1c219c99b4b94ba48be1fb6a1cbc64ecee4c954'
MCP_REV = '3afd7934c2ef9f1b0b8490f06e5334dd0e55fbd3'
REPOS = ('nvidia/Kimodo-SOMA-RP-v1.2', 'unsloth/llama-3-8b-Instruct-bnb-4bit',
         'McGill-NLP/LLM2Vec-Meta-Llama-3-8B-Instruct-mntp',
         'McGill-NLP/LLM2Vec-Meta-Llama-3-8B-Instruct-mntp-supervised')
COMPONENT = Path(__file__).resolve().parent.parent / 'integrations/kimodo/motion-correction'


def _compatible_source(source):
    manifest = json.loads((COMPONENT / 'source-sha256.json').read_text(encoding='utf-8'))
    base = source / 'MotionCorrection/src'
    try:
        return all(hashlib.sha256((base / name).read_bytes()).hexdigest() == digest
                   for name, digest in manifest.items())
    except OSError:
        return False


def _lock_target(root):
    handle = (root.parent / (root.name + '.studio-install.lock')).open('a+b')
    try:
        if os.name == 'nt':
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        handle.close()
        raise StudioError('Установка Kimodo в эту папку уже выполняется.', 409) from exc
    return handle


def _download(url, target):
    with urllib.request.urlopen(url, timeout=60) as response, target.open('wb') as output:
        import shutil
        shutil.copyfileobj(response, output)


def _archive(url, target, archive):
    if target.exists():
        return
    _download(url, archive)
    staging = target.with_name(target.name + '.installing')
    if staging.exists():
        # This directory belongs to our marked, managed install only.
        import shutil
        shutil.rmtree(staging)
    staging.mkdir()
    with zipfile.ZipFile(archive) as data:
        for item in data.infolist():
            parts = Path(item.filename).parts[1:]
            if not parts or item.is_dir():
                continue
            if any(part in ('..', '.', '') for part in parts):
                raise RuntimeError('Некорректный путь в архиве Kimodo')
            dest = staging.joinpath(*parts)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with data.open(item) as source, dest.open('wb') as out:
                import shutil
                shutil.copyfileobj(source, out)
    for attempt in range(6):
        try:
            staging.rename(target)
            break
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(.25 * (attempt + 1))
    archive.unlink(missing_ok=True)


def _patch_encoder(path):
    source = path.read_text(encoding='utf-8')
    if 'KIMODO_4BIT_BASE' in source:
        return
    start = source.index('        model = model_class.from_pretrained(base_model_name_or_path, **kwargs)')
    end = source.index('        config = {}', start)
    previous = source[start:end]
    branch = '''        quant_base = os.environ.get("KIMODO_4BIT_BASE")
        if quant_base:
            model = model_class.from_pretrained(quant_base, device_map={"": 0}, **kwargs)
            model = PeftModel.from_pretrained(model, base_model_name_or_path, adapter_name="mntp")
            model.load_adapter(peft_model_name_or_path, adapter_name="supervised")
            model.base_model.set_adapter(["mntp", "supervised"])
            model.config._name_or_path = "meta-llama/Meta-Llama-3-8B-Instruct"
        else:
'''
    path.write_text(source[:start] + branch + ''.join('    ' + line if line.strip() else line for line in previous.splitlines(keepends=True)) + source[end:], encoding='utf-8')


def _copy_source(source_root, staging):
    import shutil
    staging.mkdir()
    ignored = shutil.ignore_patterns('.git', '.venv', '.env', '.env.*', '.codex', '.agents', '__pycache__', '*.log')
    for name in ('kimodo', 'assets', 'pyproject.toml', 'setup.py', 'README.md', 'MANIFEST.in', 'LICENSE', 'ATTRIBUTIONS.MD'):
        source = source_root / name
        if source.is_dir():
            shutil.copytree(source, staging / name, ignore=ignored)
        elif source.is_file():
            shutil.copy2(source, staging / name)


def _run(command, root, log, env):
    with log.open('ab') as out:
        result = subprocess.run([str(x) for x in command], cwd=root, env=env,
                                stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise RuntimeError(f'Команда установки завершилась с кодом {result.returncode}. Журнал: {log}')


def _download_snapshots(python, root, log, env):
    script = 'from huggingface_hub import snapshot_download; import sys; [snapshot_download(repo_id=x, cache_dir=sys.argv[1], max_workers=16) for x in sys.argv[2:]]'
    _run([python, '-c', script, root / 'models', *REPOS], root, log, env)


def _install(root, progress, source_root=None, *, import_only=False):
    root.mkdir(parents=True, exist_ok=True)
    marker = root / '.studio-kimodo-install'
    if any(root.iterdir()) and not marker.is_file():
        raise RuntimeError('Папка модуля уже занята. Выберите другую папку, существующие файлы сохранены.')
    marker.touch(exist_ok=True)
    log = root / 'install.log'
    temporary = root / 'tmp'
    temporary.mkdir(exist_ok=True)
    env = os.environ.copy()
    env.update(UV_CACHE_DIR=str(root / 'cache'), UV_PYTHON_INSTALL_DIR=str(root / 'python'),
               UV_PYTHON_PREFERENCE='only-managed', UV_PYTHON_DOWNLOADS='automatic',
               PYTHONUTF8='1', SKIP_MOTION_CORRECTION_IN_SETUP='1',
               HF_HOME=str(root / 'hf-home'), HF_XET_CACHE=str(root / 'hf-xet'),
               HF_XET_NUM_CONCURRENT_RANGE_GETS='16',
               HF_XET_FIXED_DOWNLOAD_CONCURRENCY='16',
               HF_HUB_CACHE=str(root / 'models'), HUGGINGFACE_HUB_CACHE=str(root / 'models'),
               TRANSFORMERS_CACHE=str(root / 'models'), HF_HUB_OFFLINE='0', TRANSFORMERS_OFFLINE='0',
               TEMP=str(temporary), TMP=str(temporary))
    for key in ('HF_TOKEN', 'HUGGING_FACE_HUB_TOKEN'):
        env.pop(key, None)
    uv = root / 'tools/uv.exe'
    if not uv.is_file():
        progress('Скачиваем установщик и Python')
        uv.parent.mkdir(parents=True, exist_ok=True)
        archive = root / 'uv.zip'
        _download('https://github.com/astral-sh/uv/releases/download/0.11.29/uv-x86_64-pc-windows-msvc.zip', archive)
        with zipfile.ZipFile(archive) as data:
            name = next(n for n in data.namelist() if n == 'uv.exe' or n.endswith('/uv.exe'))
            pending = uv.with_suffix('.exe.part')
            with data.open(name) as src, pending.open('wb') as dst:
                import shutil
                shutil.copyfileobj(src, dst)
            pending.replace(uv)
        archive.unlink(missing_ok=True)
    progress('Подготавливаем исходный код Kimodo')
    if source_root and not (root / 'source').exists() and _compatible_source(source_root):
        import shutil
        staging = root / 'source.installing'
        if staging.exists():
            shutil.rmtree(staging)
        _copy_source(source_root, staging)
        staging.rename(root / 'source')
    elif source_root and not (root / 'source').exists():
        progress('Выбранная версия отличается; подготавливаем совместимую версию Kimodo')
    _archive('https://github.com/nv-tlabs/kimodo/archive/' + SOURCE_REV + '.zip', root / 'source', root / 'source.zip')
    if not import_only:
        _archive('https://github.com/jon-jc/kimodo-mcp/archive/' + MCP_REV + '.zip', root / 'agent-mcp', root / 'mcp.zip')
        _patch_encoder(root / 'source/kimodo/model/llm2vec/llm2vec.py')
    if source_root and not import_only:
        import shutil
        source_cache = source_root.parent / 'models' if source_root.name == 'source' else source_root / 'models'
        candidates = [source_cache]
        if os.environ.get('HF_HUB_CACHE'):
            candidates.append(Path(os.environ['HF_HUB_CACHE']).expanduser())
        candidates.append(Path.home() / '.cache/huggingface/hub')
        cache = root / 'models'
        cache.mkdir(exist_ok=True)
        for repo in REPOS:
            name = 'models--' + repo.replace('/', '--')
            folder = next((candidate / name for candidate in candidates if (candidate / name).is_dir()), None)
            if folder is not None and not (cache / name).exists():
                shutil.copytree(folder, cache / name)
    for name in ('env', 'mcp-env'):
        python = root / name / 'Scripts/python.exe'
        if not python.is_file():
            _run([uv, 'venv', '--python', '3.12.7', '--relocatable', root / name], root, log, env)
    progress('Устанавливаем движок и библиотеки')
    python = root / 'env/Scripts/python.exe'
    renderer = root / 'mcp-env/Scripts/python.exe'
    if import_only:
        _run([uv, 'pip', 'install', '--python', python, 'torch==2.11.0', '--index', 'https://download.pytorch.org/whl/cpu'], root, log, env)
        _run([uv, 'pip', 'install', '--python', python, 'numpy==2.5.5', 'scipy==1.18.1', 'einops>=0.7'], root, log, env)
    else:
        _run([uv, 'pip', 'install', '--python', python, 'torch==2.11.0', '--index', 'https://download.pytorch.org/whl/cu128'], root, log, env)
        _run([uv, 'pip', 'install', '--python', python, 'hf-xet'], root, log, env)
        _run([uv, 'pip', 'install', '--python', python, root / 'source', root / 'agent-mcp', 'bitsandbytes==0.50.2', 'cholespy==2.2.0', 'py-soma-x @ https://github.com/NVlabs/SOMA-X/archive/01ab5b5c0876058bd27d34b1607d74b2e55e0cf4.zip', 'viser @ https://github.com/nv-tlabs/kimodo-viser/archive/7c82ad8f8640bad9dff8ded5c5eee908eeb08f11.zip', 'peft==0.22.0'], root, log, env)
    _run([uv, 'pip', 'install', '--python', renderer, 'av==19.0.2', 'numpy==2.5.5', 'moderngl==5.13.0', 'trimesh==5.2.2', 'pillow==13.0.0', 'opencv-python-headless==5.1.0.95', 'scipy==1.18.1'], root, log, env)
    import shutil
    if not import_only:
        package = root / 'env/Lib/site-packages/motion_correction'
        package.mkdir(parents=True, exist_ok=True)
        for name in ('__init__.py', 'motion_postprocess.py', '_motion_correction.cp312-win_amd64.pyd', 'msvcp140.dll', 'vcruntime140.dll', 'vcruntime140_1.dll'):
            shutil.copy2(COMPONENT / name, package / name)
    progress('Проверяем библиотеки')
    if import_only:
        smoke = ('import sys,types,pathlib; p=pathlib.Path(sys.argv[1])/"source"/"kimodo"; '
                 'k=types.ModuleType("kimodo"); k.__path__=[str(p)]; sys.modules["kimodo"]=k; '
                 'v=types.ModuleType("kimodo.viz"); v.__path__=[str(p/"viz")]; sys.modules["kimodo.viz"]=v; '
                 'from kimodo.skeleton import SOMASkeleton77; from kimodo.viz.soma_skin import SOMASkin; '
                 's=SOMASkin(SOMASkeleton77()); assert len(s.bind_vertices)>0')
        _run([python, '-B', '-c', smoke, root], root, log, env)
    else:
        _run([python, '-c', 'import torch, kimodo, bitsandbytes, kimodo_mcp.worker; from kimodo.skeleton import SOMASkeleton77; from kimodo.viz.soma_skin import SOMASkin'], root, log, env)
    _run([renderer, '-c', 'import av, cv2, moderngl, numpy, trimesh, PIL; from scipy.spatial.transform import Rotation'], root, log, env)
    if not import_only:
        _run([python, '-B', COMPONENT / 'run_test.py'], root, log, dict(env, CUDA_VISIBLE_DEVICES='-1'))
    if not import_only:
        progress('Скачиваем модели Kimodo и текстовый энкодер: до 16 файлов одновременно')
        _download_snapshots(python, root, log, env)


def start(service, data, *, source_root=None):
    from .motion_config import get, set_root, free_missing, _path
    if not isinstance(data, dict) or set(data) - {'root', 'mode'}:
        raise StudioError('Некорректные параметры установки Kimodo.')
    mode = data.get('mode', 'full')
    if mode not in ('full', 'import'): raise StudioError('Неизвестный режим установки.')
    import_only = mode == 'import'
    if import_only and get(service).get('import_ready'): return get(service)
    raw = data.get('root')
    if source_root is not None:
        original = source_root.parent if source_root.name == 'source' else source_root
        root = original.parent / (original.name + '-Studio')
    elif raw is None:
        root = Path(service.store.root).resolve().parent / ('Kimodo-Import' if import_only else 'Kimodo-Studio')
    elif not isinstance(raw, str) or not raw or '\x00' in raw or not Path(raw).is_absolute() or not Path(raw).is_dir():
        raise StudioError('Выберите существующую абсолютную папку для установки.')
    else:
        root = Path(raw).resolve() / ('Kimodo-Import' if import_only else 'Kimodo-Studio')
    with service.store.lock:
        if getattr(service, '_motion_install_state', {}).get('status') == 'running':
            raise StudioError('Установка Kimodo уже выполняется.', 409)
        target_lock = _lock_target(root)
        original_setting = read_json(_path(service), {})
        service._motion_install_state = {'status': 'running', 'message': 'Подготавливаем установку'}
    def progress(message):
        service._motion_install_state = {'status': 'running', 'message': message}
    def work():
        try:
            if import_only:
                _install(root, progress, source_root=source_root, import_only=True)
            elif source_root is None:
                _install(root, progress)
            else:
                _install(root, progress, source_root=source_root)
            from .motion_config import import_missing
            missing = import_missing(root) if import_only else free_missing(root)
            if missing:
                raise RuntimeError('Установка не прошла проверку: ' + ', '.join(missing))
            with service.store.lock:
                if read_json(_path(service), {}) == original_setting:
                    if import_only:
                        from .storage import atomic_json
                        saved = dict(original_setting) if isinstance(original_setting, dict) else {}
                        saved['import_root'] = str(root)
                        atomic_json(_path(service), saved)
                        message = 'Среда импорта подготовлена и подключена.'
                    else:
                        set_root(service, {'root': str(root)})
                        message = 'Kimodo установлен и подключён.'
                else:
                    message = 'Kimodo установлен в ' + str(root) + '; выбранное за время установки подключение сохранено.'
                service._motion_install_state = {'status': 'completed', 'message': message}
        except Exception as exc:
            service._motion_install_state = {'status': 'failed', 'message': str(exc)}
        finally:
            target_lock.close()
    threading.Thread(target=work, name='kimodo-install', daemon=True).start()
    return get(service)
