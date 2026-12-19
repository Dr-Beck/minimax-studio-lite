"""Client presence is separate from the Studio-to-sampler heartbeat."""
import shutil
import tempfile
import time
from pathlib import Path

from .storage import StudioError, identifier

TIMEOUT_SECONDS = 600


def _waiting(service, job):
    return (job and service.jobs.get(job['id']) is job and job.get('owned')
            and job.get('status') == 'running' and job.get('preview_token')
            and job.get('preview', {}).get('state') == 'ready'
            and not job.get('preview_cancel_requested'))


def discard(service, job):
    getattr(service, '_preview_deadlines', {}).pop(job.get('preview_token'), None)


def keepalive(service, job_id):
    with service.store.lock:
        job = service.jobs.get(job_id)
        if not _waiting(service, job):
            raise StudioError('Превью не ожидает решения.', 409)
        from .render_preview import _folder
        token = job['preview_token']
        if (_folder(service, token) / 'decision.json').exists():
            raise StudioError('Решение по превью уже принято.', 409)
        service.__dict__.setdefault('_preview_deadlines', {})[token] = time.monotonic() + TIMEOUT_SECONDS
        return {'state': 'ready', 'timeout_seconds': TIMEOUT_SECONDS}


def _save_draft(service, job, source):
    if not job.get('take_id'):
        return False
    temp = None
    try:
        folder = service.store.project_dir(job['project_id']) / 'takes' / identifier(job['take_id'])
        if not (folder / 'request.json').is_file():
            return False
        path = folder / 'preview.mp4'
        if path.exists():
            return False
        with source.open('rb') as src, tempfile.NamedTemporaryFile(dir=folder, delete=False) as dst:
            temp = Path(dst.name)
            shutil.copyfileobj(src, dst)
        temp.rename(path)
        return True
    except (OSError, StudioError):
        return False
    finally:
        if temp:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass


def check_presence(service, job):
    """Run on each monitor beat, even if the engine HTTP loop is busy."""
    from .render_preview import _folder, decide
    with service.store.lock:
        if not _waiting(service, job):
            return
        token = job['preview_token']
        deadlines = service.__dict__.setdefault('_preview_deadlines', {})
        now = time.monotonic()
        if now < deadlines.setdefault(token, now + TIMEOUT_SECONDS):
            return
        folder = _folder(service, token)
        if (folder / 'decision.json').exists():
            return
        preview = job['preview']
        if not preview.get('draft_saved'):
            preview['draft_saved'] = _save_draft(service, job, folder / 'preview.mp4')
        preview['expired'] = True
        try:
            decide(service, job['id'], 'cancel')
        except (OSError, StudioError, ValueError):
            # Keep beating and retry an unwritten decision on the next tick.
            if preview.get('state') == 'ready':
                preview.pop('expired', None)
