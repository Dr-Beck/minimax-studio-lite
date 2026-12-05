"""Internal ownership context. Never set from HTTP payloads or model output."""
from contextvars import ContextVar

current = ContextVar('studio_director_job', default=None)
writer_authorized = ContextVar('studio_director_writer_authorized', default=False)


def busy(project):
    return bool(project.get('active_job_id') and project['active_job_id'] != current.get())
