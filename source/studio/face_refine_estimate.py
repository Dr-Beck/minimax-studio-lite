"""Read only measured, successful local FaceRefine receipts for a preview."""
import math
import statistics
import time
from pathlib import Path
from .storage import StudioError, read_json


def _samples(service):
    cached = getattr(service, '_face_refine_estimate_cache', None)
    if cached and time.monotonic() - cached[0] < 10:
        return cached[1]
    store = service.store
    root = Path(store.root)
    bases = (getattr(store, 'named_projects', root/'Output'),
             getattr(store, 'legacy_named_projects', root/'Проекты'),
             getattr(store, 'projects', root/'data'/'projects'))
    samples = []
    for base in bases:
        for path in Path(base).glob('*/takes/*/face-refine.json'):
            try:
                # Do not follow project-directory links into unrelated trees.
                folder = path.parents[2]
                if folder.is_symlink() or getattr(folder, 'is_junction', lambda: False)():
                    continue
                receipt = read_json(path, {})
                if receipt.get('status') == 'completed' and isinstance(receipt.get('timing_sample'), dict):
                    samples.append(receipt['timing_sample'])
            except (StudioError, OSError, ValueError, UnicodeError, AttributeError):
                continue
    service._face_refine_estimate_cache = (time.monotonic(), samples)
    return samples


def estimate(service, project, scene, timing):
    unavailable = {'status': 'unavailable', 'seconds': None, 'samples': 0,
                   'message': 'Нет подтверждённых замеров FaceRefine для этого GPU, размера и числа кадров.'}
    if scene.get('face_refine') is not True:
        return {'status': 'disabled' if scene.get('face_refine') is False else 'unknown',
                'seconds': None, 'samples': 0, 'message': 'Проход выключен или его настройка неизвестна.'}
    from .resolution import project_dimensions
    try:
        width, height = project_dimensions(project)
        frames = timing['delivered_frames']
        selection = service.settings.get().get('gpu_execution') or {}
        gpu = selection.get('primary_uuid')
        if not gpu:
            observed = getattr(service.engine, '_status', None) or {}
            actual = observed.get('actual_engine') or {}
            if observed.get('status') == 'ready' and actual.get('live') and actual.get('verified'):
                gpu = (actual.get('primary') or {}).get('uuid')
        if not gpu or type(frames) is not int:
            return unavailable
    except (StudioError, KeyError, TypeError, ValueError):
        return unavailable
    values = []
    # Existing receipts only; no media inspection, GPU queries or writes.
    for measured in _samples(service):
        seconds = measured.get('seconds')
        if (measured.get('gpu_uuid') == gpu and measured.get('width') == width
                and measured.get('height') == height and measured.get('frames') == frames
                and type(seconds) in (int, float) and math.isfinite(seconds) and seconds > 0):
            values.append(seconds)
    if not values:
        return unavailable
    return {'status': 'estimated', 'seconds': round(statistics.median(values), 1), 'samples': len(values),
            'min_seconds': round(min(values), 1), 'max_seconds': round(max(values), 1),
            'message': 'Медиана успешных локальных проходов; время зависит от сцены и загрузки GPU.'}
