"""Cache observation of a strict reference without changing its source media."""
import copy
import threading

from .storage import atomic_json, read_json

_lock = threading.Lock()


def capability_key():
    try:
        from .motion_anchors import capability_key as key
        return str(key())
    except Exception:
        return 'analyzer_unavailable'


def observe(path):
    """Failure is reported as unavailable; it must not block normal rendering."""
    try:
        from .motion_anchors import analyze
        result = analyze(path)
        if not isinstance(result, dict):
            raise ValueError('invalid result')
        return result
    except Exception as exc:
        return {'status': 'unavailable', 'reason': type(exc).__name__}


def with_legacy_analysis(store, project, index, *, allow_analyze=False):
    """Populate a copy for immutable old references; analyze each asset at most once."""
    if store is None or not 0 <= index < len(project.get('scenes', [])):
        return project
    scene = project['scenes'][index]
    refs = [a for a in project.get('references', []) if a.get('kind') == 'video'
            and (a.get('video_reference') or {}).get('strict_motion') is True
            and ((a.get('video_reference') or {}).get('motion_analysis') or {}).get('status') != 'ok'
            and (not a.get('motion_scene_id') or a['motion_scene_id'] == scene.get('id'))]
    if not refs:
        return project
    from .media_inputs import asset_path
    from .storage import identifier
    updated = copy.deepcopy(project)
    targets = {a['id']: a for a in updated['references']}
    for asset in refs:
        cache = store.project_dir(project['id']) / 'assets' / (identifier(asset['id']) + '-motion-analysis.json')
        with _lock:
            try:
                result = read_json(cache) or (asset.get('video_reference') or {}).get('motion_analysis')
            except (OSError, ValueError):
                result = (asset.get('video_reference') or {}).get('motion_analysis')
            valid = isinstance(result, dict) and (result.get('status') == 'ok' or result.get('_capability_key') == capability_key())
            if not valid and allow_analyze:
                try:
                    result = observe(asset_path(store, project['id'], asset))
                    result['_capability_key'] = capability_key()
                    atomic_json(cache, result)
                except (OSError, ValueError):
                    result = {'status': 'unavailable', 'reason': 'cache_unavailable'}
        if isinstance(result, dict):
            targets[asset['id']]['video_reference']['motion_analysis'] = result
    return updated
