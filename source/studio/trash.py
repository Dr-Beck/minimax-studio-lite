"""Explicit permanent removal of the trash snapshot confirmed by the user."""
import shutil
from pathlib import Path

from .storage import StudioError, identifier


def dependent_project(store, pid, folder, service=None):
    """A linked clip may use media from any project, not only clip branches."""
    for row in store.list() + store.list(trashed=True):
        if row['id']==pid:continue
        project=store.get(row['id'])
        clip=project.get('clip_editor',{})
        if project.get('clip_extension_parent',{}).get('project_id')==pid and service is not None:
            jobs=[j for j in service.jobs.values() if j.get('project_id')==project['id']]
            if project.get('clip_extension_preparation')=='copying' or project.get('active_job_id') or any(j.get('status') in ('queued','running','cancelling') or
                    j.get('status') in ('interrupted','failed','cancelled') and
                    (j.get('submitted') or getattr(service,'sample_recovery_available',lambda _:False)(j)) for j in jobs):
                return project
        if clip.get('parent',{}).get('project_id')==pid:return project
        source=clip.get('source',{})
        if source.get('storage_mode')=='linked' and source.get('external_path'):
            try:
                if Path(source['external_path']).resolve().is_relative_to(folder.resolve()):return project
            except (OSError, ValueError):
                raise StudioError('Не удалось проверить связь с исходным видео. Проект сохранён.',409) from None
    return None


def raw_queue_uses_folder(service, folder, pid=None):
    engine=getattr(service,'engine',None)
    if engine is None:return False
    state=engine.status()
    if state.get('status')!='ready':return False
    queue=engine.call('/queue',timeout=3)
    if not isinstance(queue,dict) or not isinstance(queue.get('queue_running'),list) or not isinstance(queue.get('queue_pending'),list):
        raise StudioError('Не удалось подтвердить очередь движка. Проект сохранён.',409)
    from .deletion_guard import graph_uses
    return any(graph_uses(item,pid,folder,service.store.root) for item in queue.get('queue_running',[])+queue.get('queue_pending',[]))



def delete(service, entry):
    store = service.store
    pid = identifier(entry.get('id'))
    with store.lock:
        project = store.get(pid)
        if not project.get('trashed_at'):
            raise StudioError('Проект уже восстановлен. Файлы сохранены.', 409)
        if type(entry.get('revision')) is not int or entry['revision'] != project['revision']:
            raise StudioError('Проект изменился. Обновите корзину.', 409)
        jobs = [j for j in service.jobs.values() if j.get('project_id') == pid]
        if project.get('active_job_id') or any(j.get('status') in ('queued', 'running', 'cancelling')
                or j.get('status') == 'interrupted' and j.get('submitted') for j in jobs):
            raise StudioError('У проекта есть незавершённое задание. Сначала остановите его.', 409)
        directory = store.project_dir(pid)
        if raw_queue_uses_folder(service,directory,pid):
            raise StudioError('Файлы проекта используются заданием движка. Дождитесь завершения.',409)
        dependent=dependent_project(store,pid,directory,service)
        if dependent:
            raise StudioError('Видео этого проекта используется в проекте «'+str(dependent.get('title',''))+'». Сначала сохраните или переподключите исходник зависимого проекта.',409)
        from .project_recovery_cleanup import cleanup
        cleanup(service, pid)
        from .character_library import NAME
        if directory.resolve().parent not in (store.projects.resolve(), store.named_projects.resolve(), store.legacy_named_projects.resolve(), (store.root / NAME).resolve()):
            raise StudioError('Папка выходит за пределы проектов.', 403)
        for path in [directory, *directory.parents, *directory.rglob('*')]:
            if path == store.root.parent:
                continue
            if path.is_symlink() or getattr(path, 'is_junction', lambda: False)():
                raise StudioError('В папке проекта есть ссылка. Файлы сохранены.', 409)
        if project.get('workspace') == 'clip_edit':
            return service.clip_editor.delete(pid, {'revision': project['revision'], 'confirm_title': project['title']})
        from .deletion_guard import project_deletion_lease
        from .deferred_deletion import DeletionBusy, schedule, location
        try:
            with project_deletion_lease(service,pid,directory):
                if project.get('refmod'):
                    from .refmod_management import manage
                    manage(service, pid, 'delete', {'revision': project['revision'], 'confirmed': True})
                else:
                    shutil.rmtree(directory)
        except DeletionBusy:
            return schedule(service,project,directory)
        location(store.root,pid).unlink(missing_ok=True)
        for job in jobs:
            (store.data / 'jobs' / (identifier(job['id']) + '.json')).unlink(missing_ok=True)
            service.jobs.pop(job['id'], None)
            service.cancel_events.pop(job['id'], None)
        return {'deleted': True}


def empty(service, payload):
    entries = payload.get('projects')
    if payload.get('confirmed') is not True or not isinstance(entries, list) or any(not isinstance(e, dict) for e in entries):
        raise StudioError('Подтвердите удаление выбранных элементов корзины.')
    deleted, deferred, remaining = [], [], entries
    # A dependent trashed branch/character may become removable after its user.
    while remaining:
        failed = []
        for entry in remaining:
            try:
                result=delete(service, entry)
                (deferred if result.get('deferred') else deleted).append(entry['id'])
            except (StudioError, OSError, ValueError, TypeError) as exc:
                failed.append((entry, str(exc)))
        if len(failed) == len(remaining):
            break
        remaining = [entry for entry, _ in failed]
    return {'deleted': deleted, 'deferred':deferred, 'errors': [{'id': e.get('id'), 'message': msg} for e, msg in failed] if entries else []}
