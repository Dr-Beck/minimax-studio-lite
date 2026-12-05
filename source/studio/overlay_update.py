"""Publisher baselines and constant-work metadata for ordinary ZIP overlays."""
import json
from pathlib import Path
import re
import zipfile

from .distribution_layout import destination
from .patch_installer import permitted
from .storage import atomic_json, read_json


def bases_folder(root):
    return Path(root) / 'Сборки/служебное/overlay-bases'


def capture_base(root, edition):
    """Called BEFORE a distribution refresh. No file traversal or hashing."""
    target = destination(Path(root), edition)
    build = read_json(target / 'BUILD.json', {})
    version = build.get('version')
    if not version or not re.fullmatch(r'[0-9]+(?:\.[0-9]+)*', version):
        return
    path = bases_folder(root) / f'{version}-{edition}.json'
    if path.exists():
        return path
    manifest = read_json(target / 'bundle-manifest.json', {})
    if not manifest.get('files'):
        return
    atomic_json(path, {'version': version, 'edition': edition,
                      'files': [r for r in manifest['files'] if permitted(r['path'])]})
    return path


def import_legacy_base(root, archive_path):
    """Migrate a previously published cumulative manifest; never unpack its payload."""
    root = Path(root)
    original = read_json(root / 'Сборки/служебное/patch-baseline-1.0.json')
    if not original:
        raise ValueError('Нет исходного манифеста старых накопительных патчей.')
    with zipfile.ZipFile(archive_path) as archive:
        names = [n for n in archive.namelist() if n.endswith('/patch.json')]
        if len(names) != 1:
            raise ValueError('Не найден однозначный манифест старого патча.')
        spec = json.loads(archive.read(names[0]))
    files = {r['path']: r for r in original['files'] if permitted(r['path'])}
    files.update({r['path']: r for r in spec['files'] if permitted(r['path'])})
    for name in spec.get('removed', []):
        files.pop(name, None)
    version = spec['app_version']
    if not re.fullmatch(r'[0-9]+(?:\.[0-9]+)*', version):
        raise ValueError('Некорректная версия старого патча.')
    for edition in ('full', 'lite'):
        path = bases_folder(root) / f'{version}-{edition}.json'
        if not path.exists():
            atomic_json(path, {'version': version, 'edition': edition, 'files': list(files.values()),
                               'source': Path(archive_path).name})


def apply_metadata(root):
    """Update only BUILD.json on first launch; NEVER scan/hash/copy installed files.

    bundle-manifest.json remains the base inventory. UPDATE.json is its overlay.
    The archive was verified by the publisher; this is not a client verification.
    """
    root = Path(root)
    path = root / 'UPDATE.json'
    if not path.is_file() or path.stat().st_size > 4 * 1024 * 1024:
        return False
    spec = read_json(path, {})
    if spec.get('format') != 'overlay' or spec.get('schema') != 2:
        return False
    if spec.get('app_version') != (root / 'VERSION').read_text('utf-8').strip():
        return False
    build = read_json(root / 'BUILD.json', {})
    marker = {'version': spec['app_version'], 'source_commit': spec.get('source_commit')}
    if build.get('applied_overlay') == marker:
        return False
    old_version = build.get('version')
    bases = spec.get('base_versions')
    if bases and old_version and old_version not in bases:
        message = ('Патч предназначен для версий ' + ', '.join(bases) +
                   ', а установлена ' + str(old_version) +
                   '. Файлы уже заменены; установите подходящую сборку заново или возьмите правильный патч. '
                   'Проекты, настройки и модели не удалялись.')
        error_path = root / 'runtime/update-error.txt'
        error_path.parent.mkdir(parents=True, exist_ok=True)
        error_path.write_text(message + '\n', encoding='utf-8')
        build['update_error'] = message
        atomic_json(root / 'BUILD.json', build)
        return False
    rows = spec.get('files', [])
    if not all(isinstance(r, dict) and permitted(r.get('path', '')) for r in rows):
        raise ValueError('Некорректный список файлов UPDATE.json')
    build.setdefault('base_manifest_version', build.get('version'))
    overlay = {r['path']: r for r in build.get('overlay_files', [])}
    overlay.update({r['path']: r for r in rows})
    build.update(version=spec['app_version'], distribution_version=spec['release'],
                 source_commit=spec.get('source_commit'), applied_overlay=marker,
                 mode='zip-overlay', overlay_manifest='UPDATE.json', files_verified=0,
                 updated=[r['path'] for r in rows],
                 overlay_files=list(overlay.values()),
                 sha256='Payload verified by publisher; no client file scan or hashing')
    build.pop('update_error', None)
    (root / 'runtime/update-error.txt').unlink(missing_ok=True)
    atomic_json(root / 'BUILD.json', build)
    return True
