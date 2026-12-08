"""Choose an application-local CUDA runtime. No system installation or driver changes."""
from pathlib import Path
import hashlib
import json
import os
import threading
import time

from .storage import StudioError, atomic_json, read_json

BUNDLED = 'MiniMaxRuntime/python_embeded/python.exe'
MESSAGES = {
    'checking': ('Проверяем видеокарту', 'Checking the GPU'),
    'download': ('Загружаем совместимые компоненты для Studio', 'Downloading compatible Studio components'),
    'unpacking': ('Устанавливаем совместимые компоненты Studio', 'Installing compatible Studio components'),
    'testing': ('Проверяем совместимость на видеокарте', 'Testing the GPU with the new components'),
}


def needs_runtime(report):
    if not str(report.get('cuda', '')).startswith('13.'):
        return False
    # A device-count failure alone is not proof that the driver is old.
    # Try the alternate runtime only for a matching failure on an NVIDIA PC.
    return bool(report.get('gpu') or report.get('driver')) and (
        report.get('code') == 'driver_old' or report.get('cuda_error') in (35, 801))


class Compatibility:
    def __init__(self, engine):
        self.engine = engine
        self.root = Path(engine.store.root)
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.thread = None
        self.pending = None
        self.state = None
        self.checked = None
        self.recovered_exit = False
        self.stamp = self.root / 'runtime/compat/last-check.json'

    def selection(self):
        settings = self.engine.settings.get()
        values = [settings.get('python_path'), settings.get('gpu_execution'), os.getenv('CUDA_VISIBLE_DEVICES')]
        return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()

    def managed(self):
        settings = self.engine.settings.get()
        current = (self.root / settings.get('python_path', '')).resolve()
        from .cuda_runtime import PROFILE
        compatible = (self.root / 'runtime/compat' / PROFILE / 'python.exe').resolve()
        return (((current == (self.root / BUNDLED).resolve() and current.is_file()) or current == compatible)
                and read_json(self.root / 'BUILD.json', {}).get('edition') == 'lite'
                and hasattr(getattr(self.engine, 'service', None), 'computer_check'))

    def progress(self, stage, **extra):
        ru, en = MESSAGES[stage]
        with self.lock:
            self.state = dict(status='starting', compatibility=True, early=self.pending is None,
                              stage=stage, message=ru, message_en=en, **extra)

    def begin(self, launch=None, *, retry=False):
        """Coalesce setup, API and generation requests without blocking HTTP."""
        with self.lock:
            if self.stop.is_set():
                return None
            if self.state and self.state['status'] == 'starting':
                if launch is not None:
                    self.pending = launch
                    self.state = dict(self.state, early=False)
                return dict(self.state)
            if not self.managed():
                self.state = None
                return None
            if not retry and self.checked == self.selection():
                if self.state and launch is not None:
                    self.state = dict(self.state, early=False)
                return dict(self.state) if self.state else None
            self.pending = launch
            self.progress('checking')
            self.thread = threading.Thread(target=self._run, args=(retry,), daemon=True, name='studio-cuda-setup')
            self.thread.start()
            return dict(self.state)

    def after_exit(self, process, diagnostic):
        # Even a successful cached check may outlive a change in the Windows
        # GPU state. Retry once for a failed *startup* of our own CUDA 13 child.
        if not diagnostic or not needs_runtime(diagnostic) or not getattr(process, '_studio_launch', None):
            return
        with self.lock:
            if (self.recovered_exit or self.stop.is_set() or self.engine.process is not process
                    or self.engine.stopping_pid == process.pid or not self.managed()):
                return
            if (self.root/self.engine.settings.get()['python_path']).resolve() != (self.root/BUNDLED).resolve():
                return
            self.recovered_exit = True
            self.begin(process._studio_launch, retry=True)

    def _prepare(self, retry, selection):
        from .cuda_check import hardware
        from .computer_check import ComputerCheck
        service = self.engine.service
        from . import cuda_runtime
        settings = self.engine.settings.get()
        original = (self.root / settings['python_path']).resolve()
        alternate = original != (self.root / BUNDLED).resolve()
        lean = (self.root/'MiniMaxRuntime/studio-cu128-base.json').is_file()
        preparing = (lean and not alternate) or (alternate and cuda_runtime.installed(self.root) is None)
        repair = False
        hw = dict(hardware(), runtime='cu128' if alternate else 'cu130', selection=selection, attention=1)
        # Recheck after changing the GPU or driver. On subsequent healthy
        # launches the bootstrap still checks the actual CUDA device count.
        def remember():
            if hw.get('driver') and hw.get('gpu'):
                try:
                    atomic_json(self.stamp, hw)
                except OSError:
                    pass
        if (not retry and not preparing and hw.get('driver') and hw.get('gpu')
                and read_json(self.stamp, {}) == hw):
            from .cuda_check import attention_cached
            from .gpu_policy import resolve, environment
            if attention_cached(self.root, original, environment(os.environ, resolve(settings))):
                return
        check = ComputerCheck(service)
        data = {} if preparing else check._run()
        report = data.get('cuda') or {}
        if data.get('attention') == 'failed':
            raise StudioError(data.get('message') or 'Видеокарта не выполнила проверочное вычисление.')
        if report.get('code') == 'ok' and data.get('ready'):
            remember()
            return
        if alternate and not preparing:
            # Only rebuild a damaged installation on a deliberate retry.
            # A transient device error does not warrant another multi-GB transfer.
            repair = retry and (not report or report.get('code') == 'ok')
            if not repair:
                raise StudioError(report.get('message') if report and report.get('code') != 'ok'
                                  else data.get('message') or 'Повторите проверку компонентов Studio.',
                                  409, diagnostic=report if report.get('code') != 'ok' else None)
        if report.get('code') == 'ok' and not repair:
            return
        if not report and not preparing and not repair:
            # Missing base dependencies may still be arriving. The ordinary
            # engine startup reports any remaining import failure.
            return
        if not preparing and not repair and not needs_runtime(report):
            raise StudioError(report['message'], 409, diagnostic=report)
        if self.stop.is_set():
            return
        sample = [time.monotonic(), None, 0.]
        def update(done, total, message):
            now = time.monotonic()
            if sample[1] is None or done < sample[1]:
                sample[:] = [now, done, 0.]
            elif now - sample[0] >= .5:
                sample[:] = [now, done, (done - sample[1]) / (now - sample[0])]
            if done >= total:
                self.progress('unpacking')
            else:
                self.progress('download', bytes=done, total_bytes=total, network_speed=sample[2])
        self.progress('download', bytes=0, total_bytes=cuda_runtime.TOTAL, network_speed=0)
        candidate = Path(cuda_runtime.install(self.root, self.stop, update, repair=repair))
        if self.stop.is_set():
            return
        self.progress('testing')
        result = check._run(python_override=candidate)
        if not result.get('ready'):
            detail = result.get('cuda') or {}
            if detail.get('code') != 'ok' and detail.get('message'):
                raise StudioError(detail['message'], 409, diagnostic=detail)
            failed = ', '.join(c['name'] for c in result.get('checks', []) if not c.get('ok'))
            raise StudioError('Проверка компонентов Studio не прошла. '+(failed or result.get('message', '')))
        with self.engine.store.lock:
            current = (self.root / self.engine.settings.get()['python_path']).resolve()
            if self.stop.is_set() or current != original or self.selection() != selection or not self.managed():
                return
            self.engine.settings.update({'python_path':candidate.resolve().relative_to(self.root.resolve()).as_posix()})
            getattr(service, 'stop_engine_cache', lambda: None)()
            getattr(service, 'prepare_engine_cache', lambda: None)()
            hw.update(runtime="cu128", selection=self.selection())
            remember()
            # Keep the manual hardware page in sync with the verified runtime.
            with service.computer_check.lock:
                service.computer_check.state = result
            return hw["selection"]

    def _run(self, retry):
        error = None
        selection = self.selection()
        try:
            while not self.stop.is_set() and self.managed():
                try:
                    selection = self._prepare(retry, selection) or selection
                except Exception:
                    if self.selection() == selection:
                        raise
                latest = self.selection()
                if latest == selection:
                    break
                # A different GPU or interpreter was selected during a long
                # download. Probe that choice before handing off a queued launch.
                selection, retry = latest, False
                self.progress('checking')
        except Exception as exc:
            detail = getattr(exc, 'details', {}).get('diagnostic')
            message = str(exc) if isinstance(exc, StudioError) else 'Не удалось подготовить компоненты видеокарты. Повторите установку.'
            if not detail:
                detail = dict(code='compatibility_setup', title='Не удалось подготовить видеокарту',
                              title_en='GPU setup could not finish', message=message,
                              message_en='Studio could not prepare the compatible GPU components.',
                              action='Проверьте свободное место и соединение. Повторите подготовку. Скачанные части сохранятся.',
                              action_en='Check free disk space and the connection, then retry. Downloaded parts are kept.')
            error = dict(status='error', compatibility=True, message=message, diagnostic=detail)
            try:
                atomic_json(self.root/'runtime/logs/gpu-setup.json', dict(error, exception=type(exc).__name__))
            except OSError:
                pass
        with self.lock:
            launch, self.pending = self.pending, None
            self.checked = selection
            self.state = dict(error, early=launch is None) if error else None
            self.engine._status = None
            if launch is not None and not error:
                self.engine.launch_state = dict(status='starting', message='Запускается движок Studio…')
        try:
            if launch is not None and not error and not self.stop.is_set() and not self.engine.service.closing.is_set():
                self.engine.start(**launch)
        except Exception as exc:
            self.engine.launch_state = dict(status='error', message=str(exc))
        finally:
            self.engine.service.events.publish({'id':'engine', 'status':'compatibility_checked'})

    def close(self):
        self.stop.set()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(timeout=3)
