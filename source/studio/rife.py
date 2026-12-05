"""Installed RIFE capability; no engine calls or model loading."""
from pathlib import Path
from .model_paths import resolve_model
from .storage import StudioError

# SHA256 of the installed, packaged RIFE weights (2026-09-12).
RIFE_MODEL = ('frame_interpolation', 'rife_v4.26.safetensors', 22674688,
              '151874592c877740e5db11522f4514df569eeafb0a0fcb2696f16e9e8d317c94')


def capability(root, settings):
    comfy = (Path(root) / settings.get('comfy_path', '')).resolve()
    try:
        found = resolve_model(comfy, RIFE_MODEL[0], RIFE_MODEL[1], studio_root=root)
        ready = bool(found and found[1].stat().st_size == RIFE_MODEL[2]
                     and (comfy / 'comfy_extras/nodes_frame_interpolation.py').is_file())
        return {'available': ready, 'model_name': found[0] if ready else None,
                'message': 'RIFE установлен.' if ready else 'Для RIFE нужен rife_v4.26.safetensors в models/frame_interpolation и узлы интерполяции выбранного ComfyUI. Пока доступно 24 fps.'}
    except (OSError, StudioError) as exc:
        return {'available': False, 'model_name': None, 'message': str(exc)}


def require(service):
    result = capability(service.store.root, service.settings.get())
    if not result['available']:
        raise StudioError(result['message'], 409)
    return result['model_name']
