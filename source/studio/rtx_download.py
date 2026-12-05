"""Download the original RTX Video runtime from the publisher's release."""
import hashlib
import os
from pathlib import Path
import shutil
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

URL = 'https://github.com/Merserk/dlss5-visual-enhancer/releases/download/v7.0/DLSS.5.Visual.Enhancer.v7.0.zip'
SIZE = 543166673
ESTIMATE = 18000000
ZIP_SHA256 = '995a3c8ec73cac1dce8b329279b2ec66f4b9f52048b7d119dcb46c6b7e0914cb'
FILES = {
    'rtx-video-worker.exe': (353280, '751b6f0bde9899597cdd710321b3da0c152c5f313baaac6e5c5dc1130f6349dc'),
    'nvngx_vsr.dll': (19140144, 'c3d88eea5ff7a548edefa66414cf6e77464d0947277c904f324dd23abf58a1ed'),
    'nvngx_truehdr.dll': (3955752, '9a80575f247190c05fe80eac0c4baa1d0d4d932348f26808310b5ec4bf9eeb4b'),
}
PREFIX = 'bin/runtime/rtx_video/'
_ALLOWED_HOSTS = {'github.com', 'release-assets.githubusercontent.com', 'objects.githubusercontent.com', 'github-releases.githubusercontent.com'}
_CHUNK = 1024 * 256
_MAX_RANGE_BYTES = 100 * 1024 * 1024


class Cancelled(RuntimeError):
    pass


class RangeUnavailable(RuntimeError):
    pass


def _check(cancel):
    if cancel.is_set():
        raise Cancelled('Загрузка отменена')


def _safe_url(url):
    p = urllib.parse.urlsplit(url)
    if p.scheme != 'https' or p.hostname not in _ALLOWED_HOSTS or p.username or p.password or p.port not in (None, 443):
        raise ValueError('Недопустимый адрес загрузки')


class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _safe_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(headers):
    _safe_url(URL)
    opener = urllib.request.build_opener(_Redirect())
    response = opener.open(urllib.request.Request(URL, headers=headers), timeout=30)
    try:
        _safe_url(response.geturl())
    except Exception:
        response.close()
        raise
    return response


def _is_link(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    # Windows junctions and other reparse points may not report as symlinks.
    return path.is_symlink() or bool(getattr(info, 'st_file_attributes', 0) & 0x400)


def _dir(root, create=False):
    current = Path(root)
    # Reject links in every existing component, including the supplied root.
    for component in [current, *current.parents]:
        if _is_link(component):
            raise ValueError('Путь установки содержит ссылку')
    for part in ('runtime', 'bin', 'rtx-video'):
        current = current / part
        if _is_link(current):
            raise ValueError('Путь установки содержит ссылку')
        if create:
            current.mkdir(exist_ok=True)
    return current


def _valid(path, name):
    try:
        if _is_link(path) or not path.is_file() or path.stat().st_size != FILES[name][0]:
            return False
        h = hashlib.sha256()
        with path.open('rb') as f:
            for block in iter(lambda: f.read(_CHUNK), b''):
                h.update(block)
        return h.hexdigest() == FILES[name][1]
    except OSError:
        return False


def missing(root):
    directory = _dir(root)
    return [name for name in FILES if not _valid(directory / name, name)]


class _RangeReader:
    def __init__(self, cancel, progress):
        self.pos = 0
        self.downloaded = 0
        self.cache_start = 0
        self.cache = b''
        self.cancel = cancel
        self.progress = progress

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        pos = offset if whence == 0 else self.pos + offset if whence == 1 else SIZE + offset
        if pos < 0 or pos > SIZE:
            raise ValueError('Недопустимая позиция архива')
        self.pos = pos
        return pos

    def read(self, size=-1):
        _check(self.cancel)
        size = SIZE - self.pos if size < 0 else min(size, SIZE - self.pos)
        if not size:
            return b''
        offset = self.pos - self.cache_start
        if offset >= 0 and offset + size <= len(self.cache):
            self.pos += size
            return self.cache[offset:offset + size]
        if size > _MAX_RANGE_BYTES or self.downloaded + size > _MAX_RANGE_BYTES:
            raise ValueError('Превышен лимит частичной загрузки')
        start, end = self.pos, self.pos + size - 1
        for attempt in range(3):
            try:
                with _open({'Range': f'bytes={start}-{end}', 'Accept-Encoding': 'identity'}) as response:
                    if response.status == 200:
                        raise RangeUnavailable('Сервер не поддерживает Range')
                    if response.status != 206 or response.headers.get('Content-Range') != f'bytes {start}-{end}/{SIZE}':
                        raise ValueError('Неверный ответ Range')
                    chunks, left = [], size
                    while left:
                        _check(self.cancel)
                        block = response.read(min(left, _CHUNK))
                        if not block:
                            raise OSError('Неполный ответ Range')
                        chunks.append(block)
                        left -= len(block)
                        self.downloaded += len(block)
                        self.progress(self.downloaded, ESTIMATE, 'Загрузка RTX Video')
                    if response.read(1):
                        raise ValueError('Слишком длинный ответ Range')
                    self.pos += size
                    return b''.join(chunks)
            except (OSError, urllib.error.URLError):
                if attempt == 2:
                    raise
                _check(self.cancel)
                time.sleep(0.2 * (attempt + 1))
        raise AssertionError('unreachable')


def _full_download(path, cancel, progress):
    for attempt in range(3):
        try:
            h, done = hashlib.sha256(), 0
            with _open({'Accept-Encoding': 'identity'}) as response, path.open('wb') as out:
                if response.status != 200 or response.headers.get('Content-Length') != str(SIZE):
                    raise ValueError('Неверный размер архива')
                while done < SIZE:
                    _check(cancel)
                    block = response.read(min(_CHUNK, SIZE - done))
                    if not block:
                        raise OSError('Неполный архив')
                    out.write(block)
                    h.update(block)
                    done += len(block)
                    progress(done, SIZE, 'Загрузка полного архива RTX Video')
                if response.read(1) or h.hexdigest() != ZIP_SHA256:
                    raise ValueError('Архив не прошёл проверку целостности')
            return
        except (OSError, urllib.error.URLError):
            if attempt == 2:
                raise
            _check(cancel)
            time.sleep(0.2 * (attempt + 1))


def _extract(source, staging, cancel):
    with zipfile.ZipFile(source) as archive:
        entries = archive.infolist()
        # In v7 the three payloads are adjacent. Fetch their compressed span
        # once instead of opening a GitHub connection for every ZipExtFile read.
        if isinstance(source, _RangeReader):
            selected = [e.header_offset for e in entries if e.filename in {PREFIX + n for n in FILES}]
            if len(selected) == len(FILES):
                start = min(selected)
                end = min([e.header_offset for e in entries if e.header_offset > max(selected)] + [archive.start_dir])
                if 0 < end - start <= 24 * 1024**2:
                    source.seek(start)
                    source.cache_start = start
                    source.cache = source.read(end - start)
        for name, (size, digest) in FILES.items():
            _check(cancel)
            matching = [e for e in entries if e.filename == PREFIX + name]
            if len(matching) != 1:
                raise ValueError('Файл отсутствует или повторяется в архиве: ' + name)
            info = matching[0]
            if info.is_dir() or info.file_size != size or info.compress_size > _MAX_RANGE_BYTES or info.flag_bits & 1:
                raise ValueError('Неверные параметры файла: ' + name)
            h, count = hashlib.sha256(), 0
            with archive.open(info) as inp, (staging / name).open('wb') as out:
                while True:
                    _check(cancel)
                    block = inp.read(_CHUNK)
                    if not block:
                        break
                    count += len(block)
                    if count > size:
                        raise ValueError('Файл больше ожидаемого')
                    out.write(block)
                    h.update(block)
            if count != size or h.hexdigest() != digest:
                raise ValueError('Файл не прошёл проверку: ' + name)


def install(root, cancel, progress):
    _check(cancel)
    if not missing(root):
        progress(1, 1, 'RTX Video уже установлен')
        return
    directory = _dir(root, create=True)
    # Stage and back up on the same filesystem; no archive paths are extracted directly.
    with tempfile.TemporaryDirectory(prefix='.rtx-setup-', dir=directory) as tmp:
        staging = Path(tmp)
        try:
            _extract(_RangeReader(cancel, progress), staging, cancel)
        except RangeUnavailable:
            archive_path = staging / 'publisher.zip'
            _full_download(archive_path, cancel, progress)
            _extract(archive_path, staging, cancel)
        _check(cancel)
        _dir(root)
        for name in FILES:
            target = directory / name
            if _is_link(target) or (target.exists() and not target.is_file()):
                raise ValueError('Недопустимый путь файла: ' + name)
        backups, installed = {}, []
        try:
            for name in sorted(FILES, key=lambda n: n.endswith('.exe')):
                _check(cancel)
                target = directory / name
                if target.exists():
                    backup = staging / (name + '.backup')
                    shutil.copy2(target, backup)
                    backups[name] = backup
                os.replace(staging / name, target)
                installed.append(name)
        except BaseException:
            for name in reversed(installed):
                target = directory / name
                if name in backups:
                    os.replace(backups[name], target)
                else:
                    target.unlink(missing_ok=True)
            raise
        progress(1, 1, 'RTX Video установлен')
