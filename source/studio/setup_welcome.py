"""Remember the initial Lite welcome independently of the browser port."""
from .build_metadata import metadata
from .storage import atomic_json, read_json


def should_show(service):
    with service.store.lock:
        _, build = metadata(service.store.root)
        if build.get('edition') != 'lite':
            return False
        if read_json(service.store.data / 'setup-welcome.json', {}).get('parallel_shown'):
            return False
        if any(job.get('status') in ('queued', 'running', 'cancelling') for job in service.jobs.values()):
            return False
        return not (service.store.list() or service.store.list(trashed=True))


def mark_shown(service):
    with service.store.lock:
        atomic_json(service.store.data / 'setup-welcome.json', {'shown': True, 'parallel_shown': True})
