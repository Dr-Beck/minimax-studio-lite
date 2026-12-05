"""Prepare official VAE files required by a running job, without replacing files."""
from pathlib import Path
import threading
import time

from .storage import StudioError
from .discovery import find_model
from . import model_downloads as downloads

_locks_guard = threading.Lock()
_locks = {}
_active = {}


def target_lock(target):
    with _locks_guard:
        return _locks.setdefault(str(Path(target).resolve()).casefold(), threading.Lock())


class _Cancel:
    def __init__(self, service, job):
        self.service, self.event = service, service.cancel_events[job['id']]
    def is_set(self):
        return self.event.is_set() or self.service.closing.is_set()
    def wait(self, timeout):
        return self.event.wait(timeout) or self.service.closing.is_set()


def ensure_names(service, job, names):
    names = [name for name in names if name]
    if not names:
        return
    settings = service.settings.get()
    comfy = (service.store.root / settings['comfy_path']).resolve()
    cancel = _Cancel(service, job)
    old = {k: job.get(k) for k in ('stage', 'progress', 'message')}
    touched = False
    last_update = [0.0]
    def publish(data, force=False):
        nonlocal touched
        touched = True
        job.update(stage='download_vae', progress=data['bytes_downloaded'] / data['bytes_total'] if data['bytes_total'] else None, download_vae=dict(data), message='Ждём соединения для скачивания VAE' if data.get('stage') == 'waiting_connection' else 'Скачиваем необходимый VAE')
        current = time.monotonic()
        if force or current - last_update[0] >= .3:
            service.persist_job(job)
            last_update[0] = current
    try:
        for name in dict.fromkeys(names):
            if not name or find_model(comfy, 'vae', name, studio_root=service.store.root):
                continue
            base = name.replace('\\', '/').split('/')[-1]
            row = next((r for r in downloads.full_catalog() if r[0] == 'vae' and r[1] == base), None)
            if not row:
                raise StudioError('Не найден выбранный VAE: ' + name + '. Установите нужный файл в models/vae.', 409)
            relative = Path(name.replace('\\', '/'))
            if relative.is_absolute() or any(p in ('.', '..') or ':' in p for p in relative.parts):
                raise StudioError('Недопустимый путь VAE.')
            target = comfy / 'models' / 'vae' / relative
            lock = target_lock(target)
            key = str(target.resolve()).casefold()
            while not lock.acquire(timeout=.2):
                with _locks_guard:
                    shared = dict(_active.get(key, {}))
                if shared: publish(shared)
                if cancel.is_set():
                    raise StudioError('Скачивание остановлено. Можно продолжить позже.')
            try:
                if find_model(comfy, 'vae', name, studio_root=service.store.root):
                    continue
                started, initial = time.monotonic(), [None]
                data = {'name': name, 'bytes_downloaded': 0, 'bytes_total': row[2], 'bytes_per_second': 0, 'stage': 'downloading'}
                def update(force=False):
                    with _locks_guard:
                        _active[key] = dict(data)
                    publish(data, force)
                def progress(done, total):
                    if initial[0] is None: initial[0] = done
                    elapsed = time.monotonic() - started
                    data.update(bytes_downloaded=done, bytes_total=total,
                                bytes_per_second=max(0, done - initial[0]) / elapsed if elapsed > .1 and done < total and not cancel.is_set() else 0,
                                stage='verifying' if done == total else 'downloading')
                    update(done == total)
                def stage(value):
                    data['stage'] = value
                    data['bytes_per_second'] = 0
                    update(True)
                update(True)
                try:
                    downloads.download_parallel(row, target, cancel, progress, status=stage)
                finally:
                    with _locks_guard:
                        _active.pop(key, None)
            finally:
                lock.release()
    finally:
        if touched:
            job.pop('download_vae', None)
            for key, value in old.items():
                if value is None: job.pop(key, None)
                else: job[key] = value
            service.persist_job(job)


def ensure_from_graph(service, job, graph):
    names = [node.get('inputs', {}).get('vae_name') for node in graph.values()
             if node.get('class_type') in ('VAELoader', 'StudioVAELoader')]
    ensure_names(service, job, names)


def ensure_for_project(service, job, project, index):
    import copy
    probe = copy.deepcopy(project)
    probe['_auto_download_vae'] = True
    graph, _ = service.engine.graph(probe, index, 'vae-prepare')
    ensure_from_graph(service, job, graph)


def ensure_for_refmod(service, job):
    settings = service.settings.get()
    from .h3_models import default_vae
    comfy = (service.store.root / settings['comfy_path']).resolve()
    ensure_names(service, job, [settings.get('h3_video_vae') or default_vae(comfy, service.store.root)])


def ensure_for_face(service, job):
    from .h3_models import effective_model, default_vae
    from .generation_options import scene_profile
    settings = service.settings.get()
    comfy = (service.store.root / settings['comfy_path']).resolve()
    model = effective_model(comfy, settings, 'ref2va', studio_root=service.store.root)
    profile = scene_profile({}, model=model, settings=settings)
    video = profile['video_vae'] if profile.get('author_preset') else (settings.get('h3_video_vae') or default_vae(comfy, service.store.root))
    ensure_names(service, job, [video, profile['audio_vae']])
