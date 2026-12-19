"""Publish an independent Lite folder from the verified public Full manifest."""
import json
import hashlib
import errno
import os
import re
import shutil
import stat
import time
import uuid
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath, PureWindowsPath

from .folder_distribution import PRIVATE_DISTRIBUTION, checked_path, digest, private_release_path
from .lite_models import LITE_BUNDLED_MODELS
from .storage import atomic_json


def _rename_with_retry(source, target):
    """Retry only transient Windows sharing/access locks, never replace a destination."""
    source, target = Path(source), Path(target)
    delays = (.1, .2, .4)
    for attempt in range(len(delays) + 1):
        if target.exists() or target.is_symlink():
            raise FileExistsError('Refusing to replace existing path: ' + str(target))
        try:
            source.rename(target)
            return
        except OSError as exc:
            if os.name != 'nt' or getattr(exc, 'winerror', None) not in (5, 32, 33) or attempt == len(delays):
                raise
            time.sleep(delays[attempt])


@contextmanager
def _publisher_lock(root):
    lock = checked_path(root, 'runtime/build-backups/lite-publisher.lock')
    lock.parent.mkdir(parents=True, exist_ok=True)
    with lock.open('a+b') as handle:
        if os.name == 'nt':
            import msvcrt
            while True:
                try:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as exc:
                    if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK) and getattr(exc, 'winerror', None) not in (33, 36):
                        raise
                    time.sleep(.1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            if os.name == 'nt':
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


def _inventory(root, *, verify_hashes=False):
    """Verify a self-contained Lite and fingerprint its complete, link-free tree."""
    from .release_directories import allowed_directories
    manifest = json.loads((root / 'bundle-manifest.json').read_text(encoding='utf-8-sig'))
    info = json.loads((root / 'BUILD.json').read_text(encoding='utf-8-sig'))
    if (manifest.get('schema') != 1 or manifest.get('public_sanitized') is not True
            or manifest.get('includes_models') is not False or info.get('edition') != 'lite'
            or info.get('mode') != 'from-full' or not all(info.get(k) for k in ('version', 'distribution_version', 'source_commit'))):
        raise ValueError('Previous Lite has no verified release identity')
    rows = manifest['files']
    if not isinstance(rows, list) or info.get('files_in_manifest') != len(rows):
        raise ValueError('Invalid previous Lite inventory')
    expected = {'BUILD.json', 'bundle-manifest.json'}
    folded = {name.casefold() for name in expected}
    indexed = {}
    for row in rows:
        name = row['path']
        if (not isinstance(name, str) or not name or PurePosixPath(name).is_absolute()
                or PureWindowsPath(name).drive or '\\' in name
                or any(p in ('', '.', '..') for p in name.split('/'))
                or type(row['bytes']) is not int or row['bytes'] < 0
                or not re.fullmatch(r'[0-9a-f]{64}', row['sha256'])
                or name.casefold() in folded or private_release_path(name)):
            raise ValueError('Unsafe previous Lite manifest')
        expected.add(name)
        folded.add(name.casefold())
        indexed[name] = row
    for name, key in (('VERSION', 'version'), ('DISTRIBUTION_VERSION', 'distribution_version')):
        if (root / name).read_text(encoding='utf-8-sig').strip() != info[key]:
            raise ValueError('Previous Lite version differs')
    dirs = manifest.get('directories', [])
    if not isinstance(dirs, list) or any(x not in allowed_directories() for x in dirs):
        raise ValueError('Invalid previous Lite directories')
    expected_dirs = set(dirs)
    for name in list(expected) + dirs:
        p = PurePosixPath(name).parent
        while str(p) != '.':
            expected_dirs.add(str(p))
            p = p.parent
    files, directories, snapshot = set(), set(), []
    pending = [(root, '')]
    while pending:
        parent, prefix = pending.pop()
        with os.scandir(parent) as entries:
            for entry in entries:
                metadata = entry.stat(follow_symlinks=False)
                if stat.S_ISLNK(metadata.st_mode) or getattr(metadata, 'st_file_attributes', 0) & 0x400:
                    raise ValueError('Unexpected link in previous Lite')
                relative = prefix + entry.name
                if stat.S_ISDIR(metadata.st_mode):
                    directories.add(relative)
                    snapshot.append((relative, 'd'))
                    pending.append((entry.path, relative + '/'))
                elif stat.S_ISREG(metadata.st_mode):
                    files.add(relative)
                    row = indexed.get(relative)
                    if row and (metadata.st_size != row['bytes'] or (verify_hashes and digest(Path(entry.path)) != row['sha256'])):
                        raise ValueError('Previous Lite file differs: ' + relative)
                    snapshot.append((relative, 'f', metadata.st_size, metadata.st_mtime_ns))
                else:
                    raise ValueError('Unexpected entry in previous Lite')
    if files != expected or directories != expected_dirs:
        raise ValueError('Previous Lite contains missing or custom entries')
    return hashlib.sha256(json.dumps(sorted(snapshot), ensure_ascii=True).encode()).hexdigest()


def _prune_verified_backups(root, current):
    parent = checked_path(root, 'runtime/build-backups/lite')
    errors = []
    for marker in parent.glob('*.json'):
        if not re.fullmatch(r'[0-9a-f]{32}\.json', marker.name) or marker.stem == current.name:
            continue
        try:
            backup = checked_path(root, 'runtime/build-backups/lite/' + marker.stem)
            checked_path(root, 'runtime/build-backups/lite/' + marker.name)
            record = json.loads(marker.read_text(encoding='utf-8'))
            if record.get('schema') == 1 and _inventory(backup) == record.get('inventory'):
                shutil.rmtree(backup)
                marker.unlink()
        except OSError as exc:
            errors.append(str(exc))
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    return errors


def adopt_verified_backup(root, backup_name):
    """Explicitly register an existing publisher rollback after verifying its contents."""
    root = Path(root).resolve()
    if not re.fullmatch(r'[0-9a-f]{32}', backup_name):
        raise ValueError('Expected a publisher backup UUID')
    with _publisher_lock(root):
        backup = checked_path(root, 'runtime/build-backups/lite/' + backup_name)
        fingerprint = _inventory(backup, verify_hashes=True)
        marker = checked_path(root, 'runtime/build-backups/lite/' + backup_name + '.json')
        atomic_json(marker, {'schema': 1, 'inventory': fingerprint})
        return str(marker)


def build(full, target, check_cancel=lambda: None, *, strict_tree=False):
    target = Path(target).absolute()
    if (target.name == 'MiniMax Studio' and target.parent.name == 'lite'
            and target.parent.parent.name == 'Сборки'):
        root = target.parent.parent.parent
        checked_path(root, 'Сборки/lite/MiniMax Studio')
        with _publisher_lock(root):
            return _build(full, target, check_cancel, strict_tree=strict_tree, publisher_root=root)
    return _build(full, target, check_cancel, strict_tree=strict_tree)


def _build(full, target, check_cancel=lambda: None, *, strict_tree=False, publisher_root=None):
    full, target = Path(full).resolve(), Path(target).absolute()
    if full == target.resolve() or full in target.resolve().parents or target.resolve() in full.parents:
        raise ValueError('Full and Lite must be separate folders')
    manifest_path = full / 'bundle-manifest.json'
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes)
    info = json.loads((full / 'BUILD.json').read_text(encoding='utf-8'))
    if manifest.get('schema') != 1 or manifest.get('includes_models') is not True or not manifest.get('public_sanitized'):
        raise ValueError('Full must be a sanitized public release with a full manifest')
    if info.get('edition') != 'full' or not info.get('source_commit'):
        raise ValueError('Full BUILD.json lacks release identity')
    records = manifest['files']
    from .release_directories import allowed_directories
    directories = manifest.get('directories', [])
    if not isinstance(directories, list) or any(
            not isinstance(name, str) or name not in allowed_directories() for name in directories) or len(set(directories)) != len(directories):
        raise ValueError('Invalid release directory list')
    paths = {}
    forbidden = tuple(p.casefold().rstrip('/') for p in PRIVATE_DISTRIBUTION) + ('runtime/events',)
    for row in records:
        name = row['path']
        p = PurePosixPath(name)
        if (not name or p.is_absolute() or PureWindowsPath(name).drive or '\\' in name
                or any(part in ('', '.', '..') for part in name.split('/'))
                or not re.fullmatch(r'[0-9a-f]{64}', row['sha256'])
                or type(row['bytes']) is not int or row['bytes'] < 0):
            raise ValueError('Invalid manifest entry: ' + name)
        key = name.casefold()
        if key in paths or private_release_path(name) or any(key == x or key.startswith(x + '/') for x in forbidden):
            raise ValueError('Duplicate or private manifest entry: ' + name)
        paths[key] = row
    registry_name = 'integrations/release/model-allowlist.json'
    registry_row = paths[registry_name]
    registry_path = checked_path(full, registry_name)
    if registry_path.stat().st_size != registry_row['bytes'] or digest(registry_path) != registry_row['sha256']:
        raise ValueError('Model registry does not match Full manifest')
    registry = json.loads(registry_path.read_text(encoding='utf-8'))['files']
    from .patch_installer import SMALL_MODELS
    registry_by_path = {item['path']: item for item in registry}
    if len(registry_by_path) != len(registry):
        raise ValueError('Duplicate model registry entry')
    for name, item in registry_by_path.items():
        row = paths.get(name.casefold())
        if not row or row['path'] != name or row['bytes'] != item['bytes'] or row['sha256'] != item['sha256']:
            raise ValueError('Model registry differs from Full manifest: ' + name)
    from .preview_decoder import PREVIEW_ASSET, check_release
    check_release(full, {row['path']: row for row in records})
    for name, sha in SMALL_MODELS.items():
        if name == PREVIEW_ASSET:
            continue  # check_release applies the appropriate rules for pre-preview Full.
        row = paths.get(name.casefold())
        if not row or row['path'] != name or row['sha256'] != sha:
            raise ValueError('Support model differs from Full manifest: ' + name)
    for name, (size, sha) in LITE_BUNDLED_MODELS.items():
        item = registry_by_path.get(name)
        if not item or item.get('bytes') != size or item.get('sha256') != sha:
            raise ValueError('Lite model dependency differs from public model registry: ' + name)
    excluded = {name: item for name, item in registry_by_path.items() if name not in SMALL_MODELS and name not in LITE_BUNDLED_MODELS}
    kept = [row for row in records if row['path'] not in excluded]
    if target.exists() and not (target / 'bundle-manifest.json').is_file():
        raise ValueError('Existing Lite has no manifest; preserve it and choose a different target')
    target.parent.mkdir(parents=True, exist_ok=True)
    stage = target.parent / ('.lite-stage-' + uuid.uuid4().hex)
    stage.mkdir()
    backup = None
    previous_inventory = None
    try:
        for name in directories:
            if not checked_path(full, name).is_dir():
                raise ValueError('Release directory missing from Full: ' + name)
            (stage / name).mkdir(parents=True, exist_ok=True)
        for parent in sorted({str(PurePosixPath(row['path']).parent) for row in kept}):
            stage.joinpath(*PurePosixPath(parent).parts).mkdir(parents=True, exist_ok=True)
        def copy(row):
            check_cancel()
            src = checked_path(full, row['path'])
            dst = stage.joinpath(*PurePosixPath(row['path']).parts)
            before = src.stat()
            if before.st_size != row['bytes']:
                raise ValueError('Full file size differs from manifest: ' + row['path'])
            shutil.copy2(src, dst)
            after = src.stat()
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns) or digest(dst) != row['sha256']:
                raise ValueError('Full file changed or does not match manifest: ' + row['path'])
        with ThreadPoolExecutor(max_workers=16) as pool:
            for _ in pool.map(copy, kept):
                pass
        if manifest_path.read_bytes() != manifest_bytes:
            raise ValueError('Full manifest changed during build')
        lite_manifest = dict(manifest, includes_models=False, includes_rife=True, files=kept)
        atomic_json(stage / 'bundle-manifest.json', lite_manifest)
        report = dict(info, edition='lite', includes_models=False, includes_rife=True,
                      files_verified=len(kept), files_in_manifest=len(kept),
                      bytes=sum(row['bytes'] for row in kept), mode='from-full',
                      sha256='all distributed files verified against Full manifest',
                      excluded_models=sorted(excluded))
        atomic_json(stage / 'BUILD.json', report)
        if strict_tree:
            from .verify_lite_release import verify
            verify(full, stage, hash_lite=False)
        check_cancel()
        if target.exists():
            if publisher_root is not None:
                try:
                    previous_inventory = _inventory(target)
                    receipt = checked_path(publisher_root, 'runtime/build-backups/lite-current.json')
                    try:
                        known = json.loads(receipt.read_text(encoding='utf-8')).get('inventory')
                    except (OSError, ValueError, TypeError, AttributeError):
                        known = None
                    if previous_inventory != known:
                        previous_inventory = _inventory(target, verify_hashes=True)
                except (OSError, ValueError, KeyError, TypeError, AttributeError):
                    previous_inventory = None
                backup = checked_path(publisher_root, 'runtime/build-backups/lite/' + uuid.uuid4().hex)
                backup.parent.mkdir(parents=True, exist_ok=True)
            else:
                backup = target.parent / ('.lite-backup-' + uuid.uuid4().hex)
            _rename_with_retry(target, backup)
        try:
            _rename_with_retry(stage, target)
        except BaseException:
            if backup is not None:
                _rename_with_retry(backup, target)
            raise
        if publisher_root is not None and strict_tree:
            try:
                receipt = checked_path(publisher_root, 'runtime/build-backups/lite-current.json')
                atomic_json(receipt, {'schema': 1, 'inventory': _inventory(target)})
                if backup is not None and previous_inventory is not None:
                    marker = checked_path(publisher_root, 'runtime/build-backups/lite/' + backup.name + '.json')
                    atomic_json(marker, {'schema': 1, 'inventory': previous_inventory})
                    warnings = _prune_verified_backups(publisher_root, backup)
                    if warnings:
                        report['retention_warning'] = '; '.join(warnings)
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                report['retention_warning'] = str(exc)
        report.update(path=str(target), previous_lite=str(backup) if backup else None)
        return report
    finally:
        if stage.exists():
            shutil.rmtree(stage)
