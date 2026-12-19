"""Sanitize publisher-owned kits and export source without development history."""
from pathlib import Path
import csv
import io
import json
import shutil
import subprocess

from .folder_distribution import checked_path, digest, PRIVATE_DISTRIBUTION, private_release_path
from .storage import atomic_json

PRIVATE = PRIVATE_DISTRIBUTION + ('runtime/face_refine_cache', 'runtime/engine-process.json', 'runtime/triton',
           'runtime/desktop-closed.txt', 'engine/extra_model_paths.yaml')


def sanitize(root, target, source_root):
    """Only call on a verified, idle publisher distribution, never a user install."""
    root, target, source_root = map(Path, (root, target, source_root))
    from .distribution_layout import destination
    if target.resolve() not in [destination(root, e).resolve() for e in ('lite', 'full')]:
        raise ValueError('Public sanitation is restricted to publisher kits')
    from .patch_installer import ensure_idle
    ensure_idle(target)
    manifest = json.loads((target/'bundle-manifest.json').read_text('utf-8'))
    records = {x['path']: x for x in manifest['files']}
    from .preview_decoder import check_release
    check_release(target, records)
    policy = json.loads((source_root/'integrations/release/model-allowlist.json').read_text('utf-8'))
    allowed_models = {x['path']: x for x in policy['files']}
    from .patch_installer import SMALL_MODELS
    for name, sha in SMALL_MODELS.items():
        if name in allowed_models and allowed_models[name].get('sha256') != sha:
            raise ValueError('Support model conflicts with public allowlist: ' + name)
        allowed_models.setdefault(name, {'sha256': sha})
    from .model_free_bundle import WEIGHTS
    def private(name):
        return (private_release_path(name) or Path(name).name == 'direct_url.json'
                or any(name == p or name.startswith(p + '/') for p in PRIVATE)
                or '__pycache__' in Path(name).parts
                or Path(name).suffix.lower() == '.pyc'
                or ('/models/' in name and Path(name).suffix.lower() in WEIGHTS
                    and name not in allowed_models))
    files = [p for p in target.rglob('*') if p.is_file()]
    # Resolve every candidate before any mutation; refuse links/junctions.
    for p in files:
        checked_path(target, p.relative_to(target).as_posix())
    from datetime import datetime
    backup = checked_path(root, 'runtime/qa/public-release-backup/' + datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    removed = []
    for p in files:
        name = p.relative_to(target).as_posix()
        if not private(name):
            continue
        saved = checked_path(backup, name)
        saved.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(p), str(saved))
        removed.append(name)
        records.pop(name, None)
    # pip's provenance is not needed at runtime. Keep RECORD internally consistent.
    for name in removed:
        if not name.endswith('.dist-info/direct_url.json'):
            continue
        record_name = str(Path(name).with_name('RECORD')).replace('\\', '/')
        record = checked_path(target, record_name)
        if record.is_file():
            rows = list(csv.reader(io.StringIO(record.read_text('utf-8'))))
            rows = [r for r in rows if r and not r[0].endswith('/direct_url.json')]
            data = io.StringIO(newline='')
            csv.writer(data, lineterminator='\n').writerows(rows)
            record.write_text(data.getvalue(), encoding='utf-8', newline='')
            records[record_name] = {'path': record_name, 'bytes': record.stat().st_size, 'sha256': digest(record)}
    from .settings import DEFAULTS
    settings = dict(DEFAULTS)
    settings.update({
        'comfy_path':'MiniMaxRuntime/ComfyUI', 'python_path':'MiniMaxRuntime/python_embeded/python.exe',
        'text_encoder':'qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors', 'auto_discover':True,
        'agent_control_enabled':False})
    atomic_json(target/'data/settings.json', settings)
    from .model_free_bundle import model_downloads_payload
    atomic_json(target/'MODEL_DOWNLOADS.json', model_downloads_payload())
    # These standard Python package hooks contain no machine-specific paths.
    # Keep them in the Full baseline so Lite receives the identical runtime.
    hooks = source_root/'integrations/release/python-path-hooks'
    packages = target/'MiniMaxRuntime/python_embeded/Lib/site-packages'
    import base64, hashlib
    expected_hooks = {'_pynvml_redirector.pth': 'MrLkEmsOiXzyx149UHcjPDpXM7uoHOCpiZuuToV8pmQ',
                      'google_generativeai-0.8.6-py3.13-nspkg.pth': 'SSGHNp7YlGakPsphxkWm0fKg3pzrfQYRQ42ZPtiPF-4'}
    for name in ('_pynvml_redirector.pth', 'site-packages/_pynvml_redirector.pth', 'google_generativeai-0.8.6-py3.13-nspkg.pth'):
        source = hooks/Path(name).name
        encoded = base64.urlsafe_b64encode(hashlib.sha256(source.read_bytes()).digest()).decode().rstrip('=')
        if encoded != expected_hooks[source.name]:
            raise ValueError('Python hook differs from installed package RECORD: ' + name)
        dest = checked_path(target, 'MiniMaxRuntime/python_embeded/Lib/site-packages/' + name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, dest)
        relative = dest.relative_to(target).as_posix()
        records[relative] = {'path':relative, 'bytes':dest.stat().st_size, 'sha256':digest(dest)}
    # Pin model inventory to the reviewed publisher allowlist; unchanged large
    # weights retain existing hashes, explicitly not a new raw model hash check.
    for name, row in records.items():
        if name in allowed_models:
            expected = allowed_models[name]
            if any(row.get(k) != value for k, value in expected.items() if k in ('bytes', 'sha256')):
                raise ValueError('Model differs from public allowlist: ' + name)
    for name in ('data/settings.json', 'MODEL_DOWNLOADS.json', 'ПЕРВЫЙ ЗАПУСК.txt'):
        p = checked_path(target, name)
        records[name] = {'path':name, 'bytes':p.stat().st_size, 'sha256':digest(p)}
    manifest['files'] = sorted(records.values(), key=lambda x:x['path'])
    from .release_directories import manifest_directories
    manifest['directories'] = manifest_directories(target)
    manifest['public_sanitized'] = True
    atomic_json(target/'bundle-manifest.json', manifest)
    build = json.loads((target/'BUILD.json').read_text('utf-8'))
    for field in ('updated', 'removed_files'):
        if isinstance(build.get(field), list):
            build[field] = [name for name in build[field] if isinstance(name, str) and not private_release_path(name)]
    build.update(public_sanitized=True, release_kind='standalone', patch_required=False,
                 files_in_manifest=len(records), bytes=sum(x['bytes'] for x in records.values()))
    atomic_json(target/'BUILD.json', build)
    actual = {p.relative_to(target).as_posix() for p in target.rglob('*') if p.is_file()}
    unexpected = actual - set(records) - {'BUILD.json','bundle-manifest.json'}
    missing = set(records) - actual
    if unexpected or missing:
        raise ValueError('Inventory mismatch: ' + repr({'unexpected':sorted(unexpected),'missing':sorted(missing)}))
    report = {'removed':removed, 'files':len(records), 'edition':build['edition'],
              'models':'allowlist and retained manifest hashes; no fresh raw-weight hash',
              'source_commit':build['source_commit']}
    atomic_json(backup/'report.json', report)
    return report


def export_source(root, source_root):
    root, source_root = Path(root), Path(source_root)
    from .distribution_layout import release_version
    version = release_version(source_root)
    out = checked_path(root, 'Сборки/source/MiniMax-Studio-' + version)
    # Allowlist tracked program source only. No .git, private docs, tests with
    # user fixtures, development agent instructions or runtime are exported.
    names = subprocess.check_output(['git','ls-files','-z'],cwd=source_root).decode('utf-8').split('\0')
    prefixes = ('studio/', 'frontend/', 'integrations/', 'engine/custom_nodes/')
    exact = {'app.py','agent.py','engine_bootstrap.py','VERSION','DISTRIBUTION_VERSION','RELEASE_NOTES.md',
             'scripts/Launcher.cs','scripts/LauncherAssemblyInfo.cs','scripts/build_launcher.ps1',
             'scripts/build_semantic_master.ps1','scripts/refresh_folder_distribution.py',
             'scripts/build_model_free_distribution.py','scripts/build_full_distribution.py',
             'scripts/package_public_release.py', 'scripts/qa_runtime.py', 'scripts/run_qa.py'}
    selected = [n for n in names if n and (n in exact or n.startswith(prefixes))]
    # A new export is cheap; never overwrite an unrecognised existing folder.
    marker = out/'SOURCE_BUILD.json'
    if out.exists():
        if not marker.is_file():
            raise ValueError('Source destination already exists without publisher marker')
        for p in out.rglob('*'):
            checked_path(out, p.relative_to(out).as_posix())
        shutil.rmtree(out)
    out.mkdir(parents=True)
    records = []
    for name in selected:
        p = checked_path(source_root, name)
        dest = checked_path(out, name)
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(p,dest)
        records.append({'path':name,'bytes':dest.stat().st_size,'sha256':digest(dest)})
    readme = source_root/'integrations/release/README_PUBLIC.md'
    (out/'README.md').write_text(readme.read_text('utf-8').replace('(../refmods/README.md)', '(integrations/refmods/README.md)').replace('(THIRD_PARTY_NOTICES.md)', '(integrations/release/THIRD_PARTY_NOTICES.md)'),encoding='utf-8')
    (out/'.gitignore').write_text('runtime/\ndata/\nengine/models/\nengine/input/\nengine/output/\nengine/temp/\nengine/user/\nMiniMaxRuntime/\nOutput/\noutput/\nПерсонажи/\nПроекты/\nРеференсы/\nСборки/\n__pycache__/\n*.pyc\n.env*\nauth.json\ncredentials*.json\n',encoding='utf-8')
    atomic_json(marker, {'version':version,'source_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=source_root,text=True).strip(),
                         'history_included':False,'files':records})
    return {'path':str(out),'files':len(records),'history_included':False}


def archive_old_patches(root):
    from datetime import datetime
    root=Path(root)
    source=checked_path(root,'Сборки/Патчи')
    archive=checked_path(root,'Сборки/служебное/архив-патчей/standalone-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
    entries=list(source.iterdir()) if source.is_dir() else []
    for p in entries:
        checked_path(root,p.relative_to(root).as_posix())
        checked_path(root,(archive/p.name).relative_to(root).as_posix())
        if not p.is_file():raise ValueError('Unexpected directory in public patches')
    if entries:archive.mkdir(parents=True)
    for p in entries:shutil.move(str(p),str(archive/p.name))
    source.mkdir(parents=True,exist_ok=True)
    (source/'ПАТЧ НЕ НУЖЕН.txt').write_text('Выпуск 1.01 уже содержит изменения. Используйте свежую папку lite или full. Старые тестовые патчи находятся в служебном архиве и не входят в этот выпуск.\n',encoding='utf-8')
    return {'archived_patches':[p.name for p in entries]}
