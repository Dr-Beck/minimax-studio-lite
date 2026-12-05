"""Safely retire project-owned raw-recovery payloads after trashing a project."""
import hashlib
import logging
import os
import re
import uuid
from contextlib import contextmanager

from .storage import StudioError, atomic_json, read_json

PAYLOAD = re.compile(r'(?:[0-9a-f]{64}(?:\.partial)?|sampler-[0-9a-f]{64}(?:-[0-9a-f]{32})?)\.safetensors\Z')
WRITERS = {'StudioSaveTake', 'StudioSaveAudio', 'StudioFaceSave', 'StudioCreateRefMod'}
ACTIVE = {'queued', 'running', 'cancelling'}


def plain(path):
    st = path.lstat()
    return not path.is_symlink() and not (getattr(st, 'st_file_attributes', 0) & 0x400)


def sources(value):
    found = set()
    if isinstance(value, dict):
        for key, item in value.items():
            if key in ('source_prompt_id', 'partial_recovery_source') and isinstance(item, str):
                found.add(item)
            found.update(sources(item))
    elif isinstance(value, (list, tuple)):
        for item in value:
            found.update(sources(item))
    return found


def owners(graph):
    if not isinstance(graph, dict):
        return set()
    return {row['inputs']['project_id'] for row in graph.values()
            if isinstance(row, dict) and row.get('class_type') in WRITERS
            and isinstance(row.get('inputs'), dict)
            and isinstance(row['inputs'].get('project_id'), str)}


def take_references(value):
    found = set()
    if isinstance(value, dict):
        pid = value.get('project_id')
        if isinstance(pid, str):
            for key in ('take_id', 'source_take_id', 'previous_take_id'):
                take = value.get(key)
                if isinstance(take, str):
                    found.add((pid, take))
        for item in value.values():
            found.update(take_references(item))
    elif isinstance(value, (list, tuple)):
        for item in value:
            found.update(take_references(item))
    return found


@contextmanager
def admission_guard(service, pid):
    # The engine checks these markers while holding its queue mutex. A queue
    # snapshot after publishing the marker sees all previously admitted work.
    from .deletion_guard import lease_dir
    path = lease_dir(service.store.root) / ('recovery-' + uuid.uuid4().hex + '.json')
    atomic_json(path, {'owner_pid': os.getpid(), 'project_id': pid})
    try:
        yield
    finally:
        path.unlink(missing_ok=True)


def cleanup(service, pid):
    with service.store.lock:
        try:
            if not service.store.get(pid).get('trashed_at'):
                return True
        except StudioError:
            return False
        return _cleanup(service, pid)


def _cleanup(service, pid, selected=None, excluded_job=None):
    """Best effort: keep receipts, uncertain sources and files in active use."""
    from .deferred_deletion import _confirmed_stopped
    from .recovery_lease import source_lease
    root = service.store.root
    base = root / 'runtime' / 'raw-recovery'
    try:
        (root/'runtime').mkdir(exist_ok=True)
        if not plain(root) or not plain(root/'runtime'):
            return False
        base.mkdir(exist_ok=True)
        if any(not plain(path) for path in (root, root/'runtime', base)):
            return False
        with admission_guard(service, pid):
            engine = getattr(service, 'engine', None)
            rows = []
            state = engine.status(fresh=True) if engine is not None else None
            if engine is not None and isinstance(state, dict) and state.get('status') in ('ready', 'configuration_changed'):
                queue = engine.call('/queue', timeout=3)
                if not isinstance(queue, dict) or any(not isinstance(queue.get(k), list) for k in ('queue_running', 'queue_pending')):
                    return False
                rows = queue['queue_running'] + queue['queue_pending']
                if any(not isinstance(row, (list, tuple)) or len(row) < 3 or not isinstance(row[1], str) or not isinstance(row[2], dict) for row in rows):
                    return False
            elif engine is not None and (not isinstance(state, dict) or not _confirmed_stopped(service, engine, state)):
                return False
            blocked = {row[1] for row in rows}
            busy_takes = set()
            for row in rows:
                blocked.update(sources(row[2]))
                busy_takes.update(take_references(row[2]))
            jobs = list(service.jobs.values())
            for job in jobs:
                if job is excluded_job:
                    continue
                if job.get('project_id') != pid or job.get('status') in ACTIVE:
                    blocked.update(sources(job))
                    if isinstance(job.get('prompt_id'), str):
                        blocked.add(job['prompt_id'])
            owned = {job.get(key) for job in jobs if job.get('project_id') == pid
                     for key in ('prompt_id', 'partial_recovery_source') if isinstance(job.get(key), str)}
            receipts = []
            for path in base.iterdir():
                if not plain(path) or not path.is_dir():
                    continue
                workflow = path / 'workflow.json'
                if not workflow.is_file() or not plain(workflow):
                    continue
                receipt = read_json(workflow, {})
                if not isinstance(receipt, dict):
                    continue
                prompt = receipt.get('prompt_id')
                if isinstance(prompt, str) and path.name == hashlib.sha256(prompt.encode()).hexdigest():
                    receipts.append((path, prompt, receipt.get('prompt')))
            for _, _, graph in receipts:
                if owners(graph) != {pid}:
                    blocked.update(sources(graph))
            deferred = False
            for path, prompt, graph in receipts:
                if selected is not None and prompt != selected:
                    continue
                owner = owners(graph)
                if not (owner == {pid} or not owner and prompt in owned):
                    if selected is not None:
                        deferred = True
                    continue
                if prompt in blocked:
                    deferred = True
                    continue
                try:
                    with source_lease(root, prompt):
                        for child in path.iterdir():
                            if PAYLOAD.fullmatch(child.name) and plain(child) and child.is_file():
                                child.unlink()
                except (OSError, StudioError):
                    deferred = True
            # Checkpoints in takes are separate from raw-recovery. Only exact
            # managed job destinations and recovery-only filenames are touched.
            for job in jobs:
                if job.get('project_id') != pid or job.get('status') not in ('failed', 'cancelled', 'interrupted'):
                    continue
                prompt = job.get('partial_recovery_source') or job.get('prompt_id')
                if selected is not None and (job is not excluded_job or prompt != selected):
                    continue
                take = job.get('take_id')
                if not isinstance(prompt, str) or not isinstance(take, str):
                    continue
                if prompt in blocked or (pid, take) in busy_takes or any(other is not job and other.get('project_id') == pid and other.get('take_id') == take and other.get('status') in ACTIVE for other in jobs):
                    deferred = True
                    continue
                try:
                    from .storage import identifier
                    identifier(take)
                    project = service.store.project_dir(pid)
                    take_dir = project/'takes'/take
                    if not take_dir.exists():
                        continue
                    relative = take_dir.absolute().relative_to(root.absolute())
                    paths = [root.joinpath(*relative.parts[:i]) for i in range(1, len(relative.parts)+1)]
                    if not take_dir.resolve().is_relative_to(root.resolve()) or any(not plain(p) for p in paths):
                        deferred = True
                        continue
                    with source_lease(root, prompt):
                        for name in ('sample-recovery.safetensors', 'sample-recovery.partial.safetensors'):
                            file = take_dir/name
                            if file.exists():
                                if not plain(file) or not file.is_file():
                                    deferred = True
                                else:
                                    file.unlink()
                except (OSError, ValueError, StudioError):
                    deferred = True
            return not deferred
    except (OSError, ValueError, TypeError, StudioError):
        logging.exception('Project recovery cleanup deferred for %s', pid)
        return False


def discard_recovery(service, job_id):
    with service.store.lock:
        job = service.jobs.get(job_id)
        if not job:
            raise StudioError('Задание не найдено.', 404)
        if job.get('status') not in ('failed', 'cancelled', 'interrupted'):
            raise StudioError('Сначала дождитесь завершения или остановки задания.', 409)
        prompt = job.get('partial_recovery_source') or job.get('prompt_id')
        if not isinstance(prompt, str) or not prompt:
            return {'discarded': True}
        done = _cleanup(service, job['project_id'], prompt, job)
        job['discard_recovery_pending'] = not done
        if hasattr(service, 'persist_job'):
            service.persist_job(job)
        return {'discarded': done, **({} if done else {'deferred': True})}


def set_trashed(service, pid, revision, trashed):
    with service.store.lock:
        result = service.store.set_trashed(pid, revision, trashed)
        pending = getattr(service, 'recovery_cleanup_pending', None)
        if trashed:
            if not cleanup(service, pid) and pending is not None:
                pending.add(pid)
        elif pending is not None:
            pending.discard(pid)
    return result


def retry_trashed(service):
    # Existing trashed projects are also retried on service startup, including
    # after a crash between recording the trash operation and cleanup.
    try:
        with service.store.lock:
            service.recovery_cleanup_pending.update(row['id'] for row in service.store.list(trashed=True))
    except Exception:
        logging.exception('Could not list projects for recovery cleanup')
    while not service.closing.wait(15):
        try:
            with service.store.lock:
                for pid in list(service.recovery_cleanup_pending):
                    if cleanup(service, pid):
                        service.recovery_cleanup_pending.discard(pid)
                for job in list(service.jobs.values()):
                    if job.get('discard_recovery_pending'):
                        discard_recovery(service, job['id'])
        except Exception:
            logging.exception('Could not retry project recovery cleanup')
