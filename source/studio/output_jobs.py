"""Publish already completed media without holding the project lock or rerendering."""
import threading
import time

from . import results
from .storage import StudioError, identifier


def publish(service, job, *, take_id=None, export_id=None, clip=False):
    closing = getattr(service, 'closing', threading.Event())
    cancelled = lambda: closing.is_set() or service.cancel_events[job['id']].is_set()
    last_update = 0

    def progress(copied, total):
        nonlocal last_update
        current = time.monotonic()
        if current - last_update < .25 and copied < total:
            return
        with service.store.lock:
            job.update(progress=copied / total if total else None)
            service.persist_job(job)
        last_update = current

    with service.store.lock:
        job.update(stage='Сохранение видео', message='Проверяем сохранённый файл видео',
                   progress=0, step=None, steps=None, node_id=None, node_title=None,
                   save_warning='Не удалось проверить сохранённый файл видео; повторите проверку.')
        service.persist_job(job)
    try:
        publisher = results.publish_export if export_id else results.publish_clip if clip else results.publish_take
        path = publisher(service.store, job['project_id'], export_id or take_id,
                         cancelled=cancelled, progress=progress)
        info = {'saved_path': str(path)}
        if clip and not path.resolve().is_relative_to(service.store.project_dir(job['project_id']).resolve()):
            info['saved_location'] = 'source_directory'
    except (OSError, StudioError) as error:
        info = {'save_warning': f'Не удалось проверить файл видео: {error}. '
                                'Повторите проверку — новая генерация не нужна.'}
    with service.store.lock:
        job.pop('save_warning', None)
        if info.get('save_warning'):
            job['save_warning'] = info['save_warning']
        service.persist_job(job)
    return info


def retry(service, job_id):
    from .service import ACTIVE
    with service.store.lock:
        previous = service.jobs.get(identifier(job_id))
        if not previous or not previous.get('owned') or not previous.get('save_warning'):
            raise StudioError('Нет готового видео, которому нужно повторить сохранение.', 404)
        if previous['status'] in ACTIVE:
            raise StudioError('Сохранение ещё выполняется.', 409)
        source = service.jobs.get(previous.get('source_job_id', previous['id']))
        if not source or source['kind'] not in ('render', 'export'):
            raise StudioError('Задание готового видео не найдено.', 404)
        project = service.store.get(source['project_id'])
        if project.get('trashed_at') or project.get('active_job_id'):
            raise StudioError('Восстановите проект из корзины или дождитесь текущего задания.', 409)
        record(project, source)  # Only registered, completed artifacts are eligible.
        return service.launch(project, 'publish', lambda job: worker(service, job), extra={
            'source_job_id': source['id'], 'project_status_before': project['status'],
            'save_warning': previous['save_warning']})


def record(project, source):
    if source['kind'] == 'export':
        item = next((e for e in project['exports'] if e['id'] == source.get('export_id')), None)
    else:
        take = next((t for scene in project['scenes'] for t in scene['takes']
                     if t['id'] == source.get('take_id') and t['status'] == 'completed'), None)
        item = take.get('clip_result', take) if take else None
    if item is None:
        raise StudioError('Готовое видео не найдено в проекте.', 404)
    return item


def worker(service, job):
    source = service.jobs[job['source_job_id']]
    with service.store.lock:
        record(service.store.get(job['project_id']), source)
        clip = False
        project = service.store.get(job['project_id'])
        if source['kind'] == 'render':
            clip = any(t.get('clip_result') for s in project['scenes'] for t in s['takes']
                       if t['id'] == source.get('take_id'))
    info = publish(service, job, take_id=source.get('take_id'), export_id=source.get('export_id'), clip=clip)
    with service.store.lock:
        project = service.store.get(job['project_id'])
        item = record(project, source)
        item.pop('save_warning', None)
        item.update(info)
        if not info.get('save_warning'):
            for related in service.jobs.values():
                if related['id'] == source['id'] or related.get('source_job_id') == source['id']:
                    related.pop('save_warning', None)
                    if related['status'] not in ('queued', 'running', 'cancelling'):
                        related['message'] = 'Видео сохранено в папке проекта.'
                    service.persist_job(related)
        service.store.save(project, 'output_saved')
        service.finish(job, 'completed', 'Видео сохранено в папке проекта.')
