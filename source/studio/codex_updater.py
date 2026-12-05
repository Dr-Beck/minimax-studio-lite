"""Background, private Codex CLI updates from the official npm registry."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tarfile
import tempfile
import threading
import time
import urllib.parse
import urllib.request

REGISTRY = 'registry.npmjs.org'
VERSION = re.compile(r'\d+\.\d+\.\d+\Z')
TTL = 6 * 60 * 60
RETRY = 15 * 60
MAX_ARCHIVE = 1024 * 1024 * 1024
MAX_BINARY = 1024 * 1024 * 1024
_lock = threading.Lock()
_states = {}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError('Registry redirect rejected')


def _open(url):
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme != 'https' or parsed.hostname != REGISTRY or parsed.port not in (None, 443)
            or parsed.username or parsed.password or parsed.fragment):
        raise ValueError('Untrusted registry URL')
    return urllib.request.build_opener(_NoRedirect()).open(
        urllib.request.Request(url, headers={'Accept': 'application/json', 'User-Agent': 'MiniMax-Studio-Codex-Updater'}), timeout=30)


def _metadata(url):
    with _open(url) as response:
        data = response.read(2 * 1024 * 1024 + 1)
    if len(data) > 2 * 1024 * 1024:
        raise ValueError('Oversized registry metadata')
    return json.loads(data)


def _version(value):
    if not isinstance(value, str) or not VERSION.fullmatch(value):
        raise ValueError('Invalid stable version')
    return tuple(map(int, value.split('.')))


def _directory(root):
    return Path(root) / 'runtime' / 'codex-updates'


def _cleanup_staging(base):
    # Only folders with our marker and known files; never traverse links or
    # remove unknown content, even within an otherwise recognisable folder.
    for folder in base.glob('download-*'):
        try:
            if (folder.is_symlink() or getattr(folder, 'is_junction', lambda: False)()
                    or not folder.is_dir()):
                continue
            files = list(folder.iterdir())
            if any(p.name not in {'owner.json', 'package.tgz', 'codex.exe'} or p.is_symlink()
                   or getattr(p, 'is_junction', lambda: False)() or not p.is_file() for p in files):
                continue
            owner = json.loads((folder / 'owner.json').read_text(encoding='utf-8'))
            if owner != {'kind': 'minimax-codex-update', 'folder': folder.name}:
                continue
            for file in files:
                file.unlink()
            folder.rmdir()
        except (OSError, ValueError, TypeError):
            continue


def ready_binary(root):
    """Return only the last completely published private executable."""
    try:
        base = _directory(root)
        record = json.loads((base / 'current.json').read_text(encoding='utf-8'))
        _version(record['version'])
        binary = base / record['version'] / 'codex.exe'
        if binary.is_file() and binary.stat().st_size == record['size'] and record['size'] > 2:
            return binary
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        pass
    return None


def _installed_version(root):
    # This is only called on the update worker, never on the UI thread.
    from .codex_bridge import codex_version, desktop_codex
    binary = Path(root) / 'runtime' / 'codex' / 'codex.exe'
    with tempfile.TemporaryDirectory(prefix='version-', dir=_directory(root)) as home:
        env = _version_env(home)
        versions = [codex_version(binary, env)]
        desktop = desktop_codex()
        if desktop:
            versions.append(codex_version(desktop, env))
        private = ready_binary(root)
        if private:
            versions.append(codex_version(private, env))
    return max((v for v in versions if v), default=(0, 0, 0))


def _version_env(home):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('CODEX_', 'OPENAI_', 'CHATGPT_'))}
    env.update(CODEX_HOME=str(home), TEMP=str(home), TMP=str(home))
    return env


def _download(url, target, expected):
    digest = hashlib.sha512()
    count = 0
    with _open(url) as response, target.open('wb') as out:
        while chunk := response.read(1024 * 1024):
            count += len(chunk)
            if count > MAX_ARCHIVE:
                raise ValueError('Oversized registry archive')
            digest.update(chunk)
            out.write(chunk)
    if digest.digest() != expected:
        raise ValueError('Registry archive integrity mismatch')


def _extract(archive, destination):
    # Never call extract/extractall: inspect a single known file and stream bytes.
    names = {'package/vendor/x86_64-pc-windows-msvc/bin/codex.exe',
             'package/vendor/x86_64-pc-windows-msvc/codex/codex.exe'}
    with tarfile.open(archive, 'r:gz') as tar:
        entries = [m for m in tar if m.name in names]
        if len(entries) != 1 or not entries[0].isfile() or not 2 < entries[0].size <= MAX_BINARY:
            raise ValueError('Codex executable missing or invalid in archive')
        with tar.extractfile(entries[0]) as source, destination.open('wb') as output:
            shutil.copyfileobj(source, output, 1024 * 1024)
    with destination.open('rb') as binary:
        if binary.read(2) != b'MZ':
            raise ValueError('Codex executable is not a Windows PE')


def _publish(base, version, binary):
    target = base / version
    target.mkdir(exist_ok=True)
    final = target / 'codex.exe'
    # Windows refuses replacement of an executable currently in use. The old
    # pointer remains intact on any failure; a later check retries safely.
    os.replace(binary, final)
    record = {'version': version, 'size': final.stat().st_size}
    fd, name = tempfile.mkstemp(prefix='current-', suffix='.tmp', dir=base)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(record, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, base / 'current.json')
    finally:
        if os.path.exists(name):
            os.unlink(name)


def update_once(root):
    """Synchronous worker; the caller schedules it off the UI thread."""
    base = _directory(root)
    base.mkdir(parents=True, exist_ok=True)
    # A nonblocking OS lock also coordinates independent Studio processes.
    with (base / 'update.lock').open('a+b') as lockfile:
        if os.name == 'nt':
            import msvcrt
            try:
                lockfile.seek(0); msvcrt.locking(lockfile.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                return ready_binary(root)
        else:
            import fcntl
            try:
                fcntl.flock(lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return ready_binary(root)
        _cleanup_staging(base)
        latest = _metadata('https://registry.npmjs.org/@openai%2fcodex/latest')
        version = latest.get('version')
        parsed = _version(version)
        if latest.get('name') != '@openai/codex':
            raise ValueError('Unexpected package identity')
        if parsed <= _installed_version(root):
            return ready_binary(root)
        alias = latest.get('optionalDependencies', {}).get('@openai/codex-win32-x64')
        if alias != 'npm:@openai/codex@' + version + '-win32-x64':
            raise ValueError('Unexpected Windows package alias')
        package = _metadata('https://registry.npmjs.org/@openai%2fcodex/' + version + '-win32-x64')
        if (package.get('name') != '@openai/codex' or package.get('version') != version + '-win32-x64'
                or package.get('os') != ['win32'] or package.get('cpu') != ['x64']):
            raise ValueError('Unexpected Windows package metadata')
        dist = package['dist']
        expected_url = 'https://registry.npmjs.org/@openai/codex/-/codex-' + version + '-win32-x64.tgz'
        if dist.get('tarball') != expected_url:
            raise ValueError('Unexpected package archive URL')
        integrity = dist.get('integrity', '')
        if not integrity.startswith('sha512-'):
            raise ValueError('Missing SHA-512 package integrity')
        expected = base64.b64decode(integrity[7:], validate=True)
        if len(expected) != 64:
            raise ValueError('Invalid package integrity')
        previous = ready_binary(root)
        with tempfile.TemporaryDirectory(prefix='download-', dir=base) as temp:
            temp = Path(temp)
            (temp / 'owner.json').write_text(json.dumps({'kind': 'minimax-codex-update', 'folder': temp.name}), encoding='utf-8')
            _download(expected_url, temp / 'package.tgz', expected)
            _extract(temp / 'package.tgz', temp / 'codex.exe')
            from .codex_bridge import codex_version
            if codex_version(temp / 'codex.exe', _version_env(temp)) != parsed:
                raise ValueError('Downloaded Codex version does not match registry')
            _publish(base, version, temp / 'codex.exe')
        # Keep the current and prior published versions. Windows will refuse to
        # delete a still-running executable, which can be retried next time.
        keep = {version, previous.parent.name if previous else version}
        for child in base.iterdir():
            if child.is_dir() and VERSION.fullmatch(child.name) and child.name not in keep:
                shutil.rmtree(child, ignore_errors=True)
        return ready_binary(root)


def start_update(root):
    """Schedule at most one updater per root; failures retry later."""
    root = str(Path(root).resolve())
    with _lock:
        state = _states.setdefault(root, {'running': False, 'next': 0})
        if state['running'] or time.monotonic() < state['next']:
            return
        state['running'] = True
    def run():
        delay = TTL
        try:
            update_once(root)
        except Exception:
            delay = RETRY
        finally:
            with _lock:
                state['running'] = False
                state['next'] = time.monotonic() + delay
    threading.Thread(target=run, daemon=True, name='codex-update').start()
