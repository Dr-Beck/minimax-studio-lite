"""Verify a finished Lite against the current public Full before packaging."""
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath

from .folder_distribution import checked_path, digest, private_release_path
from .lite_models import LITE_BUNDLED_MODELS


def verify(full, lite, *, hash_lite):
    full, lite = Path(full).resolve(), Path(lite).resolve()
    def load(root, name):
        return json.loads((root / name).read_text(encoding='utf-8-sig'))
    fm, lm = load(full, 'bundle-manifest.json'), load(lite, 'bundle-manifest.json')
    fb, lb = load(full, 'BUILD.json'), load(lite, 'BUILD.json')
    if (fm.get('schema') != 1 or fm.get('includes_models') is not True or fm.get('public_sanitized') is not True
            or lm.get('schema') != 1 or lm.get('includes_models') is not False or lm.get('public_sanitized') is not True
            or fb.get('edition') != 'full' or lb.get('edition') != 'lite' or lb.get('mode') != 'from-full'):
        raise ValueError('Expected sanitized Full and Lite built from Full')
    for key in ('version', 'distribution_version', 'source_commit'):
        if not fb.get(key) or fb.get(key) != lb.get(key):
            raise ValueError('Full and Lite release identity differs: ' + key)
    for name, key in (('VERSION', 'version'), ('DISTRIBUTION_VERSION', 'distribution_version')):
        if (full / name).read_text(encoding='utf-8-sig').strip() != fb[key] or (lite / name).read_text(encoding='utf-8-sig').strip() != fb[key]:
            raise ValueError('Release version file differs: ' + name)
    def rows(manifest):
        entries = manifest['files']
        result = {row['path']: row for row in entries}
        if len(result) != len(entries) or len({name.casefold() for name in result}) != len(result):
            raise ValueError('Duplicate manifest paths')
        for name in result:
            if (not name or PurePosixPath(name).is_absolute() or PureWindowsPath(name).drive
                    or '\\' in name or private_release_path(name) or any(part in ('', '.', '..') for part in name.split('/'))):
                raise ValueError('Unsafe manifest path: ' + name)
        return result
    fr, lr = rows(fm), rows(lm)
    from .preview_decoder import check_release
    check_release(full, fr)
    check_release(lite, lr)
    registry_name = 'integrations/release/model-allowlist.json'
    registry_file = checked_path(full, registry_name)
    registry_row = fr[registry_name]
    if registry_file.stat().st_size != registry_row['bytes'] or digest(registry_file) != registry_row['sha256']:
        raise ValueError('Full model registry differs from manifest')
    registry = load(full, registry_name)['files']
    from .patch_installer import SMALL_MODELS
    excluded = set()
    for item in registry:
        name = item['path']
        if name in excluded or name not in fr or any(fr[name].get(k) != item.get(k) for k in ('bytes', 'sha256')):
            raise ValueError('Model registry differs from Full: ' + name)
        if name not in SMALL_MODELS and name not in LITE_BUNDLED_MODELS:
            excluded.add(name)
    for name, (size, sha) in LITE_BUNDLED_MODELS.items():
        if name not in fr or fr[name].get('bytes') != size or fr[name].get('sha256') != sha:
            raise ValueError('Lite model dependency differs from public model registry: ' + name)
    if set(fr) - excluded != set(lr) or any(fr[name] != lr[name] for name in lr):
        raise ValueError('Lite manifest differs from Full minus registered weights')
    if lb.get('files_in_manifest') != len(lr) or set(lb.get('excluded_models', [])) != excluded:
        raise ValueError('Lite build inventory differs from Full')
    if fm.get('directories', []) != lm.get('directories', []):
        raise ValueError('Lite directory manifest differs from Full')
    def tree(root):
        files, directories = set(), set()
        pending = [(root, '')]
        while pending:
            parent, prefix = pending.pop()
            with os.scandir(parent) as entries:
                for entry in entries:
                    name = prefix + entry.name
                    if entry.is_symlink() or getattr(os.path, 'isjunction', lambda _: False)(entry.path):
                        raise ValueError('Unexpected release link: ' + name)
                    if entry.is_dir(follow_symlinks=False):
                        directories.add(name)
                        pending.append((Path(entry.path), name + '/'))
                    elif entry.is_file(follow_symlinks=False): files.add(name)
                    else: raise ValueError('Unsupported release entry: ' + name)
        return files, directories
    ff, fd = tree(full)
    lf, ld = tree(lite)
    metadata = {'BUILD.json', 'bundle-manifest.json'}
    differences = [('лишний файл Full', ff - set(fr) - metadata),
                   ('отсутствует файл Full', set(fr) - ff),
                   ('лишний файл Lite', lf - set(lr) - metadata),
                   ('отсутствует файл Lite', set(lr) - lf),
                   ('каталог Full отсутствует в Lite', fd - ld),
                   ('лишний каталог Lite', ld - fd)]
    for description, names in differences:
        if names:
            raise ValueError(description + ': ' + ', '.join(sorted(names)[:10]) +
                '. Проверьте чистую издательскую Full; нужные пустые каталоги зарегистрируйте в studio/release_directories.py и пересоберите Full.')
    if hash_lite:
        for name, row in lr.items():
            path = checked_path(lite, name)
            if path.stat().st_size != row['bytes'] or digest(path) != row['sha256']:
                raise ValueError('Lite file differs from Full manifest: ' + name)
