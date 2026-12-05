"""Bounded shared cache for byte-identical prepared video references.

Only encoded media is cached. No model, VAE object, tensor or user source is
retained. A busy or damaged cache is an optional miss, never a render barrier.
"""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import time
import uuid

from .storage import Store, contained, identifier, read_json
from .source_media import _prepare_source_uncached
from .media_inputs import check_media_cancel

LIMIT = 128 * 1024 * 1024
VERSION = 'prepared-media-24fps-h264-crf16-pcm-avsync-v2'
FILES = ('source.mp4', 'source.wav')


def _digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def _metadata_digest(meta):
    return hashlib.sha256(json.dumps(meta, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')).hexdigest()


def _sha256(value):
    return isinstance(value, str) and re.fullmatch(r'[0-9a-f]{64}', value) is not None


def _valid_metadata(meta):
    if (not isinstance(meta, dict) or set(meta) != {'frames', 'width', 'height', 'fps', 'duration',
            'source_asset_id', 'source_sha256', 'geometry', 'full_source_preserved'}):
        return False
    frames, duration = meta.get('frames'), meta.get('duration')
    if type(frames) is not int or frames < 5 or type(duration) not in (int, float):
        return False
    try:
        valid_duration = math.isfinite(duration) and math.isclose(duration, frames / 24, rel_tol=0, abs_tol=1e-9)
    except OverflowError:
        return False
    return (valid_duration
            and type(meta.get('width')) is int and meta['width'] > 0
            and type(meta.get('height')) is int and meta['height'] > 0
            and type(meta.get('fps')) is int and meta['fps'] == 24
            and isinstance(meta.get('source_asset_id'), str) and bool(meta['source_asset_id'])
            and _sha256(meta.get('source_sha256'))
            and meta.get('geometry') in ('contain', 'center-cover')
            and meta.get('full_source_preserved') is True)


def _key(root, source, asset, width, height, fit):
    source_hash = _digest(source)
    if source_hash != asset.get('sha256'):
        return None
    ffmpeg = Path(root)/'runtime/bin/ffmpeg.exe'
    ffprobe = Path(root)/'runtime/bin/ffprobe.exe'
    identity = [VERSION, source_hash, bool(asset.get('has_audio')), width, height, fit,
                _digest(ffmpeg), _digest(ffprobe)]
    return hashlib.sha256(json.dumps(identity, separators=(',', ':')).encode()).hexdigest()


def _entry(cache, key):
    path = cache/key
    if not _owned(path, key):
        return None
    try:
        entry_file = path/'entry.json'
        if entry_file.is_symlink() or entry_file.stat().st_size > 65536:
            return None
        meta = read_json(entry_file)
    except (OSError, ValueError, RecursionError):
        return None
    if (not isinstance(meta, dict) or meta.get('version') != VERSION
            or not _valid_metadata(meta.get('metadata'))
            or not isinstance(meta.get('hashes'), dict)
            or not all(_sha256(meta['hashes'].get(name)) for name in FILES)
            or not _sha256(meta.get('metadata_sha256'))
            or meta.get('metadata_sha256') != _metadata_digest(meta['metadata'])):
        return None
    for name in FILES:
        f = path/name
        if f.is_symlink() or not f.is_file() or _digest(f) != meta['hashes'][name]:
            return None
    return path, meta


def _owned(path, key):
    if (path.is_symlink() or getattr(path, 'is_junction', lambda: False)()
            or not path.is_dir()):
        return False
    try:
        if {p.name for p in path.iterdir()} - {*FILES, 'entry.json', 'owner.json'}:
            return False
        owner = path/'owner.json'
        if owner.is_symlink() or owner.stat().st_size > 65536:
            return False
        return read_json(owner) == {'version': VERSION, 'key': key}
    except (OSError, ValueError, TypeError, RecursionError):
        return False


def _size(path):
    return sum((path/name).stat().st_size for name in (*FILES, 'entry.json', 'owner.json'))


def _publish(cache, key, folder, meta):
    size = sum((folder/name).stat().st_size for name in FILES)
    if size > LIMIT - 4096:
        return
    if _entry(cache, key):
        return
    entries = []
    for item in cache.iterdir():
        if len(item.name) != 64 or not _owned(item, item.name):
            continue
        try:
            int(item.name, 16)
            info = _entry(cache, item.name)
            if info:
                entries.append((item.stat().st_mtime_ns, item, _size(item)))
            else:
                shutil.rmtree(item)
        except (ValueError, OSError):
            continue
    total = sum(row[2] for row in entries)
    for _, item, old_size in sorted(entries):
        if total + size + 4096 <= LIMIT:
            break
        shutil.rmtree(item)
        total -= old_size
    if total + size + 4096 > LIMIT:
        return
    target = cache/(key+'-'+uuid.uuid4().hex)
    target.mkdir()
    try:
        (target/'owner.json').write_text(json.dumps({'version': VERSION, 'key': key}), encoding='utf-8')
        for name in FILES:
            shutil.copyfile(folder/name, target/name)
        entry = {'version': VERSION, 'metadata': meta, 'metadata_sha256': _metadata_digest(meta),
                 'hashes': {name: _digest(target/name) for name in FILES}}
        (target/'entry.json').write_text(json.dumps(entry), encoding='utf-8')
        target.rename(cache/key)
    except BaseException:
        shutil.rmtree(target, ignore_errors=True)
        raise


def _restore(cache, key, destination, asset_id, source_hash, width, height, fit):
    entry = _entry(cache, key)
    if not entry or destination.exists():
        return None
    folder, data = entry
    meta = data['metadata']
    if (meta.get('source_sha256') != source_hash or meta.get('width') != width
            or meta.get('height') != height or meta.get('fps') != 24
            or meta.get('geometry') != ('contain' if fit == 'contain' else 'center-cover')):
        return None
    temporary = destination.parent/('.prepared-cache-'+uuid.uuid4().hex)
    temporary.mkdir()
    try:
        for name in FILES:
            shutil.copyfile(folder/name, temporary/name)
        meta = dict(meta, source_asset_id=asset_id)
        (temporary/'ready.json').write_text(json.dumps(meta), encoding='utf-8')
        os.rename(temporary, destination)
        os.utime(folder, None)
        return destination, meta
    finally:
        if temporary.exists():
            shutil.rmtree(temporary, ignore_errors=True)


def prepared_source_cached(root, project_id, asset_id, width, height, *, cancelled=None, fit='cover'):
    check_media_cancel(cancelled)
    root = Path(root)
    assets = Store(root).project_dir(project_id)/'assets'
    asset_id = identifier(asset_id)
    asset = read_json(assets/(asset_id+'.json'))
    if not asset or asset.get('kind') != 'video' or fit not in ('cover', 'contain'):
        return _prepare_source_uncached(root, project_id, asset_id, width, height, cancelled=cancelled, fit=fit)
    destination = assets/(f'{asset_id}-{width}x{height}-24-avsync2'+('-contain' if fit == 'contain' else ''))
    if destination.exists():
        return _prepare_source_uncached(root, project_id, asset_id, width, height, cancelled=cancelled, fit=fit)
    try:
        from .media_inputs import asset_path
        source = asset_path(Store(root), project_id, asset)
        key = _key(root, source, asset, width, height, fit)
        check_media_cancel(cancelled)
        if key:
            cache = root/'runtime/cache/studio-prepared-media-v1'
            for part in (root/'runtime', root/'runtime/cache', cache):
                if part.is_symlink() or getattr(part, 'is_junction', lambda: False)():
                    raise OSError('Prepared media cache cannot use links')
            cache.mkdir(parents=True, exist_ok=True)
            if not cache.resolve().is_relative_to(root.resolve()):
                raise OSError('Prepared media cache escapes Studio')
            hit = _restore(cache, key, destination, asset_id, asset['sha256'], width, height, fit)
            if hit:
                check_media_cancel(cancelled)
                print('STUDIO_PREPARED_MEDIA cache hit', flush=True)
                return hit
    except (OSError, ValueError, KeyError, TypeError):
        key = None
    folder, meta = _prepare_source_uncached(root, project_id, asset_id, width, height, cancelled=cancelled, fit=fit)
    check_media_cancel(cancelled)
    if key:
        try:
            _publish(cache, key, folder, meta)
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return folder, meta
