"""Offline TAEH3 asset for the legacy Studio updater and both release kits.

One stored ZIP member, no extraction or network access in the renderer.
The installed updater in 1.188 supports application assets under studio/
but correctly rejects new arbitrary files under engine/models/.
"""
import hashlib
import os
from pathlib import Path
import tempfile
import zipfile

from .patch_installer import PREVIEW_ASSET, PREVIEW_LICENSE, SMALL_MODELS, digest, safe

MEMBER = 'taeh3.safetensors'
RAW_PATH = 'engine/models/vae_approx/' + MEMBER
RAW_SIZE = 22709752
RAW_SHA256 = '4fd022bfcab08772fe0536b17ea1a3bbb5625be11e397868d1c5d891863d4c13'
PACKAGE_SIZE = 22709884
NODE = 'engine/custom_nodes/studio_bridge/preview_node.py'


def verify_package(path):
    if (not path.is_file() or path.stat().st_size != PACKAGE_SIZE
            or digest(path) != SMALL_MODELS[PREVIEW_ASSET]):
        raise ValueError('TAEH3 package missing or differs from the approved release: ' + str(path))
    return path


def pack(raw_path, destination_zip):
    """Build the same archive on Windows and POSIX, regardless of source mtime."""
    raw_path, target = Path(raw_path), Path(destination_zip)
    if raw_path.stat().st_size != RAW_SIZE:
        raise ValueError('Unexpected TAEH3 decoder size')
    data = raw_path.read_bytes()
    if hashlib.sha256(data).hexdigest() != RAW_SHA256:
        raise ValueError('TAEH3 decoder SHA-256 mismatch')
    target.parent.mkdir(parents=True, exist_ok=True)
    member = zipfile.ZipInfo(MEMBER)
    member.create_system = 0
    member.external_attr = 0x20
    with tempfile.NamedTemporaryFile(dir=target.parent, suffix='.tmp', delete=False) as out:
        temporary = Path(out.name)
    try:
        with zipfile.ZipFile(temporary, 'w') as archive:
            archive.writestr(member, data)
        verify_package(temporary)
        os.replace(temporary, target)
        return target
    finally:
        temporary.unlink(missing_ok=True)


def package(source_root, resource_root=None):
    """Prefer publisher source. Read the resource installation without modifying it."""
    source = Path(source_root).resolve()
    for root in dict.fromkeys((source, Path(resource_root or source).resolve())):
        bundled = safe(root, PREVIEW_ASSET)
        if bundled.is_file():
            return verify_package(bundled)
        raw = safe(root, RAW_PATH)
        if raw.is_file():
            return pack(raw, safe(source, 'runtime/preview-assets/taeh3.zip'))
    raise ValueError('Missing TAEH3. Supply ' + RAW_PATH + ' or ' + PREVIEW_ASSET + ' in the source or resource root.')


def check_release(root, rows):
    """Pre-preview releases have no decoder. New releases require both files."""
    if not any(name in rows for name in (NODE, PREVIEW_ASSET, PREVIEW_LICENSE, 'studio/preview_decoder.py')):
        return
    root = Path(root).resolve()
    notice = safe(root, PREVIEW_LICENSE)
    asset = rows.get(PREVIEW_ASSET, {})
    if (asset.get('bytes') != PACKAGE_SIZE or asset.get('sha256') != SMALL_MODELS[PREVIEW_ASSET]
            or PREVIEW_LICENSE not in rows or not rows[PREVIEW_LICENSE].get('bytes')
            or not notice.is_file() or notice.stat().st_size != rows[PREVIEW_LICENSE]['bytes']
            or digest(notice) != rows[PREVIEW_LICENSE].get('sha256')):
        raise ValueError('TAEH3 resource or license missing or invalid in release manifest')
    verify_package(safe(root, PREVIEW_ASSET))


def read_weights(path):
    """Read exactly one bounded member. The publisher and updater pin the ZIP."""
    if path.stat().st_size != PACKAGE_SIZE:
        raise ValueError('Invalid TAEH3 package size')
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        if (len(entries) != 1 or entries[0].filename != MEMBER or entries[0].file_size != RAW_SIZE
                or entries[0].compress_type != zipfile.ZIP_STORED or entries[0].compress_size != RAW_SIZE):
            raise ValueError('Invalid TAEH3 archive layout')
        return archive.read(entries[0])
