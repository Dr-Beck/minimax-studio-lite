"""Resume verified files, including legacy contiguous and 64 MiB downloads."""
import hashlib
import json
import os
from pathlib import Path
import stat
import urllib.request

from .download_ranges import Transfer, TIMEOUT
from .storage import StudioError


def receipt_for(target):
    return Path(str(target) + '.studio-download.parts.json')


def read_receipt(target, size, sha):
    path = receipt_for(target)
    if not path.exists():
        return None
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
        block = value['chunk_size']
        if (value['size'] != size or value['sha256'] != sha or type(block) is not int
                or not 128 * 1024 <= block <= 64 * 1024**2 or block & (block - 1)):
            raise ValueError()
        count = (size + block - 1) // block
        done = set(value['done'])
        if not isinstance(value['done'], list) or any(type(i) is not int or not 0 <= i < count for i in done):
            raise ValueError()
        value['done'] = sorted(done)
        for key, n in value.get('partial', {}).items():
            i = int(key)
            if (str(i) != key or i in done or not 0 <= i < count or type(n) is not int
                    or not 0 < n < min(block, size - i * block)):
                raise ValueError()
        return value
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise StudioError('Повреждена запись продолжения скачивания: ' + path.name)


def spans(receipt):
    block = receipt['chunk_size']
    for i in receipt['done']:
        yield i * block, min(block, receipt['size'] - i * block)
    for key, n in receipt.get('partial', {}).items():
        yield int(key) * block, n


def save_receipt(target, value):
    path = receipt_for(target)
    temporary = Path(str(path) + '.tmp')
    with temporary.open('w', encoding='utf-8') as stream:
        json.dump(value, stream)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)


def _regular(path):
    try:
        st = path.lstat()
    except FileNotFoundError:
        return
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or getattr(st, 'st_file_attributes', 0) & 0x400:
        raise StudioError('Небезопасный временный файл: ' + path.name)


def space_needed(target, size, legacy=False):
    # A resumable file can already occupy the full allocation even with holes.
    paths = [Path(str(target) + '.studio-download.part')]
    if legacy:
        paths.append(Path(str(target) + '.part'))
    for path in paths:
        if path.is_file() and path.stat().st_size <= size:
            return size - path.stat().st_size
    return size


def verified(url, target, size, sha, cancel, progress, client, *, workers=16, status=None,
             cache=None, retries=None):
    target = Path(target)
    if target.exists():
        raise StudioError('Файл уже существует. Он не будет заменён: ' + target.name)
    target.parent.mkdir(parents=True, exist_ok=True)
    cache = Path(cache or target)
    part = Path(str(cache) + '.studio-download.part')
    record = receipt_for(cache)
    for path in (part, record, Path(str(record) + '.tmp')):
        _regular(path)
    job = Transfer(size, cancel, progress, workers=workers, status=status)
    receipt = read_receipt(cache, size, sha)
    retained = part.stat().st_size if part.exists() else 0
    if retained > size:
        raise StudioError('Частичный файл больше ожидаемого размера.')
    saved = spans(receipt) if receipt and retained == size else ([] if receipt else [(0, retained)])
    for pos, n in saved:
        while n:
            i, offset = divmod(pos, job.block)
            if offset:
                raise StudioError('Несовместимый размер частей скачивания.')
            take = min(n, job.block)
            job.have[i] = take
            pos += take
            n -= take
    with part.open('r+b' if part.exists() else 'x+b') as out:
        previous = None

        def checkpoint():
            nonlocal previous
            if previous == job.have:
                return
            out.flush()
            os.fsync(out.fileno())
            save_receipt(cache, dict(size=size, sha256=sha, chunk_size=job.block,
                         done=[i for i, n in enumerate(job.have) if n == job.lengths[i]],
                         partial={str(i): n for i, n in enumerate(job.have) if 0 < n < job.lengths[i]}))
            previous = job.have.copy()

        def write(pos, data):
            out.seek(pos)
            out.write(data)

        def open_range(headers):
            return client.open(urllib.request.Request(url, headers=headers), timeout=TIMEOUT)

        # Persist the map before preallocation so a crash cannot turn holes into a prefix.
        checkpoint()
        out.truncate(size)
        job.run(open_range, write, checkpoint=checkpoint, allow_full=True, retries=retries)
        out.seek(0)
        digest = hashlib.sha256()
        for data in iter(lambda: out.read(8 * 1024**2), b''):
            if cancel.is_set():
                raise StudioError('Проверка остановлена. Скачанные части сохранены.')
            digest.update(data)
        if digest.hexdigest() != sha:
            job.have[:] = [0] * len(job.have)
            checkpoint()
            raise StudioError('SHA256 не совпал. Повторите скачивание для получения файла заново.')
    if cancel.is_set():
        raise StudioError('Скачивание остановлено.')
    if os.name == 'nt':
        part.rename(target)
    else:
        os.link(part, target)
        part.unlink()
    record.unlink()

