"""Keep prior attempt errors while exposing only the current attempt's state."""
import copy

from .storage import now

ERROR_FIELDS = ('engine_error', 'engine_error_at', 'error_details', 'monitor_error')


def archive(job, reason, fields=ERROR_FIELDS):
    errors = {key: copy.deepcopy(job[key]) for key in fields if key in job}
    if errors:
        job.setdefault('previous_attempt_errors', []).append({
            'prompt_id': job.get('prompt_id'), 'status': job.get('status'),
            'phase': job.get('phase'), 'stage': job.get('stage'),
            'node_id': job.get('node_id'), 'archived_at': now(),
            'reason': reason, **errors})
    for key in fields:
        job.pop(key, None)


def reset_progress(job):
    # Historical node telemetry and sampling_started still describe the saved
    # latent; current stage/step must not describe the earlier failed attempt.
    for key in ('node_id', 'node_title', 'step', 'steps', 'progress_scope', 'progress_updated_at'):
        job.pop(key, None)
    job.update(stage='Восстановление результата', progress=None)


def public_snapshot(job):
    """Present old successful receipts accurately without modifying their data."""
    result = copy.deepcopy(job)
    if result.get('status') != 'completed' or not any(key in result for key in ERROR_FIELDS):
        return result
    errors = {key: result.pop(key) for key in ERROR_FIELDS if key in result}
    engine_error = errors.get('engine_error')
    old_prompt = engine_error.get('prompt_id') if isinstance(engine_error, dict) else None
    entry = {'prompt_id': old_prompt if isinstance(old_prompt, str) else None,
             'current_prompt_id': result.get('prompt_id'),
             'reason': 'legacy_completed_receipt',
             'note': 'Previous error is preserved; its prompt ID was not recorded in this receipt.' if not old_prompt else
                     'Previous error is preserved from a completed legacy receipt.', **errors}
    history = result.get('previous_attempt_errors')
    if history is None:
        result['previous_attempt_errors'] = [entry]
    elif isinstance(history, list):
        history.append(entry)
    else:
        # Preserve malformed legacy history without silently discarding it.
        result['previous_attempt_errors'] = [history, entry]
    result.update(phase='completed', stage='Завершено', node_id=None, node_title=None, step=None, steps=None)
    return result
