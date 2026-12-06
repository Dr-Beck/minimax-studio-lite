"""One-click orchestration of the existing, independently usable installers."""
import copy
from pathlib import Path
import threading
import time

from .storage import StudioError, atomic_json, read_json
from .build_metadata import metadata
from .h3_terms import accepted
from . import rtx_download
from .download_ranges import meter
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
        self.transfer = {}
        self.preference = Path(service.store.root) / 'data/private/setup-progress.json'
        self.preparation = read_json(self.preference, {})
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
                # An unreadable installation needs repair.
                self.rtx_cached = ['RTX Video']
            self.rtx_signature = current
        return self.rtx_cached

    def _remember(self, phase, warnings=()):
        value = dict(phase=phase, warnings=list(warnings), saved=self.state.get('bytes', 0) if phase == 'paused' else 0,
                     total=self.state.get('total_bytes', 0), stage=self.state.get('stage', ''))
        atomic_json(self.preference, value)
        self.preparation = value

    def _preparation_plan(self):
        runtime = self.runtime.status()
        if not runtime.get('available'):
            raise StudioError('В этой установке нет пакетов Lite.')
        size = sum(p['bytes'] for p in runtime['packages'])
        extra = sum(p['bytes'] for p in self.maxine.status()['packages'])
        rtx = rtx_download.ESTIMATE if self._rtx_missing() else 0
        adapter = LORA_SIZE if self._needs_adapter() else 0
        return dict(bytes=size + extra + rtx + adapter, runtime=size, maxine=extra, rtx=rtx, adapter=adapter)

    def _needs_adapter(self):
        from .discovery import find_model
        root = self.service.store.root
        name = PUBLIC_ADAPTERS[0]['filename']
        return not ((user_folder(root) / name).is_file() or find_model(self._engine(), 'loras', name, studio_root=root))

    def _writer(self):
        from .writer_setup import WriterSetup
        writer = self.service.settings.local_writer
        with writer.setup_lock:
            if writer.setup is None:
                writer.setup = WriterSetup(writer, self.service)
            return writer.setup

    def _remaining(self):
        return (self._preparation_plan()['bytes']
                + self.service.model_downloads.plan(str(self._engine()), 'full')['bytes']
                + self._writer().plan('9b')['download_bytes'])

    def prepare_on_open(self):
        """Desktop startup and the browser share a single idempotent admission path."""
        root = self.service.store.root
        _, build = metadata(root)
        with self.lock:
            if (build.get('edition') != 'lite' or not build.get('guided_setup')
                    or not accepted(root) or getattr(self.service, 'agent_mode', False)
                    or self.state['status'] != 'idle' or self.preparation.get('phase') == 'paused'
                    or any(j.get('status') in ('queued', 'running', 'cancelling') for j in self.service.jobs.values())):
                return self.status()
            return self.start(dict(pack='all', confirmed=True))

    def _prepare(self, tail=0):
        # One preparation path for first launch, repairs and the legacy API.
        # Recompute missing files on retry. All managers preserve their own parts.
        for attempt in range(4):
            try:
                plan = self._preparation_plan()
                with self.lock:
                    self.state.update(bytes=0, total_bytes=plan['bytes'] + tail, stage='runtime',
                                      message='Подготавливаем Studio…')
                if self.cancel.is_set():
                    raise InterruptedError()
                done = 0
                if plan['runtime']:
                    self.runtime.start({'confirmed': True})
                    done += self._wait(self.runtime, 'runtime', done).get('total_bytes', 0)
                if self.cancel.is_set():
                    raise InterruptedError()
                if plan['rtx']:
                    done += self._install_rtx(done)
                if self.cancel.is_set():
                    raise InterruptedError()
                if plan['maxine']:
                    self.maxine.start({'confirmed': True})
                    done += self._wait(self.maxine, 'maxine', done).get('total_bytes', 0)
                if self.cancel.is_set():
                    raise InterruptedError()
                if plan['adapter']:
                    with self.lock:
                        self.state.update(stage='lora', detail='', message='Подготавливаем Studio…')
                    manager = lora_manager(self.service)
                    adapter = manager.plan(PUBLIC_ADAPTERS[0]['url'])
                    if self.cancel.is_set():
                        raise InterruptedError()
                    with self.lock:
                        self.state['total_bytes'] += adapter['bytes'] - LORA_SIZE
                    manager.start(adapter['plan_id'])
                    done += self._wait(manager, 'lora', done).get('bytes_total', adapter['bytes'])
                with self.lock:
                    self.rtx_cached = None
                if self._preparation_plan()['bytes']:
                    raise StudioError('Не все файлы установлены.')
                with self.lock:
                    if self.cancel.is_set():
                        raise InterruptedError()
                    if self.state['pack'] == 'prepare':
                        self.state.update(status='completed', stage='done', bytes=done,
                                          total_bytes=done, message='Studio подготовлена.')
                return done
            except InterruptedError:
                raise
            except Exception as exc:
                import logging
                logging.getLogger(__name__).warning('Studio setup stage %s failed (%s)',
                                                    self.state['stage'], type(exc).__name__)
                with self.lock:
                    self.active = None
                if self.cancel.is_set():
                    raise InterruptedError() from exc
                if attempt == 3:
                    raise StudioError(str(exc) if isinstance(exc, StudioError) else 'Не удалось закончить установку. Проверьте интернет и свободное место.') from exc
                with self.lock:
                    self.state.update(stage='retry', message='Восстанавливаем загрузку…')
                if self.cancel.wait(2 ** (attempt + 1)):
                    raise InterruptedError()

    def _plans(self):
        if self.plans is None or (self.state['status'] not in ('running', 'cancelling') and time.monotonic() - self.plans_at > 5):
            preparation = self._preparation_plan()['bytes']
            result = {}
            for pack, selection in [('base', 'recommended'), ('full', 'full')]:
                model = self.service.model_downloads.plan(str(self._engine()), selection)
                result[pack] = dict(bytes=preparation + model['bytes'],
                                    remaining_bytes=preparation + model['remaining_bytes'],
                                    retained=model['bytes'] - model['remaining_bytes'])
            result['video'] = dict(result['base'])
            self.plans = result
            self.plans_at = time.monotonic()
        return self.plans

    def status(self):
        with self.lock:
            try:
                busy = self.state['pack'] in ('prepare', 'all') or self.preparation.get('phase') == 'paused'
                plans = {} if busy else copy.deepcopy(self._plans())
            except Exception:
                plans = {}  # RTX remains available even if model planning fails.
            return dict(preparation=copy.deepcopy(self.preparation), accepted=accepted(self.service.store.root),
                        **self._speed(), plans=plans, rtx_missing=self._rtx_missing(),
                        rtx_estimate=rtx_download.ESTIMATE, rtx_max_bytes=rtx_download.SIZE,
                        **copy.deepcopy(self.state))

    def _speed(self):
        owner = getattr(self.active, 'downloader', self.active)
        stats = meter(self.cancel if owner is None else getattr(owner, 'cancel', owner))
        if self.active is not None and not stats['network_speed']:
            stats.update(self.transfer)
        return stats

    def start(self, payload):
        if payload.get('confirmed') is not True:
            raise StudioError('Подтвердите загрузку компонентов и моделей.')
        pack = payload.get('pack')
        if pack not in ('all', 'prepare', 'video', 'base', 'full', 'rtx'):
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
            if pack == 'all':
                plans = {'all': {'bytes': 0}}
                self._remember('running')
            elif pack == 'prepare':
                plans = {'prepare': self._preparation_plan()}
            else:
                self.plans = None
                plans = self._plans() if pack != 'rtx' else {}
            self.cancel.clear()
            self.state = dict(status='running', pack=pack, stage='starting', message='Подготавливаем установку…',
                              bytes=0, total_bytes=plans[pack]['bytes'] if pack != 'rtx' else (rtx_download.ESTIMATE if self._rtx_missing() else 0), warnings=[])
            self.thread = threading.Thread(target=self._run, args=(pack,), daemon=True, name='studio-automatic-setup')
            self.thread.start()
            return self.status()

    def stop(self, *, closing=False):
        with self.lock:
            if self.thread and self.thread.is_alive():
                if self.state['pack'] == 'all' and not closing and self.state['status'] == 'running':
                    self._remember('paused')
                self.cancel.set()
                self.state.update(status='cancelling', message='Останавливаем установку…')
                if self.active is not None:
                    self.active.stop()
            return self.status()

    def _wait(self, manager, stage, offset):
        with self.lock:
            self.transfer = {}
            self.active = manager
            self.state['stage'] = stage
            if self.cancel.is_set():
                manager.stop()
        while True:
            current = getattr(manager, 'progress_snapshot', manager.status)()
            with self.lock:
                amount = current.get('bytes', current.get('bytes_downloaded', 0))
                self.transfer = dict(network_speed=current.get('network_speed') or current.get('bytes_per_second', 0),
                                     network_streams=current.get('network_streams', 0))
                if stage == 'writer':
                    amount = current.get('setup_bytes', 0)
                self.state.update(bytes=min(self.state['total_bytes'], max(self.state['bytes'], offset + amount)),
                                  detail=current.get('stage', ''), message=current.get('message', ''))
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
            if pack == 'prepare':
                return self._prepare()
            if pack == 'rtx':
                transferred = self._install_rtx(0)
                if self.cancel.is_set(): raise InterruptedError()
                with self.lock:
                    self.state.update(status='completed', stage='done', bytes=transferred,
                                      total_bytes=transferred, message='RTX Video установлен.')
                return
            complete = pack == 'all'
            selection = 'full' if complete or pack == 'full' else 'recommended'
            writer = self._writer() if complete else None
            writer_size = writer.plan('9b')['download_bytes'] if writer else 0
            model_size = self.service.model_downloads.plan(str(self._engine()), selection)['bytes']
            done = self._prepare(model_size + writer_size)
            initial = self.service.settings.get()
            engine = self._engine()
            if self.cancel.is_set(): raise InterruptedError()
            with self.lock:
                self.plans = None
                plan = self.service.model_downloads.plan(str(engine), selection)
                self.state.update(bytes=done, total_bytes=done + plan['bytes'] + writer_size, stage='models')
            if plan['bytes']:
                self.service.model_downloads.start(str(engine), 16, selection, configure=False)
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
            if self.cancel.is_set(): raise InterruptedError()
            if writer:
                from .writer_setup import factory_selection, selection_snapshot
                with self.lock:
                    self.state.update(stage='writer', bytes=done, detail='')
                plan = writer.plan('9b')
                if plan['download_bytes'] or (not plan['connected'] and factory_selection(selection_snapshot(writer.writer.settings))):
                    if self.cancel.is_set():
                        raise InterruptedError()
                    writer.start('9b')
                    self._wait(writer, 'writer', done)
                done += plan['download_bytes']
                if self._remaining():
                    raise StudioError('Не все файлы установлены. Продолжите загрузку.')
            with self.lock:
                if self.cancel.is_set():
                    raise InterruptedError()
                if complete:
                    self._remember('attention' if self.state['warnings'] else 'ready', self.state['warnings'])
                    self.state.update(total_bytes=done, detail='')
                self.state.update(status='completed_with_warnings' if self.state['warnings'] else 'completed',
                                  stage='done', bytes=done, message='Проверьте подключение движка.' if self.state['warnings'] else 'Установка завершена.')
            if (complete and connected and getattr(self.service, 'desktop_mode', False)
                    and not self.service.closing.is_set() and not self.cancel.is_set()):
                try:
                    self.service.engine.start()
                except Exception as exc:
                    self.service.engine.startup_error = str(exc)
        except InterruptedError:
            with self.lock: self.state.update(status='cancelled', message='Установка остановлена. Повторный запуск продолжит установку.')
        except Exception as exc:
            with self.lock:
                self.state.update(status='error', message=str(exc))
                if pack == 'all':
                    self._remember('error')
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
