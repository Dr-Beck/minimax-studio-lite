"""One CPU-only render specification, independent of the Comfy execution graph."""
from __future__ import annotations

import copy
import hashlib
import json
import math

from .checkpoint_header import inspect_checkpoint
from .continuation_contract import audio_tokens, validate_source_take, video_tokens
from .storage import StudioError, contained, identifier, legal_frames, validate_scene
from .h3_prompt import validate_h3_prompt, validate_ref_keyframe_prompt
from .media_inputs import input_contract


FILMMAKER_PROFILE = {
    "id": "filmmaker-v3-studio-v1",
    "model": "minimax_h3_ref2va_pruned_int8_convrot.safetensors",
    "encoder": "MiniMax-H3\\qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
    "video_vae": "minimax_h3_video_vae_fp16.safetensors",
    "audio_vae": "minimax_h3_audio_vae_fp32.safetensors",
    "lora": "minimax_h3_turbo_v4_step600_pruned_comfyui.safetensors",
    "lora_strength": 1.0, "shift_video": 12.0, "shift_audio": 6.0,
    "sampler": "euler", "scheduler": "simple", "steps": 6, "denoise": 1.0,
}

KEYFRAME_PROFILE = {**FILMMAKER_PROFILE, "id": "fl2va-turbo8-studio-v1",
    "model": "minimax_h3_fl2va_pruned_int8_convrot.safetensors",
    "lora": "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
    "shift_audio": 3.0, "sampler": "lcm", "scheduler": "beta", "steps": 8}

REF_KEYFRAME_PROFILE = {**FILMMAKER_PROFILE, "id": "ref2va-keyframes-studio-v1"}


def digest_json(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def render_timing(seconds, context_frames=0):
    if type(seconds) not in (int, float) or not math.isfinite(seconds) or not 2 <= seconds <= 15:
        raise StudioError("Длительность сцены: от 2 до 15 секунд.")
    if type(context_frames) is not int or context_frames not in (0, 5, 22, 39, 56):
        raise StudioError("Некорректная длина контекста.")
    frames = legal_frames(seconds, context_frames)
    if frames > 362:
        raise StudioError("Сцена вместе с контекстом превышает 362 кадра H3. Уменьшите длительность.")
    return {"schema": "studio.frame_budget.v1", "semantics": "new_content_seconds",
            "requested_seconds": seconds, "fps": 24, "sampled_frames": frames,
            "video_tokens": video_tokens(frames), "audio_tokens": audio_tokens(frames),
            "context_frames": context_frames, "context_seconds": context_frames / 24,
            "delivered_frames": frames - context_frames, "delivered_seconds": (frames - context_frames) / 24,
            "sampled_seconds": frames / 24, "last_sampled_frame_seconds": (frames - 1) / 24}


def make_render_spec(project, index, encoder=None, model_paths=None, encoder_device='default', extra_lora=None, active_lora=None, extra_loras=None, model_settings=None):
    if type(index) is not int or not 0 <= index < len(project["scenes"]):
        raise StudioError("Сцена не найдена.", 404)
    scene = project["scenes"][index]
    validate_scene(scene)
    from .scene_memory import current as current_memory
    memory = current_memory(project, index, strict=True)
    previous = project["scenes"][index - 1].get("accepted_take_id") if index else None
    inputs = input_contract(project, index)
    from .media_inputs import validate_frame_geometry
    validate_frame_geometry(project, index)
    operation = inputs["generation_mode"]
    endpoint = scene.get('continuous_endpoint', False)
    if type(endpoint) is not bool:
        raise StudioError('Некорректный признак конечного кадра продолжения.')
    if endpoint and (not index or operation != 'keyframes' or scene['continuity'] != 'extender'
                     or scene['context_frames'] != 22 or not scene.get('media', {}).get('last_frame')
                     or scene.get('media', {}).get('first_frame')):
        raise StudioError('Конечный кадр продолжения требует Extender с 22 кадрами и только последнее изображение.')
    mode = scene["continuity"] if index and (operation == "standard" or endpoint) else "none"
    if mode != "none" and not previous:
        raise StudioError("Сначала примите предыдущую сцену.", 409)
    if mode == "none":
        previous = None
    context = scene["context_frames"] if mode != "none" or operation in ("intro", "outro") else 0
    allowed_sources = ('standard', 'keyframes')
    if mode != 'none':
        accepted = next((t for t in project['scenes'][index-1].get('takes', []) if t.get('id') == previous), {})
        if accepted.get('config', {}).get('generation_mode', 'standard') not in allowed_sources:
            raise StudioError('Для этого принятого дубля используйте экспорт и режим «Добавить конец»: его контекст отличается от обычной цепочки.', 409)
    timing = render_timing(scene["duration"], context)
    from .resolution import project_dimensions
    width, height = project_dimensions(project)
    replay = scene.get('_replay_geometry', {})
    if (replay.get('width') and replay.get('height') and replay.get('resolution_mp') == project.get('resolution_mp')
            and replay.get('aspect_ratio') == project['aspect_ratio']):
        width, height = replay['width'], replay['height']
    audio_only = project.get('workspace') == 'audio'
    if audio_only:
        if index != 0 or operation != 'standard' or mode != 'none':
            raise StudioError('Аудиопроект использует один самостоятельный фрагмент.')
        width = height = 32
    from .strict_motion import apply as apply_strict_motion
    # Remove a previously frozen Studio block before validating current labels.
    source = apply_strict_motion(scene["prompt"], {})
    try:
        prompt = validate_h3_prompt(source, inputs["picture_count"], video_count=inputs["video_count"],
                                    audio_count=inputs["audio_count"], h3_mode=inputs["h3_mode"])
    except StudioError as exc:
        raise StudioError(str(exc), exc.status, **{**exc.details, 'code': 'prompt_input_mismatch'}) from exc
    if endpoint and inputs['h3_mode'] == 'l2va':
        import re
        from .h3_prompt import alignment_prefix, alignment_tokens
        shots = [int(n) for n in re.findall(r'\[Shot (\d+)\]', prompt)]
        expected = alignment_prefix('l2va', timing['last_sampled_frame_seconds'], max(shots, default=1))
        if alignment_tokens(prompt.splitlines()[0]) != alignment_tokens(expected):
            raise StudioError('Привязка последнего кадра не совпадает с полной временной сеткой продолжения: ' + expected, 409)
    from .scene_memory import validate_prompt as validate_memory_prompt
    validate_memory_prompt(prompt, inputs)
    if operation == "keyframes" and inputs["h3_mode"] == "ref2va":
        prompt = validate_ref_keyframe_prompt(prompt, timing["last_sampled_frame_seconds"], inputs["pictures"])
    from .generation_options import scene_profile
    profile = scene_profile(scene, model=(model_paths or {}).get('model'), settings=model_settings)
    if profile.get('pipeline') == 'deno_7_1':
        if audio_only:
            raise StudioError('«Два прохода 7+1» предназначен для видео. Для аудио выберите обычный профиль.')
        width = max(64, math.floor(width / 64 + .5) * 64)
        height = max(64, math.floor(height / 64 + .5) * 64)
        profile['sampling_sizes'] = {'first_seven': [width//2,height//2], 'last_step': [width,height]}
    continuation_spatial_multiple = None
    if mode != 'none':
        source_config = accepted.get('config', {})
        source_spec = source_config.get('render_spec', {})
        source_grid = (source_spec.get('generation_profile', {}).get('pipeline') == 'deno_7_1'
                       or source_spec.get('continuation_spatial_multiple') == 64)
        if source_grid:
            aligned = tuple(max(64, math.floor(v / 64 + .5) * 64) for v in (width, height))
            if aligned == (source_config.get('width'), source_config.get('height')):
                # Preserve the existing canvas when only the alignment grid
                # differs; explicit size changes use RGB/VAE context resizing.
                width, height = aligned
                continuation_spatial_multiple = 64
    if encoder:
        profile['encoder'] = encoder
    if encoder_device == 'cpu':
        profile['encoder_device'] = 'cpu'
    if model_paths:
        if model_paths.get('model') and model_paths['model'].replace('\\', '/').split('/')[-1] != profile['model'].replace('\\', '/').split('/')[-1]:
            if not profile['id'].endswith('-custom'):
                profile['id'] += '-custom'
        profile.update({k: v for k, v in model_paths.items() if k in ('model', 'video_vae', 'audio_vae', 'lora', 'latent_upscaler') and v and (k != 'lora' or profile['lora'] is not None)})
    if extra_lora:
        profile['extra_lora'] = dict(extra_lora)
    if extra_loras:
        profile['extra_lora'] = dict(extra_loras[0])
        profile['extra_loras'] = [dict(item) for item in extra_loras]
    from .lora_activation import effective_prompt
    source_prompt = prompt
    prompt = effective_prompt(prompt, active_lora)
    prompt = apply_strict_motion(prompt, inputs, timing['sampled_frames'] / 24)
    result = {"schema": "studio.render_spec.v1", "generation_profile": profile,
              "generation_profile_sha256": digest_json(profile), "project_id": project["id"],
              "scene_index": index, "parent_take_id": previous, "continuation_method": mode,
              "context_spatial_policy": "rgb-vae-resize-if-needed-v1",
              "decode_policy": "extender-pair-native-v1-shift0" if mode == "extender" else "studio-independent-trim-v1", "width": width, "height": height,
              "quality": scene["quality"], "seed": scene["seed"], "attention_requested": scene["attention"],
              "prompt": prompt, "source_prompt": source_prompt, "active_lora": active_lora, "timing": timing,
              "references": inputs["labels"], "input_contract": inputs, "generation_mode": operation}
    if endpoint:
        result['continuous_endpoint'] = True
    continuous = project.get('continuous_video') or {}
    if mode == 'extender' and context == 22 and continuous.get('context_method') in ('pin', 'guides'):
        result['context_method'] = continuous['context_method']
    if continuation_spatial_multiple:
        result['continuation_spatial_multiple'] = continuation_spatial_multiple
    if memory:
        result['scene_memory'] = memory
    if audio_only:
        result['output_kind'] = 'audio'
        result['audio_draft'] = project.get('audio', {})
    if operation in ("intro", "outro"):
        result['bookend_auto_color'] = True
        result['source_context_policy'] = 'masked-rgb-av-v1'
        result['decode_policy'] = 'studio-source-crop-v1'
        wanted = round(scene["duration"] * 24)
        start = context if operation == "outro" else timing["sampled_frames"] - context - wanted
        result["source_crop"] = {"start": start, "end": start + wanted, "context": context, "side": operation}
        timing.update(delivered_frames=wanted, delivered_seconds=wanted / 24)
    result["spec_sha256"] = digest_json(result)
    return result


def _read_small_json(path):
    try:
        with path.open("rb") as handle:
            raw = handle.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            raise ValueError("Oversized metadata")
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError("Invalid metadata")
        return value, hashlib.sha256(raw).hexdigest()
    except (OSError, ValueError, TypeError) as exc:
        raise StudioError("Не удалось проверить сохранённые параметры исходного дубля. Исходник не изменён.", 409) from exc


def _digest_file(path):
    digest = hashlib.sha256()
    try:
        before = path.stat()
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
        after = path.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise OSError("file changed while hashing")
        return digest.hexdigest(), after.st_size
    except OSError as exc:
        raise StudioError("Не удалось проверить WAV принятого дубля. Исходник не изменён.", 409) from exc


def preflight_source_artifacts(store, project, index, spec):
    """Read metadata/header only; refuse errors before contacting a renderer.

    This is also used for legacy RGB modes: their existing checkpoints remain
    supported. Explicit context resizing is allowed; inconsistent source files are not.
    Header+stat identity is explicitly not a payload checksum.
    """
    if spec["continuation_method"] == "none":
        return None
    source = validate_source_take(project, index, width=spec["width"], height=spec["height"],
                                  context_frames=spec["timing"]["context_frames"], require_endpoint=spec["continuation_method"] == "extender")
    project_dir = store.project_dir(project["id"])
    take_id = identifier(source["id"])
    folder = contained(project_dir, f"takes/{take_id}")
    header = inspect_checkpoint(project_dir, take_id)
    complete, complete_sha = _read_small_json(contained(folder, "complete.json"))
    request, request_sha = _read_small_json(contained(folder, "request.json"))
    workflow, workflow_sha = _read_small_json(contained(folder, "workflow.json"))
    wanted_complete = {"frames": header["delivered_frames"], "width": header["width"], "height": header["height"],
                       "fps": 24, "trim_frames": header["trim_frames"]}
    wanted_config = {"frames": header["sampled_frames"], "width": header["width"], "height": header["height"]}
    if any(complete.get(k) != v for k, v in wanted_complete.items()):
        raise StudioError("Описание готового исходного дубля расходится с его контекстом.", 409)
    configs = (source.get("config", {}), request.get("config", {}))
    if any(not isinstance(config, dict) or any(config.get(k) != v for k, v in wanted_config.items()) for config in configs):
        raise StudioError("Исходный запрос и контекст дубля имеют разные размеры или длительность.", 409)
    if any(config.get("previous_take_id") != source["config"].get("previous_take_id") for config in configs):
        raise StudioError("Родитель исходного дубля расходится с сохранённым запросом.", 409)
    if header["delivered_frames"] < spec["timing"]["context_frames"]:
        raise StudioError("У исходного дубля недостаточно собственных кадров для контекста.", 409)
    if not workflow or any(not isinstance(v, dict) or "class_type" not in v for v in workflow.values()):
        raise StudioError("Не удалось проверить происхождение графа исходного дубля.", 409)
    if source.get('config', {}).get('generation_mode') == 'keyframes':
        source_profile = request.get('config', {}).get('render_spec', {}).get('generation_profile', {})
        if source_profile.get('audio_vae') != spec['generation_profile'].get('audio_vae'):
            raise StudioError('Аудиоконтекст последней сцены использует другой VAE. Продолжение не запущено.', 409,
                              code='source_vae_mismatch')
    if spec["continuation_method"] == "extender":
        source_spec = request.get("config", {}).get("render_spec", {})
        # Sampler, LoRA, steps, pipeline and spatial size do not define the
        # latent codec. Only the VAE pair must describe the same latent space.
        old_profile = source_spec.get('generation_profile', {})
        identical = source_spec.get('generation_profile_sha256') == spec['generation_profile_sha256']
        for codec in (() if identical else ('video_vae', 'audio_vae')):
            old = str(old_profile.get(codec, '')).replace('\\', '/').split('/')[-1]
            new = str(spec['generation_profile'].get(codec, '')).replace('\\', '/').split('/')[-1]
            if not old or old != new:
                raise StudioError('Исходный дубль использует другой VAE; нужен явный перевод его контекста в текущий кодек.', 409,
                                  code='source_vae_mismatch')
        complete_decode = complete.get("decode")
        source_decode = source.get("decode")
        # Earlier builds added post-render status only to the project copy.
        if (isinstance(complete_decode, dict) and isinstance(source_decode, dict)
                and "post_render_color_correction" not in complete_decode
                and "post_render_color_correction" in source_decode):
            source_decode = {key: value for key, value in source_decode.items()
                             if key != "post_render_color_correction"}
        if complete_decode != source_decode:
            raise StudioError("Принятая версия декодирования не совпадает с файлом исходного дубля.", 409)
    checkpoint = contained(folder, "context.safetensors")
    stats = checkpoint.stat()
    audio_sha, audio_size = (None, None)
    if spec["continuation_method"] == "extender":
        audio_sha, audio_size = _digest_file(contained(folder, "audio.wav"))
    return {"schema": "studio.source_pin.v1", "take_id": take_id, "header": header,
            "request_sha256": request_sha, "workflow_sha256": workflow_sha, "complete_sha256": complete_sha,
            "checkpoint_mtime_ns": stats.st_mtime_ns, "checkpoint_size": stats.st_size,
            "audio_sha256": audio_sha, "audio_size": audio_size,
            "verification": "metadata_header_and_stat_plus_pcm_sha256" if audio_sha else "metadata_header_and_stat_only",
            "payload_sha256": None}


def verify_source_pin(project_dir, pin):
    if not isinstance(pin, dict) or pin.get("schema") != "studio.source_pin.v1":
        raise StudioError("Нет зафиксированного источника продолжения.", 409)
    take_id = identifier(pin.get("take_id"))
    folder = contained(project_dir, f"takes/{take_id}")
    for filename, key in (("request.json", "request_sha256"), ("complete.json", "complete_sha256"), ("workflow.json", "workflow_sha256")):
        _, actual = _read_small_json(contained(folder, filename))
        if actual != pin.get(key):
            raise StudioError("Исходный дубль изменился после подготовки задания. Продолжение остановлено.", 409)
    header = inspect_checkpoint(project_dir, take_id)
    stats = contained(folder, "context.safetensors").stat()
    if header != pin.get("header") or stats.st_size != pin.get("checkpoint_size") or stats.st_mtime_ns != pin.get("checkpoint_mtime_ns"):
        raise StudioError("Контекст изменился после подготовки задания. Продолжение остановлено.", 409)
    if pin.get("audio_sha256") is not None:
        audio_sha, audio_size = _digest_file(contained(folder, "audio.wav"))
        if audio_sha != pin.get("audio_sha256") or audio_size != pin.get("audio_size"):
            raise StudioError("WAV исходного дубля изменился после подготовки задания.", 409)
    return header
