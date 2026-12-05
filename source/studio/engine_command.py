"""Engine operations return a receipt before contacting or starting the renderer."""
import time

from .storage import StudioError, now


def start(service, patch=None, *, action='gpu_settings'):
    titles = {'gpu_settings': 'Применение GPU и моделей', 'engine_start': 'Запуск движка',
              'engine_stop': 'Остановка движка', 'engine_unload': 'Выгрузка моделей'}
    if action not in titles:
        raise StudioError('Неизвестная команда движка.')
    accepted = service.engine.apply_gpu_settings(patch or {}, service.jobs) if action == 'gpu_settings' else None
    project = service.store.create({'title': 'Настройка движка', 'scene_count': 1})
    project['workspace'] = 'engine_command'
    service.store.save(project, 'engine_command_created')
    def worker(job):
        cancel = service.cancel_events[job['id']]
        if cancel.is_set() or service.closing.is_set():
            service.finish(job, 'cancelled', 'Команда отменена до выполнения.')
            return
        others = {key: value for key, value in service.jobs.items() if key != job['id']}
        if action == 'gpu_settings':
            result = accepted
            while getattr(service.engine, 'switching', False) and not cancel.is_set() and not service.closing.is_set():
                cursor = service.events.sequence
                if getattr(service.engine, 'switching', False) and not cancel.is_set() and not service.closing.is_set():
                    service.events.read(cursor, timeout=None)
            if cancel.is_set() or service.closing.is_set():
                return
            if service.engine.startup_error:
                raise StudioError(service.engine.startup_error,409)
            service.ensure_engine(job)
            result['renderer_restart'] = service.engine.status(True)
        elif action == 'engine_start':
            service.ensure_engine(job)
            result = service.engine.status(True)
        elif action == 'engine_stop':
            from .memory_release import release
            result = release(service,job,'video')
            if result.get('status') != 'unloaded':
                raise StudioError('Остановка движка ещё не подтверждена.',409,renderer=result)
            result['status']='offline'
        else:
            from .memory_release import release
            result = release(service, job, (patch or {}).get('scope','all'))
            if result.get('status') != 'unloaded':
                raise StudioError('Выгрузка ещё не подтверждена.',409,renderer=result)
        from .engine_identity import ready_message, recorded_engine
        ready = result.get('renderer_restart', result) if action in ('gpu_settings','engine_start') else None
        if ready is not None and ready.get('status') != 'ready':
            raise StudioError('Движок больше не подтверждает готовность. Проверьте состояние и повторите запрос.',409,renderer=ready)
        message = ready_message(ready) if ready is not None else titles[action] + ' завершена.'
        if ready is not None and ready.get('actual_engine'):
            ready['actual_engine'] = recorded_engine(ready['actual_engine'])
        job['command_result'] = result
        job.update(stage=titles[action] + ' · готово', progress=1, progress_updated_at=now())
        with service.store.lock:
            current = service.store.get(project['id'])
            current['status'] = 'ready'
            service.store.save(current, 'ready')
        service.finish(job, 'completed', message)
    return service.launch(project, 'prepare', worker, extra={'engine_command': True, 'command': action, 'scope':(patch or {}).get('scope','all'), 'stage': titles[action]})
