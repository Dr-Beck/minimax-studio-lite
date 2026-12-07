"""Planned video controls for an informed user choice, never a launch gate."""
from pathlib import Path
from .storage import StudioError

INSTRUCTION = ('Before the first video, show the applied megapixels, steps and aspect ratio for all differing scene profiles. '
               'Ask one concise question for whichever of these three the user has not already specified or agreed; '
               'offer 9:16 for Shorts and source aspect when appropriate. Wait for the answer, then apply and verify it. '
               'Suggest at least 0.6 MP: 0.6 MP with 4 steps is a draft; for higher quality suggest 8 steps, for example 1 MP and 8 steps. Quality is not guaranteed. Respect a different explicit user choice, including less than 0.6 MP. A model preset is not user consent. '
               'Do not ask again for unchanged agreed settings. This is guidance, not a server-side launch restriction.')


def review(service, project):
    from .generation_options import profile_key, scene_profile
    from .h3_models import effective_model
    from .resolution import project_dimensions
    settings = service.settings.get()
    comfy = (Path(service.store.root) / settings['comfy_path']).resolve()
    models, scenes = {}, []
    try:
        width, height = project_dimensions(project)
    except (StudioError, KeyError, TypeError, ValueError):
        width = height = None
    for index, scene in enumerate(project.get('scenes', [])):
        mode = 'ref2va' if profile_key(scene) in ('standard', 'keyframes_ref', 'bookend_ref') else 'fl2va'
        if mode not in models:
            try:
                models[mode] = effective_model(comfy, settings, mode, studio_root=service.store.root)
            except (StudioError, OSError, ValueError):
                models[mode] = settings.get('h3_' + mode + '_model')
        row = {'scene_index': index, 'resolution_mp': project.get('resolution_mp', .6),
               'aspect_ratio': project.get('aspect_ratio'), 'width': width, 'height': height}
        try:
            profile = scene_profile(scene, model=models[mode], settings=settings)
            row.update(steps=profile.get('steps'), profile_id=profile.get('id'), profile=profile)
        except (StudioError, ValueError, TypeError, KeyError) as exc:
            row.update(steps=None, profile_id=None, profile=None, profile_error=str(exc))
        scenes.append(row)
    return {'instruction': INSTRUCTION, 'scenes': scenes,
            'note': 'Planned settings; actual preflight/take configuration can differ, especially for continuation and special pipelines.'}
