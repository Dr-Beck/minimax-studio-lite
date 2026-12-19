"""Small, transport-independent agent receipts and non-destructive waits."""
import math
import time
from urllib.parse import urlencode

from .storage import StudioError

TERMINAL = frozenset(('completed', 'failed', 'cancelled', 'interrupted'))


def _review(value):
    if not isinstance(value, dict):
        return value
    result = {k: value[k] for k in ('instruction', 'note', 'scene_index', 'resolution_mp', 'aspect_ratio', 'width', 'height', 'steps', 'profile_id', 'profile_error') if k in value}
    if isinstance(value.get('scenes'), list):
        fields = ('scene_index', 'aspect_ratio', 'resolution_mp', 'width', 'height', 'steps', 'profile_id', 'profile_error', 'model', 'status')
        result['scenes'] = [{k: row[k] for k in fields if k in row} for row in value['scenes'] if isinstance(row, dict)]
    return result


def compact(kind, value, action=None):
    # Unknown actions may carry unique identifiers or diagnostic results.
    # Preserve the full receipt until a specific compact contract exists.
    if kind == 'action' and action not in {'create', 'update', 'approve_plan', 'project_clone', 'film_authorize', 'film_run', 'film_select', 'film_stop', 'film_export', 'film_revise', 'prepare'}:
        return value
    fields = {
        'job': ('schema', 'job_id', 'project_id', 'status', 'stage', 'message', 'output_path', 'bytes', 'has_engine_prompt', 'take_id', 'result_take_id', 'error_details', 'available_actions', 'timed_out', 'revision', 'next_action', 'generation_review', 'prompt_readiness', 'preview', 'preview_retake'),
        'film': ('schema', 'project_id', 'revision', 'authorization_id', 'authorization_template', 'authorized', 'state', 'next', 'next_action', 'job_id', 'job_status', 'export_job_id', 'active_job_id', 'cancel_if_requested', 'eligible_takes', 'problem', 'selected', 'selected_count', 'scene_count', 'next_scene_index', 'output_path', 'export_url', 'generation_review', 'prompt_readiness', 'retake_count'),
        'project': ('schema', 'id', 'project_id', 'title', 'revision', 'status', 'workspace', 'scene_count', 'scene_duration', 'aspect_ratio', 'resolution_mp', 'steps', 'generation_review', 'plan_scenes', 'active_job_id', 'authorization_template', 'eligible_takes', 'next_action'),
        'action': ('schema', 'ok', 'id', 'project_id', 'title', 'revision', 'status', 'state', 'job_id', 'active_job_id', 'take_id', 'authorization_id', 'authorization_template', 'authorized', 'scene_count', 'aspect_ratio', 'resolution_mp', 'scene_steps', 'prompt_states', 'generation_review', 'next', 'next_action', 'eligible_takes', 'cancel_if_requested', 'note', 'wait_note', 'problem', 'timed_out', 'prepared_id', 'effective_config', 'render_started', 'scene_index', 'kind', 'options', 'edit_options', 'consumed'),
    }.get(kind)
    if fields is None:
        return value
    result = {key: value[key] for key in fields if key in value}
    if 'generation_review' in result:
        result['generation_review'] = _review(result['generation_review'])
    if kind == 'project' and isinstance(value.get('scenes'), list):
        result['plan_scenes'] = []
        for index, scene in enumerate(value['scenes']):
            if not isinstance(scene, dict):
                continue
            row = {k: scene[k] for k in ('index', 'duration', 'prompt_state', 'accepted_take_id', 'status') if k in scene}
            row.setdefault('index', index)
            title = scene.get('title')
            if isinstance(title, str):
                row['title'] = title[:120]
            result['plan_scenes'].append(row)
    if kind == 'action' and action == 'prepare' and isinstance(value.get('effective_config'), dict):
        config = value['effective_config']
        spec = config.get('render_spec') if isinstance(config.get('render_spec'), dict) else {}
        profile = spec.get('generation_profile') if isinstance(spec.get('generation_profile'), dict) else {}
        reduced = {k: config[k] for k in ('width', 'height', 'steps', 'profile_id', 'model', 'mode', 'duration_seconds', 'fps', 'face_refine') if k in config and isinstance(config[k], (str, int, float, bool, type(None)))}
        for key in ('width', 'height'):
            if key in spec:
                reduced[key] = spec[key]
        for key in ('id', 'steps'):
            if key in profile:
                reduced['profile_id' if key == 'id' else key] = profile[key]
        result['effective_config'] = reduced
        result.pop('options', None)
        result.pop('edit_options', None)
    if kind in ('job', 'film', 'action') and value.get('job_id'):
        result['events_url'] = '/api/agent/events?' + urlencode({'job_id': value['job_id']})
    return result


def wait_job(read, job_id, timeout=600, events=None):
    """read(job_id) returns a job view. On timeout return its last state, never cancel."""
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
        raise StudioError('timeout должен быть положительным числом секунд.')
    if not isinstance(job_id, str) or not job_id:
        raise StudioError('Для ожидания укажите job_id.')
    end = time.monotonic() + timeout
    def observe():
        job = read(job_id)
        if job.get('status') in TERMINAL or (job.get('preview') or {}).get('state') == 'ready':
            return job
        if time.monotonic() >= end:
            return {**job, 'timed_out': True}
        return None
    if events is None:
        while True:
            result = observe()
            if result is not None:
                return result
            time.sleep(min(5, max(0, end - time.monotonic())))
    # Check while holding the same condition used by publish, so completion
    # between checking and sleeping cannot lose a notification. Periodic
    # rechecks cover producers which update jobs without publishing.
    with events.condition:
        while True:
            result = observe()
            if result is not None:
                return result
            events.condition.wait(min(5, max(0, end - time.monotonic())))
