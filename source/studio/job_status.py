"""Public job receipts and progress, shared by UI, agent reads and event streams."""
import copy
from datetime import datetime, timezone

from .storage import StudioError

ACTIVE = {'queued', 'running', 'cancelling'}


def age(value):
    try:
        return max(0, (datetime.now(timezone.utc) - datetime.fromisoformat(value)).total_seconds())
    except (TypeError, ValueError):
        return 0


def progress(job):
    value = job.get('progress')
    measured = isinstance(value, (int, float)) and not isinstance(value, bool)
    stamp = job.get('progress_updated_at') or job.get('submit_started_at') or job.get('created_at')
    quiet = round(age(stamp), 1)
    if job.get('status') == 'running' and job.get('preview', {}).get('state') == 'ready':
        return {'state': 'paused', 'fraction': None, 'scope': 'preview', 'stage': 'Ожидается решение по превью',
                'step': job['preview'].get('step'), 'steps': job['preview'].get('steps'), 'eta_seconds': None,
                'last_activity_at': stamp, 'seconds_without_progress': quiet, 'stalled': False,
                'stall_threshold_seconds': 60, 'telemetry': job.get('telemetry', 'waiting'), 'notice': ''}
    terminal = job.get('status') not in ACTIVE
    stage = job.get('stage') or job.get('phase') or job.get('message') or job.get('status', 'unknown')
    return {'state': 'complete' if job.get('status') == 'completed' else 'measured' if measured else 'indeterminate',
            'fraction': 1 if job.get('status') == 'completed' else value if measured else None,
            'scope': job.get('progress_scope', 'stage'), 'stage': stage,
            'step': job.get('step'), 'steps': job.get('steps'), 'eta_seconds': None,
            'last_activity_at': stamp, 'seconds_without_progress': quiet,
            'stalled': not terminal and quiet >= 60, 'stall_threshold_seconds': 60,
            'telemetry': job.get('telemetry', 'waiting'),
            'notice': f'Нет нового шага {int(quiet)} с; это сигнал проверить задание, а не доказательство зависания.' if not terminal and quiet >= 60 else ''}


def output(service, job):
    """Return only a physically present completed artifact, never a guessed path."""
    if job.get('long_motion_export_job'):
        export = service.jobs.get(job['long_motion_export_job'], {})
        if export.get('kind') == 'export' and export.get('status') == 'completed':
            return output(service, export)
    pid, tid = job.get('project_id'), job.get('result_take_id') or job.get('take_id')
    if not pid:
        return {}
    try:
        if job.get('seam_result'):
            from .storage import contained
            prefix=f'/media/{pid}/';url=job['seam_result'].get('url','')
            if not url.startswith(prefix):return {}
            path=contained(service.store.project_dir(pid),url[len(prefix):])
            return {'output_path':str(path),'download_url':url,'bytes':path.stat().st_size} if path.is_file() else {}
        project = service.store.get(pid)
        take = next((t for s in project['scenes'] for t in s['takes'] if t['id'] == tid and t['status'] == 'completed'), None)
        if take:
            name = 'audio.wav' if project.get('workspace') == 'audio' else 'full-video.mp4' if take.get('clip_result') else 'composite.mp4' if take.get('composite') else 'video.mp4'
            relative = f'takes/{tid}/{name}'
        else:
            export = next((e for e in reversed(project.get('exports', [])) if e.get('job_id') == job.get('id') or e['id'] == job.get('export_id')), None)
            if not export:
                return {}
            relative = export['url'].split(f'/media/{pid}/', 1)[1]
        from .storage import contained
        path = contained(service.store.project_dir(pid), relative)
        if path.is_file() and path.stat().st_size:
            return {'output_path': str(path), 'download_url': f'/media/{pid}/{relative}', 'bytes': path.stat().st_size}
    except (StudioError, OSError, KeyError, IndexError):
        pass
    return {}


def view(service, job):
    if job.get('status') == 'completed':
        from .job_attempt_errors import public_snapshot
        job = public_snapshot(job)
    fields = ('id project_id take_id result_take_id scene_index kind status message owned submitted engine_prompt_completed '
              'stage phase step steps node_id node_title progress_scope progress_updated_at created_at updated_at '
              'submit_started_at engine_ready telemetry monitor_error error_details engine_error previous_attempt_errors warnings save_warning memory_release color_correction '
              'command command_result intent_review writer_waiting writer_started_at writer_timeout_seconds writer_stage writer_attempt '
              'writer_review_changed analysis_path execution_profile prepared_id sweep_id sweep_index generation_mode seam_result seam_side seam_frames seam_attempt source_take_id '
              'child_job_id target_seconds max_attempts until_accepted attempts reviews needs_review result_url result_project_id export_id user_reviewed '
              'scene_count part_index total_parts child_project_id long_motion_asset long_motion_child_job preview preview_retake preview_requested').split()
    result = {k: copy.deepcopy(job[k]) for k in fields if k in job}
    if isinstance(result.get('preview_retake'), dict):
        from .render_preview import public_retake
        result['preview_retake'] = public_retake(result['preview_retake'])
    result.update(schema='studio.job.v2', job_id=job['id'], project_id=job.get('project_id'), progress=progress(job))
    if job.get('kind') == 'continuous_video' and job.get('status') in ACTIVE:
        child = service.jobs.get(job.get('child_job_id'), {})
        if (child.get('director_parent') == job['id'] and child.get('project_id') == job.get('project_id')
                and child.get('status') in ACTIVE):
            # The parent can wait for minutes while the engine is reporting steps.
            # Keep its fraction on the film clock and its heartbeat on the live step.
            detail = progress(child)
            result['current_part_progress'] = detail
            result['current_part_message'] = child.get('message')
            result['progress']['scope'] = 'film'
            for key in ('last_activity_at','seconds_without_progress','stalled','telemetry','notice'):
                result['progress'][key] = detail[key]
    if job.get('writer_waiting'):
        writer = service.settings.local_writer.status().get('progress')
        if writer and writer.get('job_id') == job['id']:
            result['writer_progress'] = writer
    result.update(output(service, job))
    result['has_engine_prompt'] = bool(job.get('prompt_id'))
    result['sample_recovery_available'] = bool(getattr(service, 'sample_recovery_available', lambda _job: False)(job))
    result['partial_sampler_recovery'] = getattr(service, 'partial_sampler_recovery', lambda _job: [])(job)
    result['available_actions'] = (['cancel'] if job.get('status') in ACTIVE else
                                   ['reconnect', 'cancel'] if job.get('status') == 'interrupted' and job.get('submitted') else
                                   ['reconnect'] if job.get('status') in ('failed', 'cancelled') and job.get('submitted') else [])
    if job.get('status') in ('interrupted', 'failed', 'cancelled') and (job.get('engine_prompt_completed') or result['sample_recovery_available'] or result['partial_sampler_recovery']):
        result['available_actions'] = ['reconnect']
    if job.get('status') == 'cancelled' and job.get('preview_cancel_requested') is True and job.get('preview', {}).get('state') != 'approved':
        result['available_actions'] = []
    from .seam_smoothing import finalize_available
    if finalize_available(service,job):
        result['available_actions'].append('seam_finalize')
    return result


def blockers(service):
    return [{'code': 'active_job', 'scope':'project_mutation', 'queued_work_allowed':True,
             'job_id': j['id'], 'project_id': j.get('project_id'), 'status': j['status'],
             'message': j.get('message', ''), 'actions': ['cancel']}
            for j in service.jobs.values() if j.get('status') in ACTIVE]


def gpu_roles(service):
    from .gpu_telemetry import snapshot
    from .gpu_policy import resolve
    settings = service.settings.get()
    sensors = snapshot()
    writer = service.settings.local_writer.status()
    try:
        render = resolve(settings, sensors.get('gpus', []))
        error = None
    except StudioError as exc:
        render, error = None, str(exc)
    return {'devices': sensors.get('gpus', []), 'render': render, 'selection_error': error,
            'selection_mode': 'explicit' if settings.get('gpu_execution') else 'max_vram',
            'writer': {k: writer.get(k) for k in ('status', 'busy', 'pid', 'name', 'gpus', 'actual_gpus', 'device_verified', 'automatic_paused_by_agent')},
            'writer_requested_devices': settings.get('builtin_devices'), 'writer_keep_loaded': settings.get('builtin_keep_loaded')}
