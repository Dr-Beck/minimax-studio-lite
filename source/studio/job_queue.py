"""Durable receipts are accepted first; workers serialize only owned GPU work."""
import threading

from .storage import now


def wait_turn(service, job):
    from .service import ACTIVE, uses_gpu
    if job.get('command') in ('gpu_settings', 'engine_unload', 'engine_stop'):
        return
    if job.get('command') == 'engine_start':
        # Confirming an already running owned renderer does not occupy GPU.
        state=service.engine.status(True)
        if state.get('status') == 'ready' and state.get('owned'):
            return
    cancel = service.cancel_events[job['id']]
    reconcile(service)
    while not cancel.is_set() and not service.closing.is_set():
        cursor = service.events.sequence
        with service.store.lock:
            parent = job.get('director_parent')
            predecessors = []
            for candidate in service.jobs.values():
                if candidate['id'] == job['id']:
                    break
                if candidate.get('status') in ACTIVE and candidate['id'] != parent and (uses_gpu(job) and uses_gpu(candidate) or candidate.get('project_id')==job.get('project_id')):
                    # Child jobs run inside the batch's reserved slot.
                    if parent and candidate.get('director_parent') != parent and candidate.get('status') == 'queued':
                        continue
                    predecessors.append(candidate)
            switching = getattr(service.engine, 'switching', False) is True
            stopping = uses_gpu(job) and getattr(service, 'force_stop_token', None) is not None
            if not predecessors and not switching and not stopping:
                return
            message = ('В очереди · останавливается прежнее задание' if stopping else
                       'В очереди · запускается выбранный GPU' if switching else 'В очереди · выполняется предыдущее задание')
            if job.get('message') != message:
                job.update(status='queued', message=message, stage=message, progress_updated_at=now())
                service.persist_job(job)
        service.events.read(cursor, timeout=None)
        reconcile(service)


def reconcile(service):
    """Old interrupted receipts do not own a worker or reserve the next render."""
    candidates = [j for j in list(service.jobs.values()) if j.get('owned') and (
        j.get('status') == 'interrupted' or j.get('status') in ('running', 'cancelling', 'queued') and
        (j['id'] not in service.workers or service.workers[j['id']].ident is not None and
        not service.workers[j['id']].is_alive()))]
    for job in candidates:
        service.cancel(job['id'])
