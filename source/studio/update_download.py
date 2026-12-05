"""Download a signed public release into an isolated update staging folder."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import urllib.request
import uuid
from urllib.parse import urlsplit
import zipfile

from . import update_trust

_HOSTS = {'github.com', 'release-assets.githubusercontent.com', 'objects.githubusercontent.com'}


class _ReleaseRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parts = urlsplit(newurl)
        if parts.scheme != 'https' or parts.hostname not in _HOSTS or parts.username or parts.password:
            raise ValueError('Недоверенный адрес перенаправления обновления.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _client():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _ReleaseRedirect())


def _request(url):
    return urllib.request.Request(url, headers={'User-Agent':'MiniMax-Studio-Updater', 'Accept-Encoding':'identity'})


def check(current_version, edition, *, opener=None, timeout=20):
    if not update_trust.PINNED_KEYS:
        raise ValueError('Не настроен доверенный ключ издателя обновлений.')
    client = opener or _client()
    with client.open(_request(update_trust.LATEST_URL), timeout=timeout) as response:
        raw = response.read(1024 * 1024 + 1)
    payload = update_trust.validate(raw, current_version=current_version, edition=edition)
    if update_trust._version(payload['version']) <= update_trust._version(current_version):
        return None, raw
    return payload, raw


def download(payload, root, *, cancelled=lambda:False, progress=lambda done,total:None, opener=None):
    """The caller must supply metadata returned by update_trust.validate."""
    archive = payload['archive']
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    stem = payload['version'] + '-' + archive['sha256']
    if not re.fullmatch(r'[0-9]+\.[0-9]+-[0-9a-f]{64}', stem):
        raise ValueError('Некорректная версия загружаемого обновления.')
    target, temporary = root/(stem+'.zip'), root/(stem+'.part-'+uuid.uuid4().hex)
    def verified(path):
        if not path.is_file() or path.stat().st_size != archive['bytes']: return False
        digest = hashlib.sha256()
        with path.open('rb') as stream:
            for block in iter(lambda:stream.read(1024*1024),b''):
                if cancelled(): raise InterruptedError('Скачивание обновления отменено.')
                digest.update(block)
        return digest.hexdigest() == archive['sha256']
    if verified(target):
        return target
    # A bad staged archive is not used or overwritten. A unique version/hash
    # path prevents unrelated updates from being touched.
    if target.exists():
        target.rename(target.with_name(target.name+'.invalid-'+uuid.uuid4().hex))
    client = opener or _client()
    digest, done = hashlib.sha256(), 0
    try:
        with client.open(_request(archive['url']), timeout=60) as response, temporary.open('wb') as stream:
            while True:
                if cancelled(): raise InterruptedError('Скачивание обновления отменено.')
                chunk = response.read(1024*1024)
                if not chunk: break
                done += len(chunk)
                if done > archive['bytes']: raise ValueError('Размер обновления превышает подписанный.')
                stream.write(chunk); digest.update(chunk); progress(done, archive['bytes'])
            stream.flush(); os.fsync(stream.fileno())
        if done != archive['bytes'] or digest.hexdigest() != archive['sha256']:
            raise ValueError('Размер или SHA-256 обновления не совпадает с подписью.')
        # A concurrent probe may have completed the same signed archive first.
        if target.exists():
            if not verified(target): raise ValueError('Конкурирующий архив обновления повреждён.')
            temporary.unlink(missing_ok=True)
        else:
            try: temporary.rename(target)
            except FileExistsError:
                if not verified(target): raise
                temporary.unlink(missing_ok=True)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return target


def extract(archive, target):
    """Extract only after signature and whole-ZIP verification; never execute ZIP code."""
    target = Path(target).resolve()
    if target.exists(): raise ValueError('Папка подготовки обновления уже существует.')
    with zipfile.ZipFile(archive) as source:
        entries = source.infolist()
        if not entries or len(entries) > 200000: raise ValueError('Некорректный архив обновления.')
        roots, names, total = set(), set(), 0
        for item in entries:
            name = item.filename
            path = PurePosixPath(name)
            if ('\\' in name or ':' in name or path.is_absolute() or PureWindowsPath(name).drive
                    or any(p in ('', '.', '..') for p in name.rstrip('/').split('/'))
                    or (item.external_attr >> 16) & 0o170000 == 0o120000):
                raise ValueError('Недопустимый путь в архиве обновления.')
            folded = name.rstrip('/').casefold()
            if folded in names: raise ValueError('Повторяющийся путь в архиве обновления.')
            names.add(folded); roots.add(path.parts[0]); total += item.file_size
            if total > 20*1024**3: raise ValueError('Распакованный архив обновления слишком велик.')
        if len(roots) != 1 or len([e for e in entries if e.filename == next(iter(roots))+'/patch.json']) != 1:
            raise ValueError('Не найден единый накопительный патч.')
        target.mkdir(parents=True)
        for item in entries:
            dest = target.joinpath(*PurePosixPath(item.filename).parts)
            if item.is_dir(): dest.mkdir(parents=True, exist_ok=True); continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            with source.open(item) as src, dest.open('xb') as dst:
                while block := src.read(1024*1024): dst.write(block)
    return target / next(iter(roots))
