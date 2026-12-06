"""Offer unfinished setup once per running Studio, across all its pages."""
from .build_metadata import metadata


def should_show(service):
    with service.store.lock:
        _, build = metadata(service.store.root)
        if build.get('edition') != 'lite':
            return False
        if getattr(service, '_setup_shown', False):
            return False
        if any(job.get('status') in ('queued', 'running', 'cancelling') for job in service.jobs.values()):
            return False
        return True


def mark_shown(service):
    with service.store.lock:
        service._setup_shown = True
