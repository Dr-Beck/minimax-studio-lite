"""Standalone distribution without heavy H3 weights; complete small support models."""
from datetime import datetime
from pathlib import Path, PurePosixPath, PureWindowsPath
from concurrent.futures import ThreadPoolExecutor
import shutil
import subprocess

from .full_bundle import FullBundle, runtime_tree, EXCLUDED
from .portable import distribution_files, DIRECTORIES, CODE_DIRECTORIES, FILES
from .storage import StudioError, atomic_json, read_json

FIRST_RUN = '''Studio Lite — Windows x64, NVIDIA с актуальным драйвером.
Передавайте всю папку «MiniMax Studio» из Сборки/lite (можно упаковать её в 7-Zip).
Python, ComfyUI, Turbo REF и FL, видео-VAE INT8 и аудио-VAE уже включены. Основные H3 скачиваются отдельно. FP16 VAE доступен для отдельной загрузки. Запустите MiniMax Studio.exe.
Откройте «Подключения» → «Модели: скачать или подключить свои».
1. Если моделей нет: «Скачать недостающие модели», проверьте размер,
   оставьте 16 потоков и нажмите «Скачать этот комплект».
   Скачивание с Hugging Face; готовые части сохраняются, SHA-256 проверяется.
2. Если модели уже есть: выберите найденную папку или укажите папку models,
   ComfyUI либо portable-сборки. Нажмите «Подключить без копирования».
   Исходные модели и настройки чужого ComfyUI не изменяются.
Затем «Обновить проверку» и запустите MiniMax. При необходимости выберите
вариант модели и энкодера в «Модели H3». Для изменения путей остановите движок.
Каталог ссылок, размеров и SHA-256: MODEL_DOWNLOADS.json.
Скорость зависит от соединения и HF; 16 потоков не гарантируют ускорение.
Базовый план включает два режима H3, энкодер, VAE и Turbo LoRA; уже имеющиеся файлы не скачиваются повторно.
Дополнительные LoRA скачиваются отдельно. Детектор лиц (~52 МБ), FaceRefine,
его библиотеки, RIFE (~23 МБ) и декодер превью TAEH3 (~23 МБ) уже включены. Модели анализа позы для видеореференсов (~18 МБ) также входят в комплект. FaceRefine использует установленные H3/VAE.
Экспорт по умолчанию 24 fps; 48–96 fps включаются в панели «RTX и RIFE». При ручной установке используйте engine/models:
diffusion_models — H3, text_encoders — энкодер, vae — VAE, loras — LoRA,
latent_upscale_models — латентный апскейлер 7+1. Папки уже созданы.
Для сценариста подключите свой аккаунт или локальную модель; доступен ручной ввод.
Личные проекты, персонажи RefMod, ключи и авторизация отправителя не включены.
'''

WEIGHTS = {'.safetensors', '.gguf', '.ckpt', '.pth', '.pt', '.onnx', '.bin', '.pkl', '.pickle', '.h5'}


def model_downloads_payload():
    from .model_downloads import full_catalog, source_url
    return {'schema': 1, 'threads': 16,
            'license_url': 'https://huggingface.co/Comfy-Org/MiniMax-H3',
            'files': [{'category': c, 'name': n, 'bytes': size, 'sha256': sha, 'url': source_url(c, n)}
                      for c, n, size, sha in full_catalog()]}


def no_weights(name):
    from .patch_installer import SMALL_MODELS
    from .lite_models import LITE_BUNDLED_MODELS
    normalized = name.replace('\\', '/')
    # .pth in site-packages is a Python path hook, not a model weight.
    path_hook = normalized.endswith('.pth') and '/site-packages/' in normalized
    return name in SMALL_MODELS or name in LITE_BUNDLED_MODELS or path_hook or (Path(name).suffix.lower() not in WEIGHTS and not name.startswith('runtime/face_refine/models/'))


class ModelFreeBundle(FullBundle):
    def __init__(self, service, source_root=None, resource_root=None):
        super().__init__(service)
        self.source_root = Path(source_root).resolve() if source_root else self.root
        self.resource_root = Path(resource_root).resolve() if resource_root else self.root

    def destination(self):
        from .folder_distribution import checked_path
        from .distribution_layout import destination
        return destination(self.root, 'lite')

    def inventory(self):
        if self.resource_root == self.root:
            settings = self.service.settings.get()
        else:
            from .settings import Settings
            from .storage import Store
            settings = Settings(Store(self.resource_root)).get()
        comfy = (self.resource_root / settings['comfy_path']).resolve()
        python = (self.resource_root / settings['python_path']).resolve().parent
        if not (comfy / 'comfy_extras/nodes_minimax_h3.py').is_file():
            raise StudioError('Для сборки нужен ComfyUI с MiniMax H3.')
        if not (python / 'python.exe').is_file() or not list(python.glob('python*._pth')) or not (python / 'Lib/site-packages/torch').is_dir():
            raise StudioError('Для сборки нужен portable Python MiniMax с PyTorch.')
        if self.source_root == self.resource_root:
            entries = list(distribution_files(self.resource_root))
        else:
            runtime_dirs = tuple(d for d in DIRECTORIES if d not in CODE_DIRECTORIES)
            entries = [(p, n) for p, n in distribution_files(self.resource_root, directories=runtime_dirs) if n not in FILES]
            entries.extend(distribution_files(self.source_root, directories=CODE_DIRECTORIES, resource_root=self.resource_root))
        from .writer_runtime import distribution_entries
        writer_files = distribution_entries(self.source_root, self.resource_root)
        if writer_files:
            entries = [(p, n) for p, n in entries if not n.startswith('runtime/bin/local-writer/')]
            entries.extend(writer_files)
        entries.extend(runtime_tree(comfy, 'MiniMaxRuntime/ComfyUI', EXCLUDED, root_only=True))
        entries.extend(runtime_tree(python, 'MiniMaxRuntime/python_embeded', {'__pycache__', 'cache', 'tmp', 'logs'}))
        # .bin may be browser/runtime data. Exclude weight names, retain known
        # non-model executable resources such as icudtl.dat and snapshot_blob.bin.
        entries = [(p, n) for p, n in entries if no_weights(n) or Path(n).name in ('snapshot_blob.bin', 'v8_context_snapshot.bin')]
        # Only allowlisted support weights; never arbitrary downloaded models.
        from .folder_distribution import digest
        from .patch_installer import SMALL_MODELS
        detector = 'runtime/face_refine/models/face_yolov8m.pt'
        if not any(n == detector for _, n in entries) or digest(self.resource_root / detector) != SMALL_MODELS[detector]:
            raise StudioError('Детектор FaceRefine отсутствует или не прошёл SHA-256; сборка остановлена.')
        source, name, expected = self.rife_entry(self.resource_root)
        if digest(source) != expected:
            raise StudioError('RIFE не прошла SHA-256; сборка остановлена.')
        entries = [(p, n) for p, n in entries if n != name]
        entries.append((source, name))
        if len({n.casefold() for _, n in entries}) != len(entries):
            raise StudioError('Повторяющиеся пути в сборке без моделей.')
        return entries

    def plan(self):
        from .distribution_layout import destination
        full = destination(self.root, 'full')
        if (full / 'bundle-manifest.json').is_file():
            manifest = read_json(full / 'bundle-manifest.json', {})
            if manifest.get('public_sanitized') and manifest.get('includes_models') is True:
                total = sum(x['bytes'] for x in manifest['files'])
                return {'path': str(self.destination()), 'bytes': total, 'free_bytes': shutil.disk_usage(self.root).free,
                        'includes_models': False, 'includes_rife': True, 'includes_face_detector': True,
                        'message': 'Lite из проверенной Full: все компоненты, кроме тяжёлых весов.'}
        entries = self.inventory()
        total = sum(p.stat().st_size for p, _ in entries)
        return {'path': str(self.destination()), 'bytes': total, 'free_bytes': shutil.disk_usage(self.root).free,
                'includes_models': False, 'includes_rife': True, 'includes_face_detector': True,
                'message': 'Studio + Python + ComfyUI + FaceRefine + RIFE. Тяжёлые модели H3 скачиваются или подключаются отдельно.'}

    def _build(self):
        try:
            report = self.build()
            if report.get('mode') != 'from-full' and (self.source_root/'integrations/release/model-allowlist.json').is_file():
                from .public_release import sanitize
                sanitize(self.root,self.destination(),self.source_root)
                report['bytes']=read_json(self.destination()/'BUILD.json')['bytes']
            with self.lock:
                self.path = Path(report['path'])
                if self.path.is_file():
                    self.path = self.path.parent
                self.state = dict(report, status='ready', progress=100, message='Сборка без моделей готова. Передавайте всю папку.', format='folder')
        except Exception as exc:
            with self.lock:
                self.state = {'status': 'cancelled' if self.cancel_event.is_set() else 'error', 'message': str(exc)}

    def build(self):
        from .distribution_layout import destination
        full = destination(self.root, 'full')
        manifest = read_json(full / 'bundle-manifest.json', {})
        if manifest.get('public_sanitized') and manifest.get('includes_models') is True:
            from .lite_from_full import build
            return build(full, self.destination(), check_cancel=self.check_cancel,
                         strict_tree=(self.source_root / '.git').exists())
        if (self.source_root / '.git').exists() and (self.source_root / 'integrations/release/model-allowlist.json').is_file():
            raise StudioError('Для выпуска Lite сначала соберите и очистите Full штатным сборщиком; существующая Lite сохранена.')
        from .folder_distribution import checked_path, digest
        target = self.destination()
        if self.resource_root != self.root and (self.resource_root.is_relative_to(target.resolve()) or target.resolve().is_relative_to(self.resource_root)):
            raise ValueError('Build output must be separate from the resource installation')
        if (target / 'bundle-manifest.json').is_file():
            from .folder_distribution import refresh
            return refresh(self.root, code_only=True, source_root=self.source_root, resource_root=self.resource_root, edition='lite')
        old = read_json(target / 'bundle-manifest.json', {})
        if target.exists() and old.get('includes_models') is not False:
            raise StudioError('Папка назначения занята. Нужна отдельная папка «Сборка без моделей».')
        entries = self.inventory()
        stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        stage = checked_path(self.root, 'runtime/portable/model-free-' + stamp)
        total = sum(p.stat().st_size for p, _ in entries)
        if shutil.disk_usage(self.root).free < total + 1024**3:
            raise StudioError('Недостаточно места для сборки без моделей: нужно ' + str(round(total / 1024**3, 1)) + ' ГБ.')
        stage.mkdir(parents=True)
        from .patch_installer import ensure_model_layout
        ensure_model_layout(stage)
        # The stage is a new, private directory. Validate names and each parent
        # once, not every ancestor for every one of tens of thousands of files.
        outputs = {}
        for _, name in entries:
            parts = PurePosixPath(name)
            if parts.is_absolute() or PureWindowsPath(name).drive or '\\' in name or any(p in ('..', '.') for p in parts.parts):
                raise StudioError('Недопустимый путь в сборке: ' + name)
            parent = str(parts.parent)
            if parent not in outputs:
                directory = stage if parent == '.' else checked_path(stage, parent)
                directory.mkdir(parents=True, exist_ok=True)
                outputs[parent] = directory
        def copy_file(entry):
            source, name = entry
            self.check_cancel()
            parts = PurePosixPath(name)
            out = outputs[str(parts.parent)] / parts.name
            if out.exists():
                raise StudioError('Неожиданный файл во временной сборке: ' + name)
            before = source.stat()
            shutil.copy2(source, out)
            sha = digest(out)
            after = source.stat()
            if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns) or sha != digest(source):
                raise StudioError('Исходный файл изменился при сборке: ' + name)
            return {'path': name, 'bytes': before.st_size, 'sha256': sha}
        records, completed = [], 0
        with ThreadPoolExecutor(max_workers=16, thread_name_prefix='studio-bundle-copy') as pool:
            for record in pool.map(copy_file, entries):
                records.append(record)
                completed += record['bytes']
                with self.lock:
                    self.state.update(message='Без моделей: ' + record['path'], progress=round(100 * completed / max(total, 1), 1))
        atomic_json(stage / 'data/settings.json', {'comfy_path': 'MiniMaxRuntime/ComfyUI',
            'python_path': 'MiniMaxRuntime/python_embeded/python.exe', 'text_encoder': '', 'auto_discover': True,
            'export_fps': 24})
        atomic_json(stage / 'MODEL_DOWNLOADS.json', model_downloads_payload())
        (stage / 'ПЕРВЫЙ ЗАПУСК.txt').write_text(FIRST_RUN, encoding='utf-8')
        for name in ('data/settings.json', 'MODEL_DOWNLOADS.json', 'ПЕРВЫЙ ЗАПУСК.txt', 'engine/models/КУДА КЛАСТЬ МОДЕЛИ.txt'):
            p = stage / name
            if p.is_file():
                records.append({'path': name, 'bytes': p.stat().st_size, 'sha256': digest(p)})
        atomic_json(stage / 'bundle-manifest.json', {'schema': 1, 'includes_models': False, 'includes_rife': True, 'files': records})
        try:
            commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=self.source_root, text=True,
                stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).strip()
        except (OSError, subprocess.SubprocessError):
            commit = read_json(self.source_root / 'BUILD.json', {}).get('source_commit')
        report = {'built_at': stamp, 'version': (self.source_root / 'VERSION').read_text().strip(), 'source_commit': commit,
                  'includes_models': False, 'includes_rife': True, 'files_verified': len(records), 'bytes': sum(r['bytes'] for r in records),
                  'sha256': 'all distributed files verified against source; no H3 GPU render', 'path': str(target)}
        from .distribution_layout import release_version
        report.update(distribution_version=release_version(self.source_root), edition='lite')
        atomic_json(stage / 'BUILD.json', {k: v for k, v in report.items() if k != 'path'})
        self.check_cancel()
        backup = None
        if target.exists():
            # Preserve the old distribution, including any user-created files.
            backup = checked_path(self.root, 'runtime/portable/model-free-backup-' + stamp)
            target.rename(backup)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            stage.rename(target)
        except OSError:
            if backup:
                backup.rename(target)
            raise
        return report
