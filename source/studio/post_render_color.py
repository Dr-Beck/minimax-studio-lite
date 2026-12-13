"""Apply C-CORRECT to a newly rendered take before it is published."""
from .storage import StudioError, identifier


def correct_take(service, job, request, *, cancelled=None, direct_edit=False):
    config = request.get('config') or {}
    spec = config.get('render_spec') or {}
    # The editor owns its spatial/source-aware correction when assembling a
    # replacement; applying a global pass here would alter protected pixels.
    if config.get('clip_replacement') or (spec.get('generation_mode') == 'edit' and (not direct_edit or spec.get('edit_region'))):
        return None
    folder = service.store.project_dir(job['project_id'])
    output = folder / 'takes' / identifier(job['take_id']) / 'video.mp4'
    if not output.is_file():
        return None  # The existing missing-output validation reports this.
    parent = (None if spec.get('generation_mode') in ('intro', 'outro') else
              config.get('boundary_parent_take_id') or config.get('previous_take_id') or spec.get('parent_take_id'))
    reference = None
    if parent and parent != job['take_id']:
        try:
            parent_folder = folder / 'takes' / identifier(parent)
            project = service.store.get(job['project_id'])
            take = next((t for scene in project.get('scenes', []) for t in scene.get('takes', [])
                         if t.get('id') == parent), {})
            candidate = parent_folder / ('composite.mp4' if take.get('composite') else 'video.mp4')
            if candidate.is_file():
                reference = candidate
        except StudioError:
            pass
    from .auto_color import correct_video
    return correct_video(output, reference=reference, cancelled=cancelled)
