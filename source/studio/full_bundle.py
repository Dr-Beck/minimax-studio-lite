"""Complete offline distribution using the selected, installed MiniMax runtime."""
import hashlib
import os
from pathlib import Path
import shutil
import threading

from .portable import distribution_files
from .model_paths import resolve_model
from .model_downloads import CATALOG
from .storage import StudioError, atomic_json, read_json
from .rife import RIFE_MODEL
from .bundled_models import installed_entries, h3_entries

FIRST_RUN = ('Комплект Studio + MiniMax + Python. В Lite включены Turbo REF и FL, видео-VAE INT8 и аудио-VAE; основные модели скачиваются отдельно. Видео-VAE FP16 можно скачать дополнительно.\n'
             'Передавайте ВСЮ папку «MiniMax Studio» на диск NTFS/exFAT. ZIP не требуется.\n'
             'Запустите MiniMax Studio.exe. Программа сама проверит компьютер и запустит свой движок.\n'
             'Если проверка не прошла, откройте «Подключения»: там указана причина и следующее действие.\n'
             'Недостающие модели можно скачать в «Подключениях» или подключить существующие.\n'
             'Нужны Windows x64, совместимая NVIDIA с драйвером и достаточно памяти для MiniMax H3.\n'
             'Установка системного Python, Git и узлов вручную не требуется.\n'
             'Нажмите «Сценарист»: выберите найденную локальную модель или скачайте её. LM Studio запускать не нужно.\n'
             'Через «ChatGPT или другой API…» можно войти в свой аккаунт. Есть ручной сценарий.\n'
             'Личные проекты и авторизация владельца исходной Studio в комплект не входят.\n')

EXCLUDED = {'__pycache__', 'models', 'custom_nodes', 'input', 'output', 'temp', 'user', 'tests',
            'tests-unit', 'script_examples', 'cache', '.cache', 'tmp', 'logs', 'venv', '.venv'}
PRIVATE = {'auth.json', 'credentials.json', 'extra_model_paths.yaml', 'config.ini', 'user_settings.json', 'direct_url.json'}


def runtime_tree(base, prefix, excluded, root_only=False):
    for folder, dirs, files in os.walk(base, followlinks=False):
        dirs[:] = [d for d in dirs if d != '__pycache__' and not (d in excluded and (not root_only or Path(folder) == Path(base))) and not d.startswith('.')
                   and not (Path(folder)/d).is_symlink() and not getattr(Path(folder)/d, 'is_junction', lambda: False)()]
        for name in files:
            path = Path(folder)/name
            if path.is_symlink() or name in PRIVATE or name.startswith(('.env', 'credentials')) or (path.suffix.lower() in ('.pyc', '.log', '.key', '.pem', '.tmp') and name != 'cacert.pem'):
                continue
            yield path, prefix + '/' + path.relative_to(base).as_posix()


class FullBundle:
    def __init__(self, service):
        self.service = service
        self.root = service.store.root
        self.lock = threading.Lock()
        self.state = {'status': 'idle'}
        self.path = None
        self.cancel_event = threading.Event()

    def inventory(self):
        settings = self.service.settings.get()
        comfy = (self.root / settings['comfy_path']).resolve()
        python = (self.root / settings['python_path']).resolve().parent
        if not (comfy/'comfy_extras/nodes_minimax_h3.py').is_file():
            raise StudioError('Для полного комплекта сначала выберите ComfyUI с MiniMax H3.')
        if not (python/'python.exe').is_file() or not list(python.glob('python*._pth')) or not (python/'Lib/site-packages/torch').is_dir():
            raise StudioError('Для переноса нужен portable Python MiniMax с библиотеками. Виртуальное окружение venv нельзя переносить как готовую установку.')
        entries = [(source, name, None) for source, name in distribution_files(self.root)]
        from .patch_installer import SMALL_MODELS
        detector = 'runtime/face_refine/models/face_yolov8m.pt'
        if not any(name == detector for _, name, _ in entries):
            raise StudioError('Для полного комплекта нужен детектор FaceRefine.')
        entries = [(source, name, SMALL_MODELS.get(name, sha)) for source, name, sha in entries]
        entries += [(source, name, None) for source, name in runtime_tree(comfy, 'MiniMaxRuntime/ComfyUI', EXCLUDED, root_only=True)]
        entries += [(source, name, None) for source, name in runtime_tree(python, 'MiniMaxRuntime/python_embeded', {'__pycache__', 'cache', 'tmp', 'logs'})]
        # The sender's custom encoder is not a public distribution default.
        encoder = CATALOG[2][1] if (self.root/'integrations/release/model-allowlist.json').is_file() else settings.get('text_encoder') or CATALOG[2][1]
        for category, name, size, sha in [*CATALOG, RIFE_MODEL]:
            chosen = encoder if category == 'text_encoders' else name
            found = resolve_model(comfy, category, chosen, studio_root=self.root)
            if not found:
                raise StudioError('Полный комплект не собран: отсутствует ' + chosen + '. Сначала скачайте недостающие модели.')
            source = found[1]
            canonical = source.name == name
            if canonical and source.stat().st_size != size:
                raise StudioError('Неожиданный размер модели: ' + source.name)
            entries.append((source, 'MiniMaxRuntime/ComfyUI/models/' + category + '/' + source.name, sha if canonical else None))
        entries.extend(installed_entries(self.root))
        present = {name.casefold() for _, name, _ in entries}
        entries.extend(entry for entry in h3_entries(self.root, comfy) if entry[1].casefold() not in present)
        names = [name.casefold() for _, name, _ in entries]
        if len(set(names)) != len(names):
            raise StudioError('В комплекте обнаружены повторяющиеся пути.')
        return entries, Path(encoder).name

    def destination(self):
        from .folder_distribution import checked_path
        from .distribution_layout import destination
        return destination(self.root, 'full')

    def rife_entry(self, resource_root=None):
        root = Path(resource_root).resolve() if resource_root else self.root
        if root == self.root:
            settings = self.service.settings.get()
        else:
            from .settings import Settings
            from .storage import Store
            settings = Settings(Store(root)).get()
        comfy = (root / settings['comfy_path']).resolve()
        category, name, size, sha = RIFE_MODEL
        found = resolve_model(comfy, category, name, studio_root=root)
        if not found or found[1].stat().st_size != size:
            raise StudioError('Для полного комплекта нужен ' + name + ' в models/frame_interpolation выбранного ComfyUI.')
        return found[1], 'MiniMaxRuntime/ComfyUI/models/' + category + '/' + name, sha

    def plan(self):
        target = self.destination()
        existing = (target / 'bundle-manifest.json').is_file()
        if target.exists() and not existing:
            raise StudioError('Папка полной сборки существует без manifest. Она не будет перезаписана; сначала сохраните её отдельно.')
        if existing:
            from .portable import CODE_DIRECTORIES
            from .folder_distribution import RTX_DIRECTORIES
            entries = [(p,n,None) for p,n in distribution_files(self.root,directories=CODE_DIRECTORIES + RTX_DIRECTORIES)]
            entries.append(self.rife_entry())
            entries.extend(installed_entries(self.root))
            settings = self.service.settings.get()
            comfy = (self.root / settings['comfy_path']).resolve()
            entries.extend(h3_entries(self.root, comfy))
            encoder = None
        else:
            entries, encoder = self.inventory()
        return {'bytes': sum(p.stat().st_size for p, _, _ in entries), 'files': len(entries),
                'free_bytes': shutil.disk_usage(self.root).free, 'encoder': encoder, 'path':str(target),
                'mode':'update' if existing else 'create',
                'message': 'Обновление одной папки: программа, RIFE, RTX и базовые модели из списка поставки. Личные LoRA и сторонние модели не копируются.' if existing else 'Создание одной полной папки: Studio, Python, ComfyUI и базовые модели. Личные проекты, LoRA и аккаунты исключены.'}

    def status(self):
        with self.lock:
            return dict(self.state)

    def start(self):
        with self.lock:
            if self.state['status'] == 'building':
                return dict(self.state)
            self.cancel_event.clear()
            self.state = {'status': 'building', 'message': 'Готовим папку для передачи', 'progress': 0}
            self.path = None
        threading.Thread(target=self._build, daemon=True, name='studio-folder-bundle').start()
        return self.status()

    def cancel(self):
        self.cancel_event.set()
        return self.status()

    def check_cancel(self):
        if self.cancel_event.is_set():
            raise StudioError('Копирование остановлено. Повторное действие продолжит подготовку той же папки.')

    def open_folder(self):
        with self.lock:
            if self.state['status'] != 'ready' or not self.path or not self.path.is_dir():
                raise StudioError('Папка ещё не готова.',409)
            from .shell_open import open_path
            target = self.path
        return open_path(target, root=self.root)

    def _build(self):
        partial = None
        try:
            from .folder_distribution import checked_path, digest, refresh
            target = self.destination()
            self.plan()
            self.check_cancel()
            if (target/'bundle-manifest.json').is_file():
                # Short code-only commit is completed as one operation. Never
                # interrupt it halfway through replacing executable modules.
                with self.lock:
                    self.state.update(message='Обновляем программу; дождитесь завершения записи.',progress=None)
                report = refresh(self.root,code_only=True,additional_files=[self.rife_entry()])
                total = report['bytes']
            else:
                entries, encoder = self.inventory()
                total = sum(p.stat().st_size for p, _, _ in entries)
                partial = checked_path(self.root,'runtime/portable/folder-building')
                marker=checked_path(partial,'folder-build.json')
                if partial.exists() and not marker.is_file():
                    raise StudioError('Временная папка уже занята неизвестными файлами; автоматическое изменение остановлено.')
                partial.mkdir(parents=True,exist_ok=True)
                from .patch_installer import ensure_model_layout
                ensure_model_layout(partial)
                atomic_json(marker,{'owner':'MiniMax Studio folder builder','schema':1})
                progress_path=checked_path(partial,'copy-progress.json')
                recorded=read_json(progress_path,{})
                remaining=sum(source.stat().st_size for source,name,_ in entries
                              if not checked_path(partial,name).is_file())
                if shutil.disk_usage(self.root).free < remaining + 1024**3:
                    raise StudioError('Недостаточно места для полной папки. Нужны ещё '+str(round(remaining/1024**3,1))+' ГБ.')
                manifest=[];completed=0
                for source,name,expected in entries:
                    self.check_cancel()
                    before=source.stat();out=checked_path(partial,name)
                    cached=recorded.get(name)
                    sha=None
                    if (cached and out.is_file() and cached.get('source_bytes')==before.st_size
                            and cached.get('source_mtime_ns')==before.st_mtime_ns
                            and out.stat().st_size==before.st_size):
                        sha=digest(out)
                        if sha!=cached.get('sha256') or expected and sha!=expected:
                            sha=None
                    if sha is None:
                        out.parent.mkdir(parents=True,exist_ok=True)
                        temporary=checked_path(partial,name+'.copying')
                        h=hashlib.sha256()
                        with source.open('rb') as reader,temporary.open('wb') as writer:
                            while chunk:=reader.read(8*1024*1024):
                                self.check_cancel();writer.write(chunk);h.update(chunk)
                                with self.lock:
                                    self.state.update(progress=round(100*(completed+writer.tell())/total,1),message='Копируем '+name)
                        after=source.stat();sha=h.hexdigest()
                        if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns) or expected and sha!=expected:
                            raise StudioError('Файл изменился или не прошёл SHA256: '+name)
                        temporary.replace(out)
                        recorded[name]={'source_bytes':before.st_size,'source_mtime_ns':before.st_mtime_ns,'sha256':sha}
                        atomic_json(progress_path,recorded)
                    manifest.append({'path':name,'bytes':before.st_size,'sha256':sha})
                    completed+=before.st_size
                guide=partial/'engine/models/КУДА КЛАСТЬ МОДЕЛИ.txt'
                if guide.is_file():
                    manifest.append({'path':'engine/models/КУДА КЛАСТЬ МОДЕЛИ.txt','bytes':guide.stat().st_size,'sha256':hashlib.sha256(guide.read_bytes()).hexdigest()})
                self.check_cancel()
                # A resumed build may contain retired program files. Never
                # publish them or private/unlisted files.
                allowed={entry['path'] for entry in manifest}|{'folder-build.json','copy-progress.json'}
                for candidate in list(partial.rglob('*')):
                    checked_path(partial,candidate.relative_to(partial).as_posix())
                for candidate in partial.rglob('*'):
                    if candidate.is_file() and candidate.relative_to(partial).as_posix() not in allowed:
                        candidate.unlink()
                atomic_json(partial/'data/settings.json',{'comfy_path':'MiniMaxRuntime/ComfyUI',
                    'python_path':'MiniMaxRuntime/python_embeded/python.exe','text_encoder':encoder,'auto_discover':True})
                atomic_json(partial/'bundle-manifest.json',{'schema':1,'files':manifest,'includes_models':True})
                (partial/'ПЕРВЫЙ ЗАПУСК.txt').write_text(FIRST_RUN,encoding='utf-8')
                from .distribution_layout import release_version
                import subprocess
                try:
                    commit = subprocess.check_output(['git','rev-parse','HEAD'],cwd=self.root,text=True,
                        stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)).strip()
                except (OSError,subprocess.SubprocessError):
                    commit = read_json(self.root/'BUILD.json',{}).get('source_commit')
                atomic_json(partial/'BUILD.json',{'version':(self.root/'VERSION').read_text(encoding='utf-8').strip(),
                    'distribution_version':release_version(self.root),'edition':'full','source_commit':commit,
                    'includes_models':True,'includes_rife':True,'bytes':total,'files_in_manifest':len(manifest),
                    'sha256':'All copied files verified during initial build','gpu_test':'Not run'})
                if target.exists():
                    raise StudioError('Папка назначения появилась во время копирования. Готовые файлы оставлены в runtime/portable/folder-building.')
                target.parent.mkdir(parents=True,exist_ok=True)
                partial.replace(target)
                (target/'folder-build.json').unlink(missing_ok=True)
                (target/'copy-progress.json').unlink(missing_ok=True)
            if (self.root/'integrations/release/model-allowlist.json').is_file():
                from .public_release import sanitize
                sanitize(self.root,target,self.root)
                total=read_json(target/'BUILD.json')['bytes']
            with self.lock:
                self.path=target
                self.state={'status':'ready','progress':100,'message':'Папка для передачи готова. Передавайте её целиком.',
                            'path':str(target),'bytes':total,'includes_models':True,'format':'folder'}
        except Exception as exc:
            with self.lock:
                self.state={'status':'cancelled' if self.cancel_event.is_set() else 'error','message':str(exc),
                            'partial':str(partial) if partial else None}
