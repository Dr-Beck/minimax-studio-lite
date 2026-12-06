"""One-click orchestration of the existing, independently usable installers."""
import copy
from pathlib import Path
import threading
import time

from .storage import StudioError
from . import rtx_download
from .download_ranges import meter
from .setup_runtime_packages import MAXINE
from .lora_downloads import PUBLIC_ADAPTERS
from .lora_library import manager as lora_manager
from .user_loras import user_folder

LORA_SIZE = 131229656


class AutomaticSetup:
    def __init__(self, service, runtime, maxine):
        self.service, self.runtime, self.maxine = service, runtime, maxine
        self.lock = threading.RLock()
        self.cancel = threading.Event()
        self.thread = None
        self.active = None
        self.plans = None
        self.plans_at = 0
        self.rtx_cached = None
        self.rtx_signature = None
        self.state = dict(status='idle', pack=None, stage='', message='', bytes=0,
                          total_bytes=0, warnings=[])

    def _engine(self):
        root = self.service.store.root.resolve()
        configured = (root / self.service.settings.get().get('comfy_path', '')).resolve()
        if configured.is_relative_to(root) and (configured / 'main.py').is_file() and (configured / 'comfy').is_dir():
            return configured
        bundled = root / 'MiniMaxRuntime/ComfyUI'
        return bundled if (bundled / 'main.py').is_file() else root / 'engine'

    def _rtx_missing(self):
        # The wizard polls status. Recheck the three hashes only after a file
        # changes, so a damaged download can be repaired from the same screen.
        folder = Path(self.service.store.root) / 'runtime/bin/rtx-video'
        def signature(name):
            try:
                stat = (folder / name).lstat()
                return stat.st_size, stat.st_mtime_ns, stat.st_ino
            except OSError:
                return None
        current = tuple(signature(name) for name in rtx_download.FILES)
        if self.rtx_cached is None or current != self.rtx_signature:
            try:
                self.rtx_cached = rtx_download.missing(self.service.store.root)
            except Exception:
                # A problem inspecting optional RTX must not block core setup.
                self.rtx_cached = ['RTX Video']
            self.rtx_signature = current
        return self.rtx_cached

    def _plans(self):
        if self.plans is None or (self.state['status'] not in ('running', 'cancelling') and time.monotonic() - self.plans_at > 5):
            runtime = self.runtime.status()
            if not runtime.get('available'):
                raise StudioError('Автоматическая установка компонентов недоступна в этом комплекте.')
            result = {}
            for pack in ('base', 'full'):
                model = self.service.model_downloads.plan(str(self._engine()), 'recommended' if pack == 'base' else pack)
                runtime_bytes = sum(row['bytes'] for row in runtime['packages'])
                extra = sum(row['bytes'] for row in self.maxine.status()['packages']) if pack == 'full' else 0
                extra += rtx_download.ESTIMATE if self._rtx_missing() else 0
                from .discovery import find_model
                name = PUBLIC_ADAPTERS[0]['filename']
                if not ((user_folder(self.service.store.root) / name).exists() or find_model(self._engine(), 'loras', name, studio_root=self.service.store.root)):
                    extra += LORA_SIZE
                result[pack] = dict(bytes=runtime_bytes + model['bytes'] + extra,
                                    remaining_bytes=runtime_bytes + model['remaining_bytes'] + extra,
                                    optional_bytes_known=True)
            self.plans = result
            self.plans_at = time.monotonic()
        return self.plans

    def status(self):
        with self.lock:
            try:
                plans = copy.deepcopy(self._plans())
            except Exception:
                plans = {}  # RTX remains available even if model planning fails.
            return dict(**meter(self.active or self.cancel), plans=plans, rtx_missing=self._rtx_missing(),
                        rtx_estimate=rtx_download.ESTIMATE, rtx_max_bytes=rtx_download.SIZE,
                        **copy.deepcopy(self.state))

    def start(self, payload):
        if payload.get('confirmed') is not True:
            raise StudioError('Подтвердите загрузку компонентов и моделей.')
        pack = payload.get('pack')
        if pack not in ('base', 'full', 'rtx'):
            raise StudioError('Выберите базовый или полный комплект.')
        if pack != 'rtx':
            from .h3_terms import require
            require(self.service.store.root)
        with self.lock:
            if self.thread and self.thread.is_alive():
                raise StudioError('Автоматическая установка уже идёт.', 409)
            managers = (self.runtime, self.maxine, self.service.model_downloads, lora_manager(self.service))
            if any(m.status().get('status') in ('downloading', 'verifying', 'cancelling') for m in managers):
                raise StudioError('Другая загрузка уже выполняется. Дождитесь её завершения.', 409)
            plans = self._plans() if pack != 'rtx' else {}
            self.cancel.clear()
            self.state = dict(status='running', pack=pack, stage='starting', message='Подготавливаем установку…',
                              bytes=0, total_bytes=plans[pack]['bytes'] if pack != 'rtx' else (rtx_download.ESTIMATE if self._rtx_missing() else 0), warnings=[])
            self.thread = threading.Thread(target=self._run, args=(pack,), daemon=True, name='studio-automatic-setup')
            self.thread.start()
            return self.status()

    def stop(self):
        with self.lock:
            if self.thread and self.thread.is_alive():
                self.cancel.set()
                self.state.update(status='cancelling', message='Останавливаем установку…')
                if self.active is not None:
                    self.active.stop()
            return self.status()

    def _wait(self, manager, stage, offset):
        with self.lock:
            self.active = manager
            self.state['stage'] = stage
            if self.cancel.is_set():
                manager.stop()
        while True:
            current = manager.status()
            with self.lock:
                amount = current.get('bytes', current.get('bytes_downloaded', 0))
                self.state.update(bytes=offset + amount, message=current.get('message', ''))
            status = current.get('status')
            if status not in ('downloading', 'verifying', 'cancelling'):
                with self.lock:
                    self.active = None
                if self.cancel.is_set() or status == 'cancelled':
                    raise InterruptedError()
                if status not in ('ready', 'completed'):
                    raise StudioError(current.get('message') or 'Не удалось установить компонент.')
                return current
            if self.cancel.wait(.2):
                manager.stop()
                time.sleep(.2)

    def _run(self, pack):
        done = 0
        try:
            if pack == 'rtx':
                transferred = self._install_rtx(0)
                if self.cancel.is_set(): raise InterruptedError()
                with self.lock:
                    self.state.update(status='completed', stage='done', bytes=transferred,
                                      total_bytes=transferred, message='RTX Video установлен.')
                return
            initial = self.service.settings.get()
            engine = self._engine()
            if self.cancel.is_set(): raise InterruptedError()
            self.runtime.start({'confirmed': True})
            result = self._wait(self.runtime, 'runtime', done)
            done += result.get('total_bytes', 0)
            if self.cancel.is_set(): raise InterruptedError()
            self.service.model_downloads.start(str(engine), 16, 'recommended' if pack == 'base' else pack, configure=False)
            result = self._wait(self.service.model_downloads, 'models', done)
            done += result.get('total_bytes', 0)
            # Connect only if the previous configured path was unusable and nobody
            # changed the relevant settings during installation.
            from .discovery import inspect_installation
            current = self.service.settings.get()
            old_path = (self.service.store.root / initial.get('comfy_path', '')).resolve()
            old_valid = (old_path / 'main.py').is_file() and (old_path / 'comfy').is_dir()
            item = inspect_installation(self.service.store.root, str(engine), current.get('python_path', ''), current.get('text_encoder', ''))
            if not item['ready']:
                raise StudioError('Компоненты скачаны, но комплект ещё не готов: проверьте настройки движка.')
            keys = ('comfy_path', 'python_path', 'text_encoder')
            with self.service.store.lock:
                latest = self.service.settings.get()
                if all(latest.get(k) == initial.get(k) for k in keys) and not any(j['status'] in ('queued', 'running', 'cancelling') for j in self.service.jobs.values()):
                    updates = {}
                    if not old_valid:
                        updates['comfy_path'] = item['comfy_path']
                    if not (self.service.store.root / latest.get('python_path', '')).is_file():
                        updates['python_path'] = item['python_path']
                    if not latest.get('text_encoder'):
                        updates['text_encoder'] = item['encoder']
                    if updates and (not old_valid or old_path == engine):
                        self.service.settings.update(updates)
                final = self.service.settings.get()
                connected = ((self.service.store.root / final.get('comfy_path', '')).resolve() == engine and
                             (self.service.store.root / final.get('python_path', '')).is_file() and
                             bool(final.get('text_encoder')))
                if not connected:
                    with self.lock:
                        self.state['warnings'].append('Комплект скачан; прежние или занятые настройки сохранены. Подключите комплект через поиск после завершения текущих задач.')
            for stage in (('maxine', 'lora', 'rtx') if pack == 'full' else ('lora', 'rtx')):
                if self.cancel.is_set(): raise InterruptedError()
                try:
                    if stage == 'rtx':
                        done += self._install_rtx(done)
                        continue
                    if stage == 'maxine':
                        manager = self.maxine
                        manager.start({'confirmed': True})
                    else:
                        manager = lora_manager(self.service)
                        adapter = PUBLIC_ADAPTERS[0]
                        from .discovery import find_model
                        if ((user_folder(self.service.store.root) / adapter['filename']).exists() or
                                find_model(engine, 'loras', adapter['filename'], studio_root=self.service.store.root)):
                            continue
                        with self.lock: self.state.update(stage='lora', message='Получаем сведения о LoRA…')
                        plan = manager.plan(adapter['url'])
                        if self.cancel.is_set(): raise InterruptedError()
                        with self.lock: self.state['total_bytes'] += plan['bytes'] - LORA_SIZE
                        manager.start(plan['plan_id'])
                    result = self._wait(manager, stage, done)
                    done += result.get('total_bytes', result.get('bytes_total', 0))
                except InterruptedError:
                    raise
                except Exception as exc:
                    with self.lock: self.state['warnings'].append(({'maxine': 'Maxine', 'lora': 'Realism People', 'rtx': 'RTX Video'}[stage]) + ': ' + str(exc))
            if self.cancel.is_set(): raise InterruptedError()
            with self.lock:
                self.state.update(status='completed_with_warnings' if self.state['warnings'] else 'completed',
                                  stage='done', bytes=done, message='Основной комплект готов.' if self.state['warnings'] else 'Установка завершена.')
        except InterruptedError:
            with self.lock: self.state.update(status='cancelled', message='Установка остановлена. Повторный запуск продолжит установку.')
        except Exception as exc:
            with self.lock: self.state.update(status='error', message=str(exc))
        finally:
            with self.lock:
                self.active = None
                self.plans = None
                self.rtx_cached = None

    def _install_rtx(self, offset):
        if not self._rtx_missing():
            return 0
        downloaded = 0
        estimated = rtx_download.ESTIMATE
        with self.lock:
            self.state.update(stage='rtx', message='Загружаем RTX Video…')
        def progress(done, total, message):
            nonlocal downloaded, estimated
            with self.lock:
                if total > 1:
                    downloaded = done
                    self.state['total_bytes'] += total - estimated
                    estimated = total
                self.state.update(bytes=offset + downloaded, message=message)
        try:
            rtx_download.install(self.service.store.root, self.cancel, progress)
        except rtx_download.Cancelled as exc:
            raise InterruptedError() from exc
        return downloaded
