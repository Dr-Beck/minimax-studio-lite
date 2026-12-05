"""Apply GPU placement asynchronously without waiting for global VRAM counters."""
import hashlib
import os
import signal
import threading
import time

from .storage import StudioError


def request(engine, patch, jobs):
    from .gpu_policy import resolve
    with engine.store.lock:
        current = engine.settings.get()
        proposed = engine.settings.update(patch, persist=False)
        planned = resolve(proposed)
        # Selecting the already running placement is an idempotent operation.
        # It must not cancel work or stop the verified renderer.
        same_non_gpu = all(current.get(k) == proposed.get(k) for k in patch if k != 'gpu_execution')
        if planned and same_non_gpu and not engine.switching:
            state=engine.status(True)
            actual=state.get('actual_engine') or {}
            effective=state.get('execution_profile') or {}
            if ((state.get('status')=='ready' or state.get('status')=='configuration_changed' and state.get('configuration_reason')=='gpu_selection')
                    and state.get('owned') and actual.get('live') and actual.get('verified')
                    and effective.get('policy_sha256')==planned.get('policy_sha256')
                    and [str(u).lower() for u in effective.get('visible_uuids',[])] ==
                        [str(u).lower() for u in planned['visible_uuids']]):
                engine.settings.update(patch)
                engine.startup_error = None
                if state.get('status')=='configuration_changed':
                    state=engine.status(True)
                return engine.settings.public() | {'renderer_restart': state, 'reused': True}
        # Validate before saving, then keep this selection even if startup fails.
        engine.settings.update(patch)
        engine.switch_serial = getattr(engine, 'switch_serial', 0) + 1
        serial = engine.switch_serial
        engine.switching = True
        engine.switch_started_at = time.time()
        engine.startup_error = None
        thread = threading.Thread(target=run, args=(engine, jobs, serial, planned), daemon=True, name='studio-gpu-switch')
        engine.switch_thread = thread
        thread.start()
        return engine.settings.public() | {'renderer_restart': {'status':'starting', 'execution_profile':planned,
            'message':'GPU выбрана. Движок запускается в фоне; новые заявки сохраняются в очереди.'}}


def run(engine, jobs, serial, planned, previous=None):
    from .service import uses_gpu
    try:
        if serial != engine.switch_serial:
            return
        service = getattr(engine, 'service', None)
        try:
            if service:
                # The explicit switch supersedes owned work already running on
                # the old engine. Queued requests remain queued on the new GPU.
                for job in list(jobs.values()):
                    if job.get('owned') and uses_gpu(job) and job.get('status') in ('running', 'cancelling', 'interrupted') and not job.get('engine_command'):
                        service.cancel_events[job['id']].set()
                        job.update(status='cancelling',message='Переключение GPU')
                        service.persist_job(job)
            expected = hashlib.sha256(str(engine.store.root).lower().encode()).hexdigest()
            try:
                identity = engine.call('/studio/identity', timeout=2)
            except StudioError:
                identity = {}
            if serial != engine.switch_serial:return
            with engine.store.lock:
                if serial != engine.switch_serial:return
                old = engine.process
            if identity.get('root_hash') == expected:
                pid = identity.get('pid')
                if isinstance(pid, int) and pid > 0 and pid != os.getpid():
                    try:os.kill(pid, signal.SIGTERM)
                    except ProcessLookupError:pass
            elif old and old.poll() is None:
                # This process was created by this Engine object, even if still booting.
                old.terminate()
            if old:
                try:old.wait(timeout=10)
                except __import__('subprocess').TimeoutExpired:
                    old.kill();old.wait(timeout=5)
            with engine.store.lock:
                if serial != engine.switch_serial:return
                if engine.process is old:
                    engine.process = None
                engine.stopping_pid = None
                engine._status = None
            if service:
                for job in list(jobs.values()):
                    if job.get('owned') and uses_gpu(job) and job.get('status') == 'cancelling' and not job.get('engine_command'):
                        job.update(submitted=False,force_stopped=True)
                        service.finish(job,'cancelled','Остановлено переключением GPU. Готовые файлы сохранены.')
            if serial != engine.switch_serial:return
            # start chooses another local port if the old socket is still open.
            engine.start(allow_switch=True, switch_serial=serial)
        except Exception as exc:
            if serial == engine.switch_serial:
                engine.startup_error = str(exc)
            __import__('traceback').print_exc()
        finally:
            if serial == engine.switch_serial:
                engine.switching = False
                engine._status = None
                if service:
                    service.events.publish({'id':'engine','status':'starting'})
    finally:
        engine._status=None
