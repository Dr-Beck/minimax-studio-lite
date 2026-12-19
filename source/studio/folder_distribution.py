"""Refresh the clean distribution, retaining models and backing up replaced files."""
from pathlib import Path
import hashlib
import json
import shutil
import subprocess
from datetime import datetime

from .portable import distribution_files, FILES, DIRECTORIES, CODE_DIRECTORIES, FACE_DIRECTORIES
from .full_bundle import FIRST_RUN
from .storage import atomic_json
from .bundled_models import installed_entries, h3_entries
from .settings import Settings
from .storage import Store


RTX_DIRECTORIES = ('runtime/bin/rtx-video',
                   'runtime/bin/local-writer',
                   'runtime/python/Lib/site-packages/av',
                   'runtime/python/Lib/site-packages/av.libs',
                   'runtime/python/Lib/site-packages/av-18.0.0.dist-info',
                   'runtime/python/Lib/site-packages/numpy',
                   'runtime/python/Lib/site-packages/numpy.libs',
                   'runtime/python/Lib/site-packages/numpy-2.5.1.dist-info')

PRIVATE_DISTRIBUTION = ('data/projects', 'Проекты', 'data/jobs', 'data/private', 'data/input-library', 'Input', 'Output', 'Персонажи', 'Референсы',
                        'engine/models/loras/studio-user',
                        'runtime/codex-home', 'runtime/logs', 'runtime/tmp', 'runtime/qa',
                        'runtime/browser-cache', 'runtime/browser-profile', 'runtime/chrome-profile',
                        'runtime/model-downloads', 'runtime/portable', 'runtime/portable-check', 'runtime/agent-connection.json', 'runtime/events',
                        'engine/input', 'engine/output', 'engine/temp', 'engine/user')


def private_release_path(name):
    """Only the regenerated settings file is public under data/."""
    key = name.replace('\\', '/').casefold().rstrip('/')
    if key == 'data/settings.json':
        return False
    if key == 'data' or key.startswith('data/'):
        return True
    return any(key == p.casefold() or key.startswith(p.casefold() + '/') for p in PRIVATE_DISTRIBUTION)


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


CLEAN_DIRECTORIES = ('runtime/triton', 'runtime/face_refine_cache')
CLEAN_FILES = ('runtime/desktop-closed.txt', 'engine/extra_model_paths.yaml')


def clean_runtime_artifacts(target):
    """Remove publisher/test caches that are not part of a distribution."""
    for name in CLEAN_DIRECTORIES:
        path = checked_path(target, name)
        if path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()
    for name in CLEAN_FILES:
        path = checked_path(target, name)
        if path.is_file():
            path.unlink()
    for path in list(target.rglob('__pycache__')):
        if path.is_dir():
            shutil.rmtree(path)
    for path in list(target.rglob('*.pyc')):
        if path.is_file():
            path.unlink(missing_ok=True)


def checked_path(root, name):
    path = root / name
    if not path.resolve().is_relative_to(root.resolve()) or path.resolve() == root.resolve():
        raise ValueError('Path outside distribution: ' + str(name))
    for part in (path, *path.parents):
        if part == root.parent:
            break
        if part.is_symlink() or getattr(part, 'is_junction', lambda: False)():
            raise ValueError('Unexpected link: ' + str(part))
    return path


def stage_release_file(source, stage, *, shared_weight=False):
    """Share immutable publisher weights on one volume. Writable files stay independent."""
    if shared_weight and source.suffix.lower() in ('.safetensors', '.gguf'):
        try:
            stage.hardlink_to(source)
            return
        except FileExistsError:
            raise
        except OSError:
            # Portable builds can live on another volume or a filesystem without links.
            pass
    if stage.exists():
        raise FileExistsError(stage)
    shutil.copy2(source, stage)


def refresh(root, *, code_only=True, additional_files=(), source_root=None, resource_root=None, edition="full", public_release=False):
    from .distribution_layout import destination
    ROOT = Path(root).resolve()
    CODE_ROOT = Path(source_root).resolve() if source_root else ROOT
    RESOURCE_ROOT = Path(resource_root).resolve() if resource_root else ROOT
    target = destination(ROOT, edition)
    if RESOURCE_ROOT != ROOT and (RESOURCE_ROOT.is_relative_to(target.resolve()) or target.resolve().is_relative_to(RESOURCE_ROOT)):
        raise ValueError('Build output must be separate from the resource installation')
    extras = {name: (source, name, sha) for source, name, sha in installed_entries(RESOURCE_ROOT)}
    settings = Settings(Store(RESOURCE_ROOT)).get()
    comfy = (RESOURCE_ROOT / settings['comfy_path']).resolve()
    extras.update({name: (source, name, sha) for source, name, sha in h3_entries(RESOURCE_ROOT, comfy)})
    for source, name, sha in additional_files:
        entry = (Path(source), name, sha.lower() if sha else sha)
        if name in extras and (extras[name][0].resolve() != entry[0].resolve() or extras[name][2] != entry[2]):
            raise ValueError('Conflicting additional file: ' + name)
        extras[name] = entry
    additional_files = list(extras.values())
    public_names = set()
    if public_release:
        policy = json.loads((CODE_ROOT/'integrations/release/model-allowlist.json').read_text(encoding='utf-8'))
        public_names = {x['path'] for x in policy['files']}
        additional_files = [entry for entry in additional_files if entry[1] in public_names]
    if edition == 'lite':
        additional_files = []
    from .patch_installer import ensure_idle
    ensure_idle(target)
    clean_runtime_artifacts(target)
    manifest_path = checked_path(target, 'bundle-manifest.json')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    from .overlay_update import capture_base
    # Rebuilding an unpublished candidate must not freeze it as the baseline
    # for that version. Capture the previous release only on a version change.
    from .storage import read_json
    previous_build = read_json(target / 'BUILD.json', {})
    next_version = (CODE_ROOT / 'VERSION').read_text(encoding='utf-8').strip() if (CODE_ROOT / 'VERSION').is_file() else None
    if previous_build.get('version') != next_version:
        capture_base(ROOT, edition)
    old_records = {entry['path']: entry for entry in manifest['files']}
    directories = CODE_DIRECTORIES + RTX_DIRECTORIES + FACE_DIRECTORIES if code_only else DIRECTORIES
    if CODE_ROOT == RESOURCE_ROOT:
        current = list(distribution_files(RESOURCE_ROOT, directories=directories))
    else:
        # Build a committed source snapshot while retaining this installation's
        # runtime and weights. Never share writable files with a shadow build.
        runtime_dirs = tuple(d for d in directories if d not in CODE_DIRECTORIES)
        current = list(distribution_files(RESOURCE_ROOT, directories=runtime_dirs, include_files=False))
        current.extend(distribution_files(CODE_ROOT, directories=CODE_DIRECTORIES, resource_root=RESOURCE_ROOT))
    if edition == 'lite':
        from .model_free_bundle import no_weights
        current = [(p, n) for p, n in current if no_weights(n)]
    from .writer_runtime import distribution_entries
    writer_files = distribution_entries(CODE_ROOT, RESOURCE_ROOT)
    if writer_files:
        current = [(p, n) for p, n in current if not n.startswith('runtime/bin/local-writer/')]
        current.extend(writer_files)
    current.extend((source,name) for source,name,_ in additional_files)
    expected_hashes = {name:sha for _,name,sha in additional_files}
    from .patch_installer import SMALL_MODELS, ensure_model_layout
    expected_hashes.update({name: sha for name, sha in SMALL_MODELS.items() if any(n == name for _, n in current)})
    detector = 'runtime/face_refine/models/face_yolov8m.pt'
    if detector not in expected_hashes:
        if not (RESOURCE_ROOT / detector).is_file():
            raise ValueError('Для сборки нужен проверенный детектор FaceRefine: ' + detector)
        current.append((RESOURCE_ROOT / detector, detector))
        expected_hashes[detector] = SMALL_MODELS[detector]
    managed = lambda name: name in expected_hashes or name in FILES or any(name.startswith(d + '/') for d in directories)
    # Rebuild managed entries instead of merging deleted code back in.
    records = {name: entry for name, entry in old_records.items() if not managed(name) and not private_release_path(name)}
    for name in old_records:
        if not code_only or managed(name):
            checked_path(target, name)
    for _, name in current:
        if private_release_path(name):
            raise ValueError('Private data cannot be a distribution input')
        checked_path(target, name)
    if code_only:
        candidates = [target / name for name in FILES if (target / name).exists()]
        for directory in directories:
            base = checked_path(target, directory)
            if base.exists():
                candidates.extend(base.rglob('*'))
    else:
        candidates = list(target.rglob('*'))
    # Verify all resolved move targets before modifying the distribution.
    for path in candidates:
        checked_path(target, path.relative_to(target).as_posix())
    private_roots = [checked_path(target, name) for name in PRIVATE_DISTRIBUTION if not name.startswith('data/')]
    data_dir = checked_path(target, 'data')
    if data_dir.is_dir():
        private_roots.extend(p for p in data_dir.iterdir() if p.name.casefold() != 'settings.json')
    for root_path in private_roots:
        if root_path.exists():
            for path in root_path.rglob('*') if root_path.is_dir() else ():
                checked_path(target, path.relative_to(target).as_posix())
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    backup = checked_path(ROOT, 'runtime/build-backups/folder-refresh/' + stamp)
    backup.mkdir(parents=True)
    shutil.copy2(manifest_path, backup / 'bundle-manifest.before.json')

    def save_previous(name):
        path = checked_path(target, name)
        if path.is_file():
            saved = checked_path(backup, 'replaced/' + name)
            saved.parent.mkdir(parents=True, exist_ok=True)
            stage_release_file(path, saved, shared_weight=name in public_names and weight(name))

    updated = []
    changes = []
    def weight(name):
        return name.startswith(('MiniMaxRuntime/ComfyUI/models/', 'engine/models/'))
    for source, name in current:
        out = checked_path(target, name)
        size = source.stat().st_size
        if weight(name):
            # Installed models are immutable. Reuse an earlier manifest
            # digest, but never read hundreds of GiB merely to refresh code.
            previous = old_records.get(name, {})
            sha = previous.get('sha256') if previous.get('bytes') == size else expected_hashes.get(name)
            differs = not out.is_file() or out.stat().st_size != size
        else:
            sha = digest(source)
            if expected_hashes.get(name) and sha != expected_hashes[name]:
                raise ValueError('Additional file SHA256 mismatch: ' + name)
            differs = not out.is_file() or digest(out) != sha
        if differs:
            stage = checked_path(backup, 'new/' + name)
            stage.parent.mkdir(parents=True, exist_ok=True)
            stage_release_file(source, stage, shared_weight=(
                public_release and edition == 'full' and weight(name) and name in public_names
            ))
            if stage.stat().st_size != size or (not weight(name) and digest(stage) != sha):
                raise ValueError('Copy verification failed: ' + name)
            changes.append((name, stage))
            updated.append(name)
        records[name] = {'path': name, 'bytes': size, 'sha256': sha}
    allowed = set(records) | {'bundle-manifest.json', 'data/settings.json', 'MODEL_DOWNLOADS.json', 'ПЕРВЫЙ ЗАПУСК.txt', 'BUILD.json', 'engine/models/КУДА КЛАСТЬ МОДЕЛИ.txt'}
    removed = []
    touched = []
    verified = [entry for name, entry in records.items() if not code_only or managed(name)]
    def remember(name):
        out=checked_path(target,name)
        save_previous(name)
        touched.append((name,out.is_file()))
    try:
        for name,stage in changes:
            out=checked_path(target,name)
            remember(name)
            out.parent.mkdir(parents=True,exist_ok=True)
            stage.replace(out)
        for path in candidates:
            name=path.relative_to(target).as_posix()
            if path.is_file() and name not in allowed:
                remember(name)
                path.unlink()
                if not private_release_path(name): removed.append(name)
        for entry in verified:
            path=checked_path(target,entry['path'])
            if path.stat().st_size!=entry['bytes'] or (not weight(entry['path']) and digest(path)!=entry['sha256']):
                raise ValueError('Verification failed: '+entry['path'])
        for root_path in private_roots:
            for path in ([root_path] if root_path.is_file() else root_path.rglob('*') if root_path.is_dir() else ()):
                if path.is_file():
                    name=path.relative_to(target).as_posix()
                    remember(name)
            if root_path.is_dir():
                shutil.rmtree(root_path)
            elif root_path.exists():
                root_path.unlink()
        settings_path = target/'data/settings.json'
        if public_release or not code_only or not settings_path.is_file():
            remember('data/settings.json')
            from .settings import DEFAULTS
            settings_copy = dict(DEFAULTS)
            settings_copy.update({
                'comfy_path':'MiniMaxRuntime/ComfyUI','python_path':'MiniMaxRuntime/python_embeded/python.exe',
                'text_encoder':'qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors','auto_discover':True,
                'agent_control_enabled':False})
            atomic_json(settings_path, settings_copy)
        else:
            settings_copy = json.loads(settings_path.read_text(encoding='utf-8'))
            if settings_copy.get('agent_control_enabled') is True:
                remember('data/settings.json')
                settings_copy['agent_control_enabled'] = False
                atomic_json(settings_path, settings_copy)
        from .model_free_bundle import model_downloads_payload
        remember('MODEL_DOWNLOADS.json')
        atomic_json(target/'MODEL_DOWNLOADS.json', model_downloads_payload())
        remember('ПЕРВЫЙ ЗАПУСК.txt')
        (target/'ПЕРВЫЙ ЗАПУСК.txt').write_text(FIRST_RUN,encoding='utf-8')
        guide = 'engine/models/КУДА КЛАСТЬ МОДЕЛИ.txt'
        if public_release:
            remember(guide)
        ensure_model_layout(target, replace_guide=public_release)
        for generated in ('ПЕРВЫЙ ЗАПУСК.txt', 'data/settings.json', 'MODEL_DOWNLOADS.json', guide):
            p = target/generated
            if p.is_file():
                records[generated] = {'path':generated,'bytes':p.stat().st_size,'sha256':digest(p)}
        remember('bundle-manifest.json')
        manifest['files']=list(records.values())
        atomic_json(manifest_path,manifest)
    except Exception as exc:
        failures=[]
        for name,existed in reversed(touched):
            try:
                out=checked_path(target,name)
                if existed:
                    out.parent.mkdir(parents=True,exist_ok=True)
                    # Never write through a hard link into the working model library.
                    restored = checked_path(backup, 'restore/' + name)
                    restored.parent.mkdir(parents=True, exist_ok=True)
                    stage_release_file(checked_path(backup,'replaced/'+name), restored,
                                       shared_weight=name in public_names and weight(name))
                    restored.replace(out)
                else:
                    out.unlink(missing_ok=True)
            except OSError as restore_error:
                failures.append(name+': '+str(restore_error))
        atomic_json(backup/'failure.json',{'error':str(exc),'rollback_errors':failures})
        if failures:
            raise RuntimeError('Обновление прервано; не все файлы восстановлены. Резервная копия: '+str(backup)) from exc
        raise
    try:
        commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=CODE_ROOT, text=True, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)).strip()
    except (OSError,subprocess.SubprocessError):
        commit = None
    version_path = CODE_ROOT/'VERSION'
    version = version_path.read_text(encoding='utf-8').strip() if version_path.is_file() else None
    report = {'built_at': stamp, 'source_commit': commit, 'version': version,
              'path': str(target), 'files_verified': len(verified), 'files_in_manifest': len(records),
              'bytes': sum(x['bytes'] for x in records.values()), 'updated': updated, 'removed_files': removed,
              'sha256': 'program files checked; model files checked by size only, retained hashes not rechecked',
              'includes_models': edition == 'full', 'includes_rife': True, 'mode': 'code-only' if code_only else 'full', 'gpu_test': 'Not run; packaging-only verification', 'backup': str(backup)}
    for key in ('public_sanitized', 'release_kind', 'patch_required', 'applied_patch', 'applied_overlay'):
        if previous_build.get('version') == version and key in previous_build:
            report[key] = previous_build[key]
    atomic_json(backup / 'report.json', report)
    save_previous('BUILD.json')
    from .distribution_layout import release_version
    report.update(distribution_version=release_version(CODE_ROOT), edition=edition)
    atomic_json(target / 'BUILD.json', {k: v for k, v in report.items() if k not in ('path', 'backup')})
    return report
