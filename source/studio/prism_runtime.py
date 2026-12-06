"""Install the pinned Prism llama.cpp runtime inside this Studio installation."""
import hashlib
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import shutil
import tempfile
import urllib.request
from urllib.parse import urlsplit
import zipfile

from .storage import StudioError, atomic_json, read_json, uid

RELEASE = 'prism-b12232-f702476'
BASE_URL = 'https://github.com/PrismML-Eng/llama.cpp/releases/download/' + RELEASE + '/'
CUDA_RUNTIME = ('cudart-llama-bin-win-cuda-12.4-x64.zip', 391443627,
                '8c79a9b226de4b3cacfd1f83d24f962d0773be79f1e7b75c6af4ded7e32ae1d6')
PACKAGES = {
    'cpu': [('llama-prism-b12232-f702476-bin-win-cpu-x64.zip', 21709114,
             '0d130c303efab5a3703695357ba92946024f97df91701616c56879fe7f50c022')],
    'cuda': [('llama-prism-b12232-f702476-bin-win-cuda-12.4-x64.zip', 345008231,
              'b8fc8ed66a77b946792c03d388df1f935acd292d59c8568468ea38d1f457b499'),
             CUDA_RUNTIME],
}

def source_for(name):
    if name not in {row[0] for package in PACKAGES.values() for row in package}:
        raise StudioError('Неизвестный архив движка Prism.')
    return BASE_URL + name


def validate_download(name, size, sha, url):
    if (name, size, sha) not in {row for package in PACKAGES.values() for row in package} or url != source_for(name):
        raise StudioError('Параметры загрузки движка Prism не совпадают с проверенным выпуском.')


class GitHubReleaseRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urlsplit(newurl)
        if (parsed.scheme != 'https' or parsed.hostname not in
                ('github.com', 'release-assets.githubusercontent.com', 'objects.githubusercontent.com')
                or parsed.username is not None or parsed.password is not None
                or parsed.port not in (None, 443)):
            raise StudioError('GitHub перенаправил загрузку движка на неизвестный сервер.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download_package(name, target, size, sha, cancelled, progress):
    from .model_downloads import download_parallel
    from .download_network import DownloadHTTPS
    url = source_for(name)
    validate_download(name, size, sha, url)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), GitHubReleaseRedirect, DownloadHTTPS())
    return download_parallel(('prism', name, size, sha), target, cancelled, progress,
                             threads=16, opener=opener, url=url)


def runtime_directory(root, kind):
    if kind not in PACKAGES:
        raise StudioError('Выберите процессор или CUDA для движка Prism.')
    return Path(root) / 'runtime/bin/local-writer' / RELEASE / kind


def installed(root, kind):
    target = runtime_directory(root, kind)
    metadata = read_json(target / 'BUILD.json', {})
    required = ['llama-server.exe', 'llama.dll', 'ggml.dll']
    if kind == 'cuda':
        required += ['ggml-cuda.dll', 'cudart64_12.dll', 'cublas64_12.dll', 'cublasLt64_12.dll']
    return all((target / name).is_file() for name in required) and metadata.get('release') == RELEASE and metadata.get('kind') == kind


def plan(root, kind):
    target = runtime_directory(root, kind)
    ready = installed(root, kind)
    cache = Path(root) / 'runtime/writer-downloads'
    files = []
    for name, size, _ in PACKAGES[kind]:
        path = cache / name
        # An existing archive is verified before use during installation.
        present = path.is_file() and path.stat().st_size == size
        files.append({'name': name, 'bytes': size, 'present': present})
    return {'release': RELEASE, 'kind': kind, 'installed': ready, 'path': str(target),
            'bytes': sum(row['bytes'] for row in files),
            'download_bytes': 0 if ready else sum(row['bytes'] for row in files if not row['present']),
            'files': files}


def _valid(path, size, digest, cancel):
    if not path.is_file() or path.stat().st_size != size:
        return False
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(8 * 1024**2), b''):
            if cancel.is_set():
                raise StudioError('Скачивание остановлено. Его можно продолжить.')
            h.update(chunk)
    return h.hexdigest() == digest


def _extract(archive, staging, cancel, seen):
    try:
        with zipfile.ZipFile(archive) as bundle:
            for item in bundle.infolist():
                if item.is_dir():
                    continue
                name = item.filename
                posix, windows = PurePosixPath(name), PureWindowsPath(name)
                if (posix.is_absolute() or windows.is_absolute() or windows.drive or '\\' in name or ':' in name
                        or '..' in posix.parts or item.external_attr >> 16 & 0o170000 == 0o120000):
                    raise StudioError('Небезопасный путь в архиве движка Prism.')
                leaf = posix.name
                if not (leaf.lower().endswith(('.exe', '.dll')) or 'license' in leaf.lower()):
                    continue
                key = leaf.casefold()
                if key in seen:
                    raise StudioError('В архивах движка Prism повторяется файл: ' + leaf)
                seen.add(key)
                if cancel.is_set():
                    raise StudioError('Установка остановлена. Её можно продолжить.')
                with bundle.open(item) as source, (staging / leaf).open('wb') as dest:
                    while True:
                        if cancel.is_set():
                            raise StudioError('Установка остановлена. Её можно продолжить.')
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break
                        dest.write(chunk)
    except (zipfile.BadZipFile, RuntimeError, OSError) as exc:
        raise StudioError('Не удалось распаковать проверенный архив движка Prism.') from exc


def install(root, kind, cancelled, progress):
    root = Path(root)
    target = runtime_directory(root, kind)
    if installed(root, kind):
        return plan(root, kind)
    packages = PACKAGES[kind]
    total = sum(size for _, size, _ in packages)
    cache = root / 'runtime/writer-downloads'
    cache.mkdir(parents=True, exist_ok=True)
    archives = []
    completed = 0
    for name, size, sha in packages:
        if cancelled.is_set():
            raise StudioError('Скачивание остановлено. Его можно продолжить.')
        archive = cache / name
        if archive.exists() and not _valid(archive, size, sha, cancelled):
            archive.rename(archive.with_name(archive.name + '.invalid-' + uid()))
        if not archive.exists():
            if cancelled.is_set():
                raise StudioError('Скачивание остановлено. Его можно продолжить.')
            offset = completed
            download_package(name, archive, size, sha, cancelled,
                             lambda done, _total: progress(offset + min(size, done), total))
        if not _valid(archive, size, sha, cancelled):
            raise StudioError('Проверка SHA-256 не прошла. Движок Prism не установлен.')
        archives.append(archive)
        completed += size
        progress(completed, total)
    tmp = root / 'runtime/tmp'
    tmp.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='prism-', dir=tmp) as folder:
        staging = Path(folder) / 'runtime'
        staging.mkdir()
        seen = set()
        for archive in archives:
            _extract(archive, staging, cancelled, seen)
        if not (staging / 'llama-server.exe').is_file():
            raise StudioError('В архиве нет llama-server.exe. Движок Prism не установлен.')
        required = ['llama.dll', 'ggml.dll']
        if kind == 'cuda':
            required += ['ggml-cuda.dll', 'cudart64_12.dll', 'cublas64_12.dll', 'cublasLt64_12.dll']
        if any(not (staging / name).is_file() for name in required):
            raise StudioError('В архивах движка Prism не хватает необходимых библиотек. Установка не выполнена.')
        atomic_json(staging / 'BUILD.json', {'release': RELEASE, 'kind': kind,
                    'packages': [{'file': name, 'sha256': sha} for name, _, sha in packages]})
        if cancelled.is_set():
            raise StudioError('Установка остановлена. Её можно продолжить.')
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            # Preserve an incomplete older attempt instead of overwriting it.
            target.rename(target.with_name(target.name + '.incomplete-' + uid()))
        try:
            staging.rename(target)
        except OSError as exc:
            raise StudioError('Не удалось установить движок Prism в папку Studio.') from exc
    return plan(root, kind)
