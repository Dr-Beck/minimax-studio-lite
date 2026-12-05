"""Explicit all-model unload; never touch another application's processes."""
import hashlib
import os
import signal
import subprocess

from .storage import StudioError


def measured():
    from .gpu_telemetry import snapshot
    from .memory_preflight import available_ram
    return {'gpus':{g['uuid']:g.get('memory_used_mb') for g in snapshot(force=True).get('gpus',[]) if g.get('uuid')},
            'ram_available_bytes':available_ram()}


def release(service, job, scope='all'):
    if scope in ('all','video') and service.cache_timer:service.cache_timer.cancel()
    before = measured()
    from .service import ACTIVE, uses_gpu
    targets = []
    for other in list(service.jobs.values()):
        targeted = scope == 'all' or scope == 'video' and uses_gpu(other) or scope == 'writer' and other.get('kind') in ('plan','prompt','rewrite')
        if targeted and other['id'] != job['id'] and other.get('owned') and other.get('status') in ACTIVE:
            targets.append(other)
            service.cancel_events[other['id']].set()
            other.update(status='cancelling',message='Выгрузка по команде пользователя')
            service.persist_job(other)
    if scope in ('all','writer'):
        service.settings.local_writer.automatic_paused_by_agent = True
        service.settings.local_writer.loading_cancel.set()
        service.settings.local_writer.stop_process('Модели выгружены пользователем')
        service.settings.codex.close()
    if scope in ('all','video'):
        engine=service.engine
        with engine.store.lock:
            engine.switch_serial = getattr(engine,'switch_serial',0)+1
            engine.switching=False
            # Future switches must not queue behind an invalidated, stuck switch.
            engine.switch_thread=None
            pending = getattr(engine, 'start_pending', None) is not None
            engine.start_pending = None
            process = engine.process
            orphans = list(getattr(engine, 'orphan_processes', ()))
            serial = engine.switch_serial
        service.cached_render=None
        result=release_video(service,before,scope,process,orphans,serial)
        with engine.store.lock:
            changed = (engine.switch_serial != serial or engine.process is not None or
                       getattr(engine, 'start_pending', None) is not None or bool(getattr(engine, 'orphan_processes', ())))
        if changed:
            result.update(status='unconfirmed', message='Состояние движка изменилось во время выгрузки; освобождение не подтверждено.')
        if pending:
            result.update(status='unconfirmed', message='Отменённый запуск ещё завершается; освобождение памяти пока не подтверждено.')
    else:
        result=report(before,measured(),scope)
    for other in targets:
        if other.get('status') in ACTIVE:
            other.update(submitted=False,force_stopped=True)
            service.finish(other,'cancelled','Остановлено командой выгрузки. Готовые файлы сохранены.')
    return result


def release_video(service,before,scope,process,orphans,serial):
    engine=service.engine
    expected=hashlib.sha256(str(service.store.root).lower().encode()).hexdigest()
    identity={}
    if not process and not orphans:
        try:identity=engine.call('/studio/identity',timeout=2)
        except StudioError:identity={}
    for owned in ([process] if process else []) + orphans:
        if owned.poll() is None:
            owned.terminate()
        try:owned.wait(timeout=10)
        except subprocess.TimeoutExpired:
            owned.kill();owned.wait(timeout=5)
        with engine.store.lock:
            if engine.process is owned:engine.process=None
            if owned in getattr(engine, 'orphan_processes', ()):
                engine.orphan_processes.remove(owned)
    if identity.get('root_hash') == expected:
        pid=identity.get('pid')
        if isinstance(pid,int) and pid>0 and pid!=os.getpid():
            from .agent_lifetime import process_exit_waiter
            with process_exit_waiter(pid) as wait:
                with engine.store.lock:
                    changed = (serial != engine.switch_serial or engine.process is not None or
                               getattr(engine, 'start_pending', None) is not None)
                    if not changed:
                        try:os.kill(pid,signal.SIGTERM)
                        except ProcessLookupError:pass
                if changed:
                    result = report(before, measured(), scope)
                    result.update(status='unconfirmed', message='Движок изменился во время выгрузки; завершение не подтверждено.')
                    return result
                if not wait(10):raise StudioError('Собственный движок не завершился после остановки.',500)
    engine.stopping_pid=None;engine._status=None
    return report(before,measured(),scope)


def report(before,after,scope):
    ram_before,ram_after=before['ram_available_bytes'],after['ram_available_bytes']
    return {'status':'unloaded','scope':scope,'before':before,'after':after,
            'freed_vram_mb':{uuid:max(0,value-after['gpus'].get(uuid,value)) for uuid,value in before['gpus'].items() if value is not None and after['gpus'].get(uuid) is not None},
            'freed_ram_bytes':max(0,ram_after-ram_before) if ram_before is not None and ram_after is not None else None,
            'message':('В настройках кнопки обе категории выключены.' if scope=='none' else 'Модели Studio выгружены. Следующая генерация загрузит их снова.'),
            'measurement_note':'Изменение общей занятой памяти компьютера; параллельные приложения могут влиять на показания.'}
