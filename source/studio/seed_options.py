"""Resolve a fresh seed only when a new generation is dispatched."""
import secrets
from .storage import StudioError

def validate(seed, mode):
    if mode not in ('fixed', 'random'):
        raise StudioError('Seed: выберите случайный или фиксированный.')
    if type(seed) is not int or not 0 <= seed < 2**53:
        raise StudioError('Seed: целое число от 0 до 9007199254740991.')

def resolve(scene):
    mode = scene.get('seed_mode', 'fixed')
    validate(scene['seed'], mode)
    if mode == 'random':
        previous = scene['seed']
        # Uniform over every valid seed except the previous one.
        value = secrets.randbelow(2**53 - 1)
        scene['seed'] = value + (value >= previous)
    return scene['seed']

def resolve_video_attempt(scene, *, retake=False, reuse_seed=False):
    """Use a fresh seed for a repeated unfinished/unselected take, once.

    A changed scene seed is an explicit user choice; old take receipts remain
    immutable and also allow this decision after a Studio restart.
    """
    takes = scene.get('takes') or []
    history = [seed for seed in (scene.get('_retake_seed_history') or []) if type(seed) is int and 0 <= seed < 2**53]
    previous = takes[-1] if takes else ({'seed': history[-1], 'status':'failed'} if history else None)
    previous_seed = previous.get('seed') if previous else None
    recorded_seeds = {t['seed'] for t in takes if type(t.get('seed')) is int and 0 <= t['seed'] < 2**53} | set(history)
    explicit_seed = previous_seed is not None and scene.get('seed') not in recorded_seeds
    changed_prompt = previous and isinstance(previous.get('prompt'), str) and previous['prompt'] != scene.get('prompt')
    retry = bool(previous and (history or retake or changed_prompt or previous.get('status') in ('failed', 'cancelled', 'interrupted')
                              or (previous.get('status') == 'completed' and scene.get('accepted_take_id') != previous.get('id'))))
    failed = bool(previous and previous.get('status') in ('failed', 'cancelled', 'interrupted'))
    if (reuse_seed and not retake and not failed and not history) or (retry and explicit_seed):
        validate(scene['seed'], scene.get('seed_mode', 'fixed'))
        return scene['seed']
    if retry:
        excluded = sorted(recorded_seeds | {scene['seed']})
        value = secrets.randbelow(2**53 - len(excluded))
        for used in excluded:
            if value < used:
                break
            value += 1
        scene['seed'] = value
        return scene['seed']
    return resolve(scene)


def resolve_saved_profile_seed(render_scene, current_scene, *, retake=False, reuse_seed=False, parent=False):
    """Resolve a copied profile for fallback without changing current settings."""
    latest = (current_scene.get('takes') or [None])[-1]
    failed = latest and latest.get('status') in ('failed', 'cancelled', 'interrupted')
    if reuse_seed and not retake and not failed:
        return render_scene['seed']
    if not (retake or failed):
        return resolve(render_scene) if parent else render_scene['seed']
    import copy
    attempt = copy.deepcopy(render_scene)
    attempt['takes'] = copy.deepcopy(current_scene.get('takes') or [])
    attempt['takes'].append({'seed': render_scene['seed'], 'status': 'failed'})
    render_scene['seed'] = resolve_video_attempt(attempt, retake=True)
    return render_scene['seed']
