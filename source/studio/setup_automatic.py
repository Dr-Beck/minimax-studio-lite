"""One-click orchestration of the existing, independently usable installers."""
import copy
from pathlib import Path
import threading
import time

from .storage import StudioError, atomic_json, read_json
from .build_metadata import metadata
from .h3_terms import accepted
from . import rtx_download
from .writer_setup import WRITER_LABELS, writer_options, bundle
from .gguf_catalog import model_id
from .model_downloads import standard_catalog
from .download_ranges import meter
from .lora_downloads import PUBLIC_ADAPTERS
from .lora_library import manager as lora_manager
from .user_loras import user_folder

LORA_SIZE = 131229656


class _PackageInstaller:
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
        value = dict(profile='standard', phase=phase, warnings=list(warnings), saved=self.state.get('bytes', 0) if phase == 'paused' else 0,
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
        if pack not in ('prepare', 'video', 'base', 'full', 'rtx'):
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
            if pack == 'prepare':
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
            selection = 'full' if pack == 'full' else 'recommended'
            writer_size = 0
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
            getattr(self.service, 'prepare_engine_cache', lambda: None)()
            with self.lock:
                self.state.update(status='completed_with_warnings' if self.state['warnings'] else 'completed',
                                  stage='done', bytes=done, message='Проверьте подключение движка.' if self.state['warnings'] else 'Установка завершена.')
        except InterruptedError:
            with self.lock: self.state.update(status='cancelled', message='Установка остановлена. Повторный запуск продолжит установку.')
        except Exception as exc:
            with self.lock:
                self.state.update(status='error', message=str(exc))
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


class AutomaticSetup(_PackageInstaller):
    """Software starts on open. Each model transfer needs its own saved choice."""

    def __init__(self, service, runtime, maxine):
        super().__init__(service, runtime, maxine)
        self.choices_path = self.preference.with_name('setup-choices.json')
        self.choices = read_json(self.choices_path, {})
        self.writer_model = self.choices.get('writer_model', '9b')
        if self.writer_model not in WRITER_LABELS:
            self.writer_model = '9b'
        # Before 1.173, '9b' meant a different repository. Never redirect
        # an unfinished transfer to different weights without a new choice.
        if (self.writer_model == '9b' and self.choices.get('writer') in ('running','paused')
                and self.choices.get('writer_repo') != bundle('9b')['repo']):
            for field in ('writer', 'writer_model', 'writer_repo', 'replace_writer'):
                self.choices.pop(field, None)
            atomic_json(self.choices_path, self.choices)
        # A pause in the old 127 GB queue was a pause of that obsolete queue.
        # Never turn it into consent for either independent model download.
        if self.preparation.get('profile') != 'parallel':
            self.preparation = {}
        self.opened = False
        self.closing = False
        self.runtime_ready = False
        self.seen_video_transfer = None
        self.connected = False
        self.connecting = False
        self.engine_error = None
        self.tasks = {}
        self.stops = {key: threading.Event() for key in ('video', 'writer')}
        self.owned = {}
        self.lanes = {key: dict(status='cancelled' if self.choices.get(key)=='paused' else 'waiting',
                                bytes=0, total_bytes=0, remaining_bytes=None, network_speed=0, message='')
                      for key in self.stops}

    def _save_choice(self, key, value):
        with self.lock:
            self.choices[key] = value
            atomic_json(self.choices_path, self.choices)

    def _remember(self, phase, warnings=()):
        self.preparation = dict(profile='parallel', phase=phase, warnings=list(warnings),
            saved=self.state['bytes'], total=self.state['total_bytes'], stage=self.state['stage'])
        atomic_json(self.preference, self.preparation)

    def status(self):
        with self.lock:
            lanes = copy.deepcopy(self.lanes)
            options = writer_options(self.service.store.root)
            selected = next(o for o in options if o['id'] == self.writer_model)
            settings = self.service.settings.get()
            field = {'builtin':'builtin_model', 'chatgpt':'codex_model'}.get(settings.get('provider'), 'model')
            lanes['writer'].update(configured=bool(str(settings.get(field) or '').strip()),
                                   manual=self.choices.get('writer_manual') is True)
            if lanes['writer']['status'] == 'waiting':
                # Also recognise models connected through the separate catalog.
                for option in options:
                    if option['remaining_bytes'] or settings.get('provider') != 'builtin':
                        continue
                    root = self.service.store.root
                    path = root / 'models/writer' / option['repo'].replace('/', '--') / option['files'][0]
                    if settings.get('builtin_model') == model_id(path, root):
                        selected = option
                        lanes['writer'].update(status='completed', remaining_bytes=0)
                        break
                else:
                    if not self.choices.get('writer_model'):
                        selected = next((o for o in options if not o['remaining_bytes']), selected)
                    lanes['writer']['remaining_bytes'] = selected['remaining_bytes']
            lanes['writer'].update(model=selected['id'], options=options, repo=selected['repo'], files=selected['files'])
            lanes['video']['files'] = [row[1] for row in standard_catalog()]
            writer = getattr(self.service.settings, 'local_writer', None)
            for key, manager in (('video', getattr(self.service, 'model_downloads', None)),
                                 ('writer', getattr(writer, 'downloads', None))):
                state = manager.status() if manager is not None else {}
                if (key == 'video' and state.get('status') == 'ready' and state.get('transfer_id')
                        and state['transfer_id'] != self.seen_video_transfer and not self.closing
                        and self.opened and lanes[key]['status'] in ('waiting', 'cancelled')):
                    # Refresh once after a separate picker finishes. Keep its progress
                    # visible until the local inventory reflects the new files.
                    task = self.tasks.get('discovery')
                    if not task or not task.is_alive():
                        self.seen_video_transfer = state['transfer_id']
                        self.tasks['discovery'] = threading.Thread(target=self._discover, daemon=True,
                                                                  name='studio-local-models')
                        self.tasks['discovery'].start()
                    lanes[key].update(external_active=True, external_files=state.get('files', []), external_repo='')
                    continue
                active = (key not in self.owned and lanes[key]['status'] != 'running'
                          and state.get('status') in ('downloading', 'verifying', 'cancelling')
                          and (key == 'video' or bool(state.get('files'))))
                lanes[key].update(external_active=active, external_files=state.get('files', []) if active else [],
                                  external_repo=state.get('repo', '') if active else '')
            discovery = self.tasks.get('discovery')
            lanes['video']['checking'] = bool(discovery and discovery.is_alive())
            engine = self._engine_state()
            desktop = getattr(self.service, 'desktop_mode', False)
            connected = engine['status'] == 'ready' if desktop else self.connected
            return dict(**copy.deepcopy(self.state), **self._speed(),
                        accepted=accepted(self.service.store.root), preparation=dict(self.preparation),
                        writer_runtime_ready=self.runtime_ready, connected=connected, engine=engine, **lanes)

    def prepare_on_open(self):
        root = self.service.store.root
        _, build = metadata(root)
        if (build.get('edition') != 'lite' or not accepted(root)
                or getattr(self.service, 'agent_mode', False)
                or any(j.get('status') in ('queued','running','cancelling') for j in self.service.jobs.values())):
            return self.status()
        with self.lock:
            if self.opened or self.closing:
                return self.status()
            self.opened = True
            getattr(self.service, 'prepare_engine_cache', lambda: None)()
            compat = getattr(getattr(self.service, 'engine', None), 'compat', None)
            if compat and getattr(self.service, 'desktop_mode', False):
                compat.begin()
            if self.preparation.get('phase') != 'paused':
                self._start_components()
            for key in self.lanes:
                if self.choices.get(key) == 'running':
                    self._begin(key)
            self.tasks['discovery'] = threading.Thread(target=self._discover, daemon=True, name='studio-local-models')
            self.tasks['discovery'].start()
            return self.status()

    def _discover(self):
        # Read local inventory only. No HTTP model metadata or network download.
        try:
            plan = self.service.model_downloads.plan(str(self._engine()), 'standard')
            with self.lock:
                lane = self.lanes['video']
                if lane['status'] in ('waiting','cancelled'):
                    lane.update(remaining_bytes=plan['remaining_bytes'])
                    if not plan['bytes']:
                        lane.update(status='completed')
            self._connect_if_ready()
        except Exception as exc:
            with self.lock:
                if self.lanes['video']['status'] == 'waiting':
                    self.lanes['video'].update(status='error', message=str(exc))

    def start(self, payload):
        if payload.get('pack') not in ('prepare','all'):
            return super().start(payload)
        if payload.get('confirmed') is not True:
            raise StudioError('Подтвердите установку.')
        from .h3_terms import require
        require(self.service.store.root)
        with self.lock:
            self._start_components()
        return self.status()

    def _start_components(self):
        if self.closing or (self.thread and self.thread.is_alive()):
            return
        self.cancel.clear()
        self.state = dict(status='running', pack='components', stage='starting', message='',
                          bytes=0, total_bytes=0, warnings=[])
        self._remember('running')
        self.thread = threading.Thread(target=self._components, daemon=True, name='studio-components')
        self.thread.start()

    def _components(self):
        try:
            writer = self._writer()
            size = writer.runtime_plan()['download_bytes']
            if not size:
                self._runtime_available()
            done = self._prepare(size)
            if self.cancel.is_set():
                raise InterruptedError()
            if size:
                writer.start_runtime()
                self._wait(writer, 'writer_runtime', done)
                done += size
                self._runtime_available()
            with self.lock:
                if self.cancel.is_set():
                    raise InterruptedError()
                self.state.update(status='completed', stage='done', bytes=done, total_bytes=done, message='')
                self._remember('ready')
            self._connect_if_ready()
        except Exception as exc:
            with self.lock:
                stopped = self.cancel.is_set() or isinstance(exc, InterruptedError)
                self.state.update(status='cancelled' if stopped else 'error', message='' if stopped else str(exc))
                if not stopped:
                    self._remember('error')
        finally:
            with self.lock:
                self.active = None
                self.rtx_cached = None

    def _runtime_available(self):
        with self.lock:
            self.runtime_ready = True
            if self.lanes['writer']['status'] == 'queued' and not self.closing:
                self._begin('writer')

    def stop(self, *, closing=False):
        with self.lock:
            if closing:
                self.closing = True
                for key in self.lanes:
                    self._pause(key, closing=True)
            if self.state['status'] == 'running' and not closing:
                self._remember('paused')
            if self.state['status'] in ('running','cancelling'):
                self.cancel.set()
                self.state.update(status='cancelling')
                if self.active is not None:
                    self.active.stop()
            return self.status()

    def shutdown(self):
        self.stop(closing=True)
        compat = getattr(getattr(self.service, 'engine', None), 'compat', None)
        if compat:
            compat.close()
        for task in [self.thread, *list(self.tasks.values())]:
            if task and task.is_alive():
                task.join(timeout=4)

    def choose(self, key, payload):
        from .h3_terms import require
        require(self.service.store.root)
        with self.lock:
            if self.closing or key not in self.lanes:
                raise StudioError('Настройка недоступна.')
            action = payload.get('action')
            if key == 'writer' and action == 'manual':
                writer = self.status()['writer']
                if writer['status'] != 'waiting' or writer.get('external_active') or writer['configured']:
                    raise StudioError('Состояние сценариста изменилось. Проверьте текущий выбор.', 409)
                self._save_choice('writer_manual', True)
            elif action == 'pause':
                self._pause(key)
            elif action == 'start':
                if self.lanes[key]['status'] == 'cancelling':
                    raise StudioError('Дождитесь остановки загрузки.',409)
                if self.lanes[key]['status'] in ('queued', 'running'):
                    return self.status()
                if key == 'writer':
                    choice = payload.get('model', self.writer_model)
                    if not isinstance(choice, str) or choice not in WRITER_LABELS:
                        raise StudioError('Выберите доступную модель сценариста.')
                    if payload.get('switch_model') is True:
                        current = self.service.settings.get()
                        self.choices['replace_writer'] = (current.get('builtin_model')
                                                          if current.get('provider') == 'builtin' else None)
                    elif self.lanes[key]['status'] not in ('cancelled', 'error'):
                        self.choices.pop('replace_writer', None)
                    self.choices.pop('writer_manual', None)
                    self.writer_model = choice
                    self.choices['writer_model'] = choice
                    self.choices['writer_repo'] = bundle(choice)['repo']
                self._begin(key)
            else:
                raise StudioError('Неизвестное действие.')
            return self.status()

    def _pause(self, key, closing=False):
        lane = self.lanes[key]
        if lane['status'] not in ('running','queued','cancelling'):
            return
        if not closing:
            self._save_choice(key, 'paused')
        self.stops[key].set()
        lane.update(status='cancelled' if lane['status']=='queued' else 'cancelling', network_speed=0)
        if key in self.owned:
            self.owned[key].stop()

    def _begin(self, key):
        if self.lanes[key]['status']=='running':
            return
        self._save_choice(key,'running')
        if key=='video':
            self.connected = False
        stop = self.stops[key] = threading.Event()
        lane = self.lanes[key]
        if key=='writer' and not self.runtime_ready:
            lane.update(status='queued',message='')
            return
        lane.update(status='running',bytes=0,total_bytes=0,network_speed=0,message='')
        task = threading.Thread(target=self._transfer,args=(key,stop),daemon=True,name='studio-'+key+'-setup')
        self.tasks[key] = task
        task.start()

    def _transfer(self,key,stop):
        lane = self.lanes[key]
        try:
            if key=='video':
                manager = self.service.model_downloads
                engine = str(self._engine())
                plan = manager.plan(engine,'standard')
                size = plan['bytes']
                start = lambda: manager.start(engine,16,'standard',configure=False)
            else:
                manager = self._writer()
                choice = self.writer_model
                plan = manager.plan(choice)
                size = plan['download_bytes']
                replace = self.choices.get('replace_writer')
                start = lambda: manager.start(choice, replace_model=replace) if replace else manager.start(choice)
            with self.lock:
                lane.update(total_bytes=size, remaining_bytes=plan.get('remaining_bytes',size))
            if stop.is_set():
                raise InterruptedError()
            if size or (key=='writer' and not plan['connected']):
                start()
                with self.lock:
                    self.owned[key] = manager
                    if stop.is_set():
                        manager.stop()
                while True:
                    current = manager.status()
                    if current['status'] not in ('downloading','verifying','cancelling'):
                        break
                    network = meter(getattr(manager,'cancel',stop))
                    with self.lock:
                        done = current.get('setup_bytes',current.get('bytes',0))
                        lane.update(bytes=min(size,done), remaining_bytes=max(0,size-done),
                                    network_speed=network['network_speed'] or current.get('network_speed') or current.get('bytes_per_second',0),
                                    detail=current.get('stage',''),message=current.get('message',''))
                    time.sleep(.18)
                if current['status'] not in ('ready','completed') and not stop.is_set():
                    raise StudioError(current.get('message') or 'Не удалось завершить загрузку.')
            if key=='video' and not stop.is_set() and manager.plan(engine,'standard')['bytes']:
                raise StudioError('Часть файлов не найдена. Продолжите загрузку.')
            with self.lock:
                self.owned.pop(key,None)
                if stop.is_set():
                    raise InterruptedError()
                if key == 'writer':
                    self.choices.pop('replace_writer', None)
                self._save_choice(key,'ready')
                lane.update(status='completed',bytes=size,remaining_bytes=0,network_speed=0,message='')
        except Exception as exc:
            with self.lock:
                self.owned.pop(key,None)
                lane.update(status='cancelled' if stop.is_set() else 'error',network_speed=0,
                            message='' if stop.is_set() else str(exc))
            return
        if key=='video':
            self._connect_if_ready()

    def _engine_state(self):
        engine = getattr(self.service, 'engine', None)
        compat = getattr(engine, 'compat', None)
        if compat and compat.state:
            return dict(compat.state)
        state = getattr(engine, 'launch_state', None) or {'status':'idle', 'message':''}
        if state['status'] in ('ready', 'starting', 'stopped', 'error'):
            return dict(state)
        if self.engine_error:
            return dict(status='error', message=self.engine_error)
        if self.connecting:
            return dict(status='starting', message='Подключаем движок…')
        return dict(state)

    def retry_engine(self):
        from .h3_terms import require
        require(self.service.store.root)
        with self.lock:
            if self.closing:
                raise StudioError('Studio закрывается.')
            state = self._engine_state()
            if state['status'] == 'starting':
                return self.status()
            self.engine_error = None
            engine = self.service.engine
            compat = getattr(engine, 'compat', None)
            early = state.get('early') and not (self.state['status'] == 'completed'
                                                and self.lanes['video']['status'] == 'completed')
            if compat and (state.get('compatibility') or state.get('diagnostic')):
                launch = None if early else dict(cancelled=self.service.closing.is_set)
                if compat.begin(launch, retry=True) is not None:
                    return self.status()
            # Reuse installed files, including setups with only one video mode.
            engine.launch_state = dict(status='starting', message='Запускается движок Studio…')
            def run():
                try:
                    engine.start(cancelled=self.service.closing.is_set)
                except Exception as exc:
                    engine.launch_state = dict(status='error', message=str(exc))
            self.tasks['retry'] = threading.Thread(target=run, daemon=True, name='studio-retry-engine')
            self.tasks['retry'].start()
            return self.status()

    def _connect_if_ready(self):
        with self.lock:
            if (self.closing or self.connected or self.connecting or self.state['status']!='completed'
                    or self.lanes['video']['status']!='completed'):
                return
            self.connecting = True
        try:
            from .discovery import inspect_installation
            root = self.service.store.root
            engine = self._engine()
            settings = self.service.settings.get()
            selected = (root/settings.get('comfy_path','')).resolve()
            if (selected/'main.py').is_file() and (selected/'comfy').is_dir():
                engine = selected
            item = inspect_installation(root,engine,settings.get('python_path',''),settings.get('text_encoder',''))
            if not item['ready'] or not all(p['ready'] for p in item.get('profiles',{}).values()):
                raise StudioError('Проверьте подключение моделей и движка в настройках.')
            with self.service.store.lock:
                current = self.service.settings.get()
                updates = {}
                for key,value in [('comfy_path',item['comfy_path']),('python_path',item['python_path']),('text_encoder',item['encoder'])]:
                    if current.get(key)==settings.get(key) and current.get(key)!=value:
                        updates[key]=value
                if updates and not any(j['status'] in ('queued','running','cancelling') for j in self.service.jobs.values()):
                    self.service.settings.update(updates)
            desktop = getattr(self.service, 'desktop_mode', False)
            if desktop and not self.closing and not self.service.closing.is_set():
                if self._engine_state()['status'] != 'stopped':
                    self.service.engine.start()
            with self.lock:
                # This flag means paths were configured. On desktop only a
                # response from our running Studio bridge confirms readiness.
                self.connected = True
                self.engine_error = None
        except Exception as exc:
            with self.lock:
                self.engine_error = str(exc)
        finally:
            with self.lock:
                self.connecting = False
