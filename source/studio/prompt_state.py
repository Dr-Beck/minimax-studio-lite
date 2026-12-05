"""Dependencies of editable prompts; accepted media is never modified here."""
import hashlib
import json
import copy


def instructions(scene):
    return scene.get("continuity_guide", "") or scene.get("feedback", "")


def feedback_pending(project, index):
    scene = project['scenes'][index]
    if 'feedback_pending' in scene:
        return bool(scene['feedback_pending'])
    if not instructions(scene).strip():
        return False
    review = scene.get('intent_review') or {}
    if isinstance(review, dict) and review.get('status') in ('conflict', 'unavailable'):
        return True
    history = scene.get('feedback_history') or []
    binding = scene.get('prompt_binding') or {}
    if not history or history[-1].get('text') != instructions(scene) or not binding.get('fingerprint'):
        return False
    # Prove the previous feedback was bound, instead of assuming that any
    # stale state was caused by feedback (references may also have changed).
    old = copy.deepcopy(project)
    prior = history[-2].get('text', '') if len(history) > 1 else ''
    old['scenes'][index]['continuity_guide'] = prior
    old['scenes'][index]['feedback'] = prior
    version = binding.get('version', 1)
    return binding['fingerprint'] == fingerprint(old, index, include_keyframe_model=version != 1)


def fingerprint(project, index, *, include_keyframe_model=True):
    scene = project["scenes"][index]
    packet = {key: project.get(key) for key in ("idea", "plan", "story_bible", "aspect_ratio", "references", "notes")}
    packet["scenes"] = [{key: item.get(key) for key in ("id", "title", "description", "control_card")}
                        for item in project["scenes"]]
    packet["target"] = {key: scene.get(key) for key in ("id", "duration", "continuity", "context_frames", "prompt", "generation_mode", "media")}
    if include_keyframe_model:
        packet["target"]["keyframe_model"] = scene.get("keyframe_model")
    packet["instructions"] = [instructions(item) for item in project["scenes"]]
    if scene.get('refmods'):
        packet['refmods'] = scene['refmods']
    if project.get('workspace') == 'audio':
        packet['audio'] = project.get('audio', {})
    packet["parents"] = [item.get("accepted_take_id") for item in project["scenes"][:index]]
    from .scene_memory import prompt_dependency
    memory = prompt_dependency(project, index)
    if memory is not None:
        packet['scene_memory'] = memory
    return hashlib.sha256(json.dumps(packet, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def bind(project, index, origin):
    scene = project["scenes"][index]
    review = scene.get('intent_review')
    if review is not None and not isinstance(review, dict):
        scene.pop('intent_review', None)
    elif review:
        reviewed_hash = review.get('prompt_sha256')
        current_hash = hashlib.sha256(scene.get('prompt', '').encode('utf-8')).hexdigest()
        if (reviewed_hash and reviewed_hash != current_hash) or (not reviewed_hash and origin == 'manual'):
            scene.pop('intent_review', None)
    scene["prompt_binding"] = {"version": 2, "fingerprint": fingerprint(project, index), "origin": origin}
    scene.pop("prompt_stale", None)


def state(project, index):
    scene = project["scenes"][index]
    if not scene.get("prompt", "").strip():
        return "empty"
    if scene.get("prompt_stale"):
        return "stale"
    binding = scene.get("prompt_binding")
    if not binding:
        return "unverified"
    version = binding.get("version", 1)
    if version not in (1, 2):
        return "stale"
    if binding.get("fingerprint") == fingerprint(project, index):
        return "ready"
    # Version 1 existed both before and during the first Ref-keyframe release.
    # A legacy hash is valid only for modes that never changed model semantics.
    ref_keyframes = scene.get("generation_mode") == "keyframes" and scene.get("keyframe_model") == "ref2va"
    if version == 1 and not ref_keyframes and binding.get("fingerprint") == fingerprint(project, index, include_keyframe_model=False):
        return "ready"
    return "stale"


def preserve_technical_changes(before, project):
    """Keep a ready prompt bound when only canvas/context settings changed."""
    for index, scene in enumerate(project['scenes']):
        if index >= len(before['scenes']) or scene.get('prompt_stale') or state(before, index) != 'ready':
            continue
        old = before['scenes'][index]
        if (before.get('aspect_ratio') == project.get('aspect_ratio')
                and old.get('context_frames') == scene.get('context_frames')):
            continue
        comparable = copy.deepcopy(project)
        comparable['aspect_ratio'] = before.get('aspect_ratio')
        comparable['scenes'][index]['context_frames'] = old.get('context_frames')
        if fingerprint(before, index) == fingerprint(comparable, index):
            scene['prompt_binding'] = {**scene['prompt_binding'], 'version': 2,
                                       'fingerprint': fingerprint(project, index)}
