"""Standalone, stdlib-only cumulative updater; copied into the patch archive."""
import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import shutil
import subprocess
import sys

ROOT_FILES = {'app.py', 'agent.py', 'studio_events.py', 'studio-events.cmd', 'engine_bootstrap.py', 'MiniMax Studio.exe',
              'VERSION', 'DISTRIBUTION_VERSION', 'RELEASE_NOTES.md', 'scripts/build_semantic_master.ps1'}
PREFIXES = ('studio/', 'frontend/', 'integrations/', 'engine/custom_nodes/',
            'runtime/python/', 'runtime/vendor/', 'runtime/bin/', 'runtime/codex/',
            'runtime/face_refine/python/', 'MiniMaxRuntime/ComfyUI/', 'MiniMaxRuntime/python_embeded/')
DENIED = ('MiniMaxRuntime/ComfyUI/models/', 'engine/models/', 'runtime/face_refine/models/')
LOCAL_NATIVE_SELFTEST = 'engine/custom_nodes/H3-Optimizations/native/selftest.json'
WEIGHTS = {'.safetensors', '.ckpt', '.gguf', '.pt', '.pth', '.onnx', '.pkl', '.pickle', '.h5'}
PREVIEW_ASSET = 'studio/preview_assets/taeh3.zip'
PREVIEW_LICENSE = 'studio/preview_assets/TAEH3-LICENSE.txt'
SMALL_MODELS = {
    PREVIEW_ASSET: '0e8678ab2d6805e4b3314d0aa9f74433cea115207c3bd2b1f469e86bc8d3d8b2',
    'studio/motion_pose_assets/person_detection_mediapipe_2023mar.onnx': '47fd5599d6fa17608f03e0eb0ae230baa6e597d7e8a2c8199fe00abea55a701f',
    'studio/motion_pose_assets/pose_estimation_mediapipe_2023mar.onnx': '9d89c599319a18fb7d2e28451a883476164543182bafca5f09eb2cf767ed2f3f',
    'runtime/face_refine/models/face_yolov8m.pt': '717923c19b3f4bbf5250b728f1fa6b2cb72a33aed1d236ea9caf0e21ad943e5f',
    'MiniMaxRuntime/ComfyUI/models/frame_interpolation/rife_v4.26.safetensors': '151874592c877740e5db11522f4514df569eeafb0a0fcb2696f16e9e8d317c94',
}
MODEL_CATEGORIES = ('diffusion_models', 'text_encoders', 'vae', 'loras', 'latent_upscale_models', 'frame_interpolation')


def permitted(name):
    if not isinstance(name, str) or '\\' in name or ':' in name:
        return False
    if name == LOCAL_NATIVE_SELFTEST:
        return False
    if name in SMALL_MODELS:
        return True
    if name.casefold().startswith('studio/preview_assets/'):
        return name == PREVIEW_LICENSE
    parts = PurePosixPath(name)
    path_hook = name.endswith('.pth') and '/site-packages/' in name
    return bool(parts.parts and not parts.is_absolute() and not PureWindowsPath(name).drive
        and all(x not in ('', '.', '..') for x in name.split('/'))
        and (name in ROOT_FILES or name.startswith(PREFIXES)) and not name.startswith(DENIED)
        and (Path(name).suffix.lower() not in WEIGHTS or path_hook)
        and not any(x.startswith('.') or x in ('auth.json', 'credentials.json', '__pycache__') for x in parts.parts))


def safe(root, name):
    path = root/name
    if not path.resolve().is_relative_to(root.resolve()) or path.resolve() == root.resolve():
        raise ValueError('Путь за пределами Studio: ' + name)
    for item in (path, *path.parents):
        if item == root.parent:
            break
        if item.is_symlink() or getattr(item, 'is_junction', lambda: False)():
            raise ValueError('Ссылка вместо файла/папки: ' + str(item))
    return path


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(8*1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()


def ensure_model_layout(root, *, replace_guide=False):
    """Shared by startup, both builders and this standalone updater."""
    root = Path(root).resolve()
    safe(root, 'Input').mkdir(parents=True, exist_ok=True)
    for prefix in ('engine/models', 'MiniMaxRuntime/ComfyUI/models'):
        for category in MODEL_CATEGORIES:
            safe(root, prefix + '/' + category).mkdir(parents=True, exist_ok=True)
    guide = safe(root, 'engine/models/КУДА КЛАСТЬ МОДЕЛИ.txt')
    if replace_guide or not guide.exists():
        guide.write_text('Модели можно класть в подпапки здесь, без переименования файлов.\n'
            'diffusion_models — основные модели H3.\n'
            'text_encoders — текстовые энкодеры (INT4/NVFP4/INT8).\n'
            'vae — видео- и аудио-VAE.\nloras — LoRA, можно создавать свои подпапки.\n'
            'latent_upscale_models — дополнительные совместимые апскейлеры.\n'
            'frame_interpolation — RIFE для частоты кадров.\n'
            'В Studio нажмите обновление списка моделей. Выберите энкодер и нужные LoRA.\n', encoding='utf-8')


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.patch-tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(path)


def prune_empty_parents(root, path):
    """Empty retired dist-info directories can shadow installed Python metadata."""
    parent = path.parent
    while parent != root:
        safe(root, parent.relative_to(root).as_posix())
        try:
            parent.rmdir()  # Never recursive: unmanaged contents are preserved.
        except FileNotFoundError:
            pass
        except OSError:
            break
        parent = parent.parent


def ensure_idle(root):
    if os.name != 'nt':
        return
    # No process is killed. The updater itself is the only allowed local Python.
    script = r'''$ErrorActionPreference='Stop'; $r=$env:STUDIO_PATCH_ROOT; $own=[int]$env:STUDIO_PATCH_PID;
$ui=$env:MINIMAX_UPDATE_DISPLAY
$validUI=$ui -and ([IO.Path]::GetDirectoryName($ui) -eq (Join-Path $r 'runtime\auto-update')) -and ([IO.Path]::GetFileName($ui) -match '^display-[a-f0-9]{32}$')
$busy=Get-CimInstance Win32_Process | Where-Object { $_.ProcessId -ne $own -and
 (-not ($validUI -and $_.ProcessId -eq [int]$env:MINIMAX_UPDATE_DISPLAY_PID -and $_.ExecutablePath -eq (Join-Path $ui 'StudioUpdate.exe'))) -and
 (($_.ExecutablePath -and $_.ExecutablePath.StartsWith($r+'\',[StringComparison]::OrdinalIgnoreCase)) -or
 ($_.Name -like 'python*' -and $_.CommandLine -and $_.CommandLine.Contains($r) -and ($_.CommandLine -match 'app.py|engine_bootstrap.py'))) };
if ($busy) { Write-Output 'BUSY' }'''
    env = dict(os.environ, STUDIO_PATCH_ROOT=str(root.resolve()), STUDIO_PATCH_PID=str(os.getpid()))
    result = subprocess.run(['powershell.exe','-NoProfile','-Command',script],env=env,capture_output=True,
        timeout=30,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode or b'BUSY' in result.stdout:
        raise ValueError('Закройте Studio и её движок, затем снова запустите обновление. Процессы не останавливались.')


def apply(package, root, *, on_backup=None):
    package, root = Path(package).resolve(), Path(root).resolve()
    patch = read(safe(package, 'patch.json'))
    if patch.get('format') == 'cumulative-verified':
        return apply_cumulative(package, root, patch, on_backup=on_backup)
    build_path, manifest_path = safe(root,'BUILD.json'), safe(root,'bundle-manifest.json')
    build, manifest = read(build_path), read(manifest_path)
    if patch.get('schema') != 1 or patch.get('family') not in ('MiniMax Studio','MiniMax Studio 1.x') or not (root/'MiniMax Studio.exe').is_file():
        raise ValueError('Нужна совместимая сборка MiniMax Studio.')
    release = str(build.get('distribution_version', '1.0'))
    def version(value):
        try:
            result=tuple(int(x) for x in value.split('.'))
            if not result or result[0]<1 or any(x<0 for x in result):raise ValueError()
            return result
        except (ValueError, AttributeError):raise ValueError('Неизвестная версия Studio.')
    if version(release)>version(patch['release']):
        raise ValueError('Установленный комплект новее этого патча. Понижение версии запрещено.')
    if version(build['version']) > version(patch['app_version']):
        raise ValueError('Установленная Studio новее этого патча. Понижение версии запрещено.')
    ensure_idle(root)
    rows = patch.get('files', [])
    removed = patch.get('removed', [])
    names = [row['path'] for row in rows] + removed
    if len(names) != len(set(names)) or any(not permitted(n) for n in names):
        raise ValueError('Патч содержит повторные или запрещённые пути. Ничего не изменено.')
    old = {r['path']: r for r in manifest['files']}
    desired_hashes = {r['path']: r['sha256'] for r in rows}
    # Verify the entire payload and all affected local files BEFORE any replacement.
    for row in rows:
        source = safe(package, 'payload/' + row['path'])
        if source.stat().st_size != row['bytes'] or digest(source) != row['sha256']:
            raise ValueError('Повреждён патч: ' + row['path'])
        if row['path'] in SMALL_MODELS and row['sha256'] != SMALL_MODELS[row['path']]:
            raise ValueError('Непроверенная вспомогательная модель: ' + row['path'])
    unchanged=set()
    for name in names:
        target = safe(root,name)
        if target.exists():
            expected = old.get(name,{}).get('sha256')
            desired = desired_hashes.get(name)
            actual=digest(target) if target.is_file() else None
            if not target.is_file() or actual not in (expected, desired):
                raise ValueError('Файл изменён вручную; сохраните его отдельно перед обновлением: ' + name)
            if desired and actual==desired:unchanged.add(name)
    work_rows=[r for r in rows if r['path'] not in unchanged]
    work_names=[n for n in names if n not in unchanged]
    needed = sum(r['bytes'] for r in work_rows) + sum(safe(root,n).stat().st_size for n in work_names if safe(root,n).is_file())
    if shutil.disk_usage(root).free < needed + 64*1024**2:
        raise ValueError('Недостаточно места для обновления и резервной копии.')
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    backup = safe(root,'runtime/update-backups/' + stamp)
    backup.mkdir(parents=True)
    changes = []
    try:
        for name in [*work_names, 'bundle-manifest.json', 'BUILD.json']:
            target = safe(root,name)
            exists = target.is_file()
            if exists:
                saved = backup/'files'/name
                saved.parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(target,saved)
            changes.append((name,exists))
        write(backup/'receipt.json',{'state':'prepared','files':changes,'to':patch['release']})
        for row in work_rows:
            target = safe(root,row['path']);target.parent.mkdir(parents=True,exist_ok=True)
            staged = backup/'new'/row['path'];staged.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(safe(package,'payload/'+row['path']),staged)
            if digest(staged) != row['sha256']:
                raise ValueError('Ошибка записи: ' + row['path'])
            staged.replace(target)
        for row in rows:old[row['path']] = row
        for name in removed:
            target = safe(root,name)
            target.unlink(missing_ok=True);old.pop(name,None)
            prune_empty_parents(root, target)
        manifest['files'] = list(old.values())
        ensure_model_layout(root)
        build.update(version=patch['app_version'],distribution_version=patch['release'],source_commit=patch['source_commit'],
            bytes=sum(r['bytes'] for r in old.values()),files_in_manifest=len(old),applied_patch=patch['release'],patched_at=stamp)
        write(manifest_path,manifest);write(build_path,build)
        write(backup/'receipt.json',{'state':'applied','files':changes,'to':patch['release']})
    except Exception:
        failures=[]
        for name,existed in reversed(changes):
            try:
                target=safe(root,name)
                if existed:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(backup/'files'/name,target)
                else:target.unlink(missing_ok=True)
            except OSError:failures.append(name)
        if failures:raise RuntimeError('Не удалось полностью откатить обновление. Резервная копия: '+str(backup))
        raise
    return {'release':patch['release'],'app_version':patch['app_version'],'backup':str(backup),'files':len(rows),'replaced_files':len(work_rows),
            'message':'Studio обновлена. Модели, проекты, настройки и авторизация сохранены.'}


def apply_cumulative(package, root, patch, *, on_backup=None):
    """Repair managed files from a verified payload, backing up any replaced state."""
    package, root = Path(package).resolve(), Path(root).resolve()
    if patch.get('schema') != 3 or patch.get('family') != 'MiniMax Studio' or not (root/'MiniMax Studio.exe').is_file():
        raise ValueError('Нужна совместимая сборка MiniMax Studio.')
    def version(value):
        try:
            values = tuple(int(x) for x in str(value).split('.'))
            if len(values) != 2 or any(x < 0 for x in values): raise ValueError()
            return values
        except (ValueError, TypeError):
            raise ValueError('Неизвестная версия Studio; обратитесь за подходящим обновлением.')
    build_path, manifest_path = safe(root,'BUILD.json'), safe(root,'bundle-manifest.json')
    build, manifest = read(build_path), read(manifest_path)
    current = version(build.get('version'))
    target_version, earliest = version(patch['app_version']), version(patch['minimum_version'])
    if current > target_version:
        raise ValueError('Установленная Studio новее этого патча. Понижение версии запрещено.')
    if current < earliest:
        raise ValueError('Этот патч поддерживает Studio начиная с ' + patch['minimum_version'] + '.')
    supported = patch.get('supported_base_snapshots')
    if supported is not None and build.get('version') not in supported and current != target_version:
        raise ValueError('Эта версия не входит в проверенный набор баз обновления: ' + str(build.get('version')))
    if build.get('distribution_version') and version(build['distribution_version']) > version(patch['release']):
        raise ValueError('Установленный комплект новее этого патча. Понижение версии запрещено.')
    # A previously extracted overlay may already have replaced VERSION and UPDATE.json.
    # Guard both against downgrade, but allow any supported intermediate version.
    for name, maximum in (('VERSION', target_version), ('DISTRIBUTION_VERSION', version(patch['release']))):
        path = safe(root, name)
        if path.is_file() and version(path.read_text(encoding='utf-8').strip()) > maximum:
            raise ValueError('Файлы Studio новее этого патча. Понижение версии запрещено.')
    pending = safe(root, 'UPDATE.json')
    if pending.is_file():
        prior = read(pending)
        if prior.get('app_version') and version(prior['app_version']) > target_version:
            raise ValueError('Распакованный патч новее этого обновления. Понижение версии запрещено.')
    ensure_idle(root)
    all_rows = patch.get('files', [])
    names = [r.get('path') for r in all_rows]
    if not all_rows or len(names) != len(set(names)) or any(not permitted(n) for n in names):
        raise ValueError('Патч содержит повторные или запрещённые пути. Ничего не изменено.')
    edition = build.get('edition')
    if edition not in ('full', 'lite'):
        raise ValueError('Не удалось определить тип сборки Full/Lite.')
    if edition not in patch.get('editions', ['lite', 'full']):
        raise ValueError('Обновление предназначено для другой редакции Studio.')
    rows = [row for row in all_rows if edition in row.get('editions', ['full', 'lite'])]
    old = {r['path']: r for r in manifest['files']}
    work = []
    # Verify the complete archive before any local replacement. Known historical
    # hashes admit mixed official ZIPs; unknown edits are never overwritten.
    for row in all_rows:
        name = row['path']; source = safe(package, 'payload/' + name)
        if source.stat().st_size != row['bytes'] or digest(source) != row['sha256']:
            raise ValueError('Повреждён патч: ' + name)
        if name in SMALL_MODELS and row['sha256'] != SMALL_MODELS[name]:
            raise ValueError('Непроверенная вспомогательная модель: ' + name)
    for row in rows:
        name = row['path']; target = safe(root, name)
        if target.exists():
            if not target.is_file(): raise ValueError('Папка вместо файла: ' + name)
            actual = digest(target)
            allowed = set(row.get('previous_sha256', [])) | {row['sha256']}
            if old.get(name, {}).get('sha256'): allowed.add(old[name]['sha256'])
            if actual not in allowed:
                raise ValueError('Неизвестное изменение файла; сохраните его отдельно перед обновлением: ' + name)
            if actual == row['sha256']: continue
        work.append(row)
    needed = sum(r['bytes'] for r in work) + sum(safe(root,r['path']).stat().st_size for r in work if safe(root,r['path']).is_file())
    if shutil.disk_usage(root).free < needed + 64*1024**2:
        raise ValueError('Недостаточно места для обновления и резервной копии.')
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    backup = safe(root,'runtime/update-backups/' + stamp); backup.mkdir(parents=True)
    changes = []
    try:
        for name in [*(r['path'] for r in work), 'bundle-manifest.json', 'BUILD.json', 'UPDATE.json']:
            target = safe(root,name); exists = target.is_file()
            if exists:
                saved = safe(backup, 'files/' + name); saved.parent.mkdir(parents=True,exist_ok=True); shutil.copy2(target,saved)
            changes.append((name,exists))
        write(backup/'receipt.json',{'state':'prepared','files':changes,'to':patch['release']})
        if on_backup is not None:
            on_backup(backup)
        for row in work:
            name=row['path']; target=safe(root,name); target.parent.mkdir(parents=True,exist_ok=True)
            staged=safe(backup,'new/'+name);staged.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(safe(package,'payload/'+name),staged)
            if digest(staged)!=row['sha256']:raise ValueError('Ошибка записи: '+name)
            staged.replace(target)
        for row in rows:
            old[row['path']]={k:row[k] for k in ('path','bytes','sha256')}
        manifest['files']=list(old.values())
        pending.unlink(missing_ok=True)
        ensure_model_layout(root)
        build.update(version=patch['app_version'],distribution_version=patch['release'],source_commit=patch['source_commit'],
                     bytes=sum(r['bytes'] for r in old.values()),files_in_manifest=len(old),applied_patch=patch['release'],
                     patched_at=stamp,mode='cumulative-verified',files_verified=len(rows),
                     updated=[r['path'] for r in rows],
                     sha256='Cumulative payload and affected installed files verified; unchanged external runtime and model files not rechecked')
        for key in ('update_error','applied_overlay','overlay_files','overlay_manifest','base_manifest_version'):
            build.pop(key,None)
        write(manifest_path,manifest);write(build_path,build)
        write(backup/'receipt.json',{'state':'applied','files':changes,'to':patch['release']})
    except Exception:
        failures=[]
        for name,existed in reversed(changes):
            try:
                target=safe(root,name)
                if existed:
                    target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(safe(backup,'files/'+name),target)
                else:target.unlink(missing_ok=True)
            except OSError:failures.append(name)
        if failures:raise RuntimeError('Не удалось полностью откатить обновление. Резервная копия: '+str(backup))
        raise
    safe(root, 'runtime/update-error.txt').unlink(missing_ok=True)
    return {'release':patch['release'],'app_version':patch['app_version'],'backup':str(backup),'files':len(rows),
            'replaced_files':len(work),'message':'Studio обновлена. Модели, проекты, настройки и авторизация сохранены.'}


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target',type=Path,default=Path(__file__).resolve().parent.parent)
    args=parser.parse_args()
    try:
        result=apply(Path(__file__).resolve().parent,args.target)
        print(result['message']);print('Версия:',result['release']);print('Резервная копия:',result['backup'])
    except Exception as exc:
        print('Обновление остановлено:',str(exc));sys.exit(1)
