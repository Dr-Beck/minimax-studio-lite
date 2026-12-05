"""Small, edition-compatible ZIP overlays. Installation is ordinary extraction."""
import hashlib
import json
from pathlib import Path
import zipfile

from .distribution_layout import destination, release_version
from .overlay_update import bases_folder
from .patch_installer import permitted, digest, SMALL_MODELS, MODEL_CATEGORIES
from .storage import atomic_json, read_json


def publish(root, source_root=None, *, base_versions=None):
    root = Path(root).resolve()
    source_root = Path(source_root).resolve() if source_root else root
    version = (source_root / 'VERSION').read_text('utf-8').strip()
    release = release_version(source_root)
    snapshots = [read_json(p) for p in bases_folder(root).glob('*.json')]
    if base_versions is None:
        previous = sorted({s['version'] for s in snapshots if s['version'] != version},
                          key=lambda v: tuple(map(int, v.split('.'))))
        base_versions = previous[-2:]
    if not base_versions:
        raise ValueError('Нет исходной версии патча. Сохраните манифесты Full/Lite до обновления сборок.')
    sources, changed, commits, candidates = {}, {}, set(), {}
    for edition in ('full', 'lite'):
        target = destination(root, edition)
        build = read_json(target / 'BUILD.json', {})
        if build.get('version') != version:
            raise ValueError('Сначала обновите сборку ' + edition + ' до ' + version)
        commits.add(build.get('source_commit'))
        current = {r['path']: r for r in read_json(target / 'bundle-manifest.json', {}).get('files', [])
                   if permitted(r['path'])}
        if not current:
            raise ValueError('Нет манифеста сборки ' + edition)
        for base in base_versions:
            matches = [s for s in snapshots if s['version'] == base and s['edition'] == edition]
            if len(matches) != 1:
                raise ValueError(f'Нет исходного манифеста {base} / {edition}')
            before = {r['path']: r for r in matches[0]['files'] if permitted(r['path'])}
            # A raw overlay cannot delete old executable modules safely. Refuse
            # such a release at packaging time; replace retired modules with
            # compatible stubs in the source if removal affects execution.
            removed = sorted(set(before) - set(current))
            if removed:
                raise ValueError('Простой ZIP не удаляет файлы. Нужны совместимые заглушки для: ' + ', '.join(removed[:12]))
            for name, row in current.items():
                if before.get(name, {}).get('sha256') == row['sha256']:
                    continue
                if name in changed and changed[name]['sha256'] != row['sha256']:
                    raise ValueError('Разные файлы Full/Lite: ' + name)
                changed[name] = row
                sources[name] = target / name
                candidates[target / name] = row
    if len(commits) != 1 or None in commits:
        raise ValueError('Full и Lite должны быть собраны из одного коммита.')
    rows = [changed[name] for name in sorted(changed)]
    # Reject a bad payload before writing the archive. Only delta files are read.
    for path, row in candidates.items():
        actual = digest(path)
        if path.stat().st_size != row['bytes'] or actual != row['sha256']:
            raise ValueError('Файл сборки не совпадает с манифестом: ' + row['path'])
        if row['path'] in SMALL_MODELS and actual != SMALL_MODELS[row['path']]:
            raise ValueError('Непроверенная служебная модель: ' + row['path'])
    spec = {'schema': 2, 'format': 'overlay', 'family': 'MiniMax Studio',
            'release': release, 'app_version': version, 'source_commit': commits.pop(),
            'base_versions': list(base_versions), 'editions': ['full', 'lite'],
            'files': rows, 'includes_large_models': False,
            'model_directories': ['engine/models/' + name + '/' for name in MODEL_CATEGORIES],
            'verification': 'Publisher SHA-256 of every changed file and archived payload; no installer'}
    patches = root / 'Сборки/Патчи'
    patches.mkdir(parents=True, exist_ok=True)
    output = patches / f'MiniMax-Studio-{version}-from-{"-".join(base_versions)}.zip'
    if output.exists():
        with zipfile.ZipFile(output) as archive:
            if 'UPDATE.json' in archive.namelist() and json.loads(archive.read('UPDATE.json')) == spec:
                return read_json(output.with_suffix('.json'))
        raise ValueError('Эта версия патча уже опубликована. Повысьте VERSION и DISTRIBUTION_VERSION.')
    guide = ('MiniMax Studio ' + version + ' — обновление Full и Lite с версий ' + ', '.join(base_versions) + '.\n\n'
             '1. Закройте Studio и её движок.\n'
             '2. Распакуйте СОДЕРЖИМОЕ ZIP в папку Studio, рядом с MiniMax Studio.exe.\n'
             '3. Согласитесь на замену файлов. Запустите Studio как обычно.\n\n'
             'Установщика нет. BAT и PowerShell запускать не нужно.\n'
             'Проверки архива сделаны при выпуске. Модели и окружение при обновлении не сканируются.\n'
             'Настройки, проекты и ваши модели не входят в архив.\n')
    temporary = output.with_suffix('.building')
    try:
        with zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            archive.writestr('UPDATE.json', json.dumps(spec, ensure_ascii=False, indent=2).encode('utf-8'))
            archive.writestr('ОБНОВЛЕНИЕ.txt', guide.encode('utf-8-sig'))
            for directory in spec['model_directories']:
                archive.writestr(directory, b'')
            for row in rows:
                archive.write(sources[row['path']], row['path'])
        # One pass verifies CRC as well as SHA-256; no duplicate testzip scan.
        with zipfile.ZipFile(temporary) as archive:
            for row in rows:
                h = hashlib.sha256()
                with archive.open(row['path']) as stream:
                    for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b''):
                        h.update(chunk)
                if h.hexdigest() != row['sha256']:
                    raise ValueError('Повреждён файл ZIP: ' + row['path'])
        temporary.rename(output)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    result = {'path': str(output), 'bytes': output.stat().st_size, 'files': len(rows), 'removed': 0,
              'release': release, 'app_version': version, 'base_versions': list(base_versions),
              'sha256': digest(output), 'editions': ['full', 'lite'], 'format': 'overlay',
              'message': 'Патч готов: распакуйте в папку Studio с заменой файлов.'}
    atomic_json(output.with_suffix('.json'), result)
    return result


from .full_bundle import FullBundle


class PatchBundle(FullBundle):
    def _build(self):
        try:
            result = publish(self.root)
            with self.lock:
                self.path = Path(result['path']).parent
                self.state = dict(result, status='ready', progress=100)
        except Exception as exc:
            with self.lock:
                self.state = {'status': 'error', 'message': str(exc)}
