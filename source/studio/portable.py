"""Allowlisted distribution: never copy user data, browser state or credentials."""
from __future__ import annotations
import os
from pathlib import Path
import threading
import uuid
import zipfile

from .storage import StudioError

FILES = ('app.py', 'agent.py', 'studio_events.py', 'studio-events.cmd', 'engine_bootstrap.py', 'MiniMax Studio.exe', 'scripts/build_semantic_master.ps1', 'VERSION', 'DISTRIBUTION_VERSION', 'RELEASE_NOTES.md')
CODE_DIRECTORIES = ('studio', 'frontend', 'integrations', 'engine/custom_nodes/studio_bridge', 'engine/custom_nodes/H3SLA', 'engine/custom_nodes/H3FaceRefine', 'engine/custom_nodes/studio_refmods', 'engine/custom_nodes/H3-Optimizations', 'engine/custom_nodes/H3-Latent-Upscaler')
FACE_DIRECTORIES = ('runtime/face_refine',)
DIRECTORIES = CODE_DIRECTORIES + FACE_DIRECTORIES + ('runtime/python', 'runtime/vendor', 'runtime/bin', 'runtime/codex')
BLOCKED = {'__pycache__', '.git', 'node_modules', 'codex-home', 'auth.json', 'credentials.json', '.env', 'direct_url.json'}


def distribution_files(root, *, directories=DIRECTORIES, include_files=True, resource_root=None):
    root = Path(root)
    from .preview_decoder import NODE, PREVIEW_ASSET, PREVIEW_LICENSE, package
    if 'studio' in directories and (root / NODE).is_file():
        if not (root / PREVIEW_LICENSE).is_file():
            raise StudioError('Для сборки нужен файл лицензии TAEH3: ' + PREVIEW_LICENSE)
        yield package(root, resource_root), PREVIEW_ASSET
    if 'studio' in directories and (root / 'studio/motion_pose_assets/PROVENANCE.md').is_file():
        from .motion_pose_dependencies import prepare_for_distribution
        prepare_for_distribution(root)
    for name in FILES if include_files else ():
        p = root / name
        if not p.is_file():
            raise StudioError('Для переносимой копии не хватает ' + name)
        yield p, name
    for name in directories:
        base = root / name
        if not base.is_dir():
            if name in ('runtime/python', 'studio', 'frontend', 'engine/custom_nodes/studio_bridge', 'engine/custom_nodes/H3SLA'):
                raise StudioError('Для переносимой копии не хватает ' + name)
            continue
        for folder, dirs, files in os.walk(base, followlinks=False):
            dirs[:] = [d for d in dirs if d not in BLOCKED and not d.startswith('.') and not (Path(folder) / d).is_symlink()
                       and not getattr(Path(folder) / d, 'is_junction', lambda: False)()]
            for file in files:
                p = Path(folder) / file
                if file in BLOCKED or file.startswith(('.env', 'credentials')) or p.suffix.lower() in ('.pyc', '.log', '.key', '.pem', '.tmp') or p.is_symlink():
                    continue
                relative = p.relative_to(root).as_posix()
                if relative.casefold().startswith('studio/preview_assets/') and relative != PREVIEW_LICENSE:
                    continue  # Only the verified package above and its license.
                yield p, relative


class PortableCopy:
    def __init__(self, root):
        self.root = Path(root)
        self.lock = threading.Lock()
        self.state = {'status': 'idle'}
        self.path = None

    def status(self):
        with self.lock:
            return dict(self.state)

    def start(self):
        with self.lock:
            if self.state['status'] == 'building':
                return dict(self.state)
            self.state = {'status': 'building', 'message': 'Копируются только программа и её лёгкое окружение.', 'progress': 0}
            self.path = None
        threading.Thread(target=self._build, daemon=True, name='studio-portable-copy').start()
        return self.status()

    def _build(self):
        try:
            files = list(distribution_files(self.root))
            target = self.root / 'runtime/portable'
            target.mkdir(parents=True, exist_ok=True)
            path = target / ('MiniMax-Studio-friend-' + uuid.uuid4().hex[:10] + '.zip')
            partial = path.with_suffix('.partial')
            with zipfile.ZipFile(partial, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
                for index, (source, relative) in enumerate(files):
                    archive.write(source, 'MiniMax Studio/' + relative)
                    with self.lock:
                        self.state['progress'] = round(100 * (index + 1) / len(files))
                archive.writestr('MiniMax Studio/ПЕРВЫЙ ЗАПУСК.txt',
                    'Распакуйте всю папку на локальный диск и запустите MiniMax Studio.exe.\n'
                    'Подключения ищутся автоматически. Личные проекты и аккаунты в эту копию не входят.\n'
                    'Модели и GPU-окружение MiniMax не включены: выберите установленную сборку в «Подключениях».\n'
                    'Можно положить portable-сборку с ComfyUI и python_embeded в папку MiniMaxRuntime рядом с app.py.\n'
                    'Нажмите «Сценарист» и выберите локальную GGUF одной галочкой. Модель загрузится автоматически; LM Studio запускать не нужно.\n'
                    'Выберите нужную модель в списке. Studio не заменяет сценариста при обнаружении других моделей.\n')
            partial.replace(path)
            with self.lock:
                self.path = path
                self.state = {'status': 'ready', 'message': 'Чистая копия готова. Большие модели MiniMax не включены.',
                              'path': str(path), 'url': '/api/setup/package/download', 'bytes': path.stat().st_size}
        except Exception as exc:
            with self.lock:
                self.state = {'status': 'error', 'message': 'Не удалось собрать копию: ' + str(exc)}
