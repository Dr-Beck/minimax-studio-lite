"""Single-request image animation, using Studio's native import, prepare and run."""
from pathlib import Path
from .agent_prompts import compose
from .h3_prompt import FIELD_RE, alignment_prefix, validate_h3_prompt
from .storage import StudioError, uid

IMAGE_FIELDS = ('path frame_fit seconds aspect_ratio resolution_mp steps face_refine prompt '
                'title description plan seed seed_mode generation prepare_only soundscape music preview')


def render_from_image(console, data):
    from .media_inputs import IMAGE_EXTENSIONS, MAX_UPLOAD_BYTES
    required = ('path', 'seconds', 'aspect_ratio', 'resolution_mp', 'steps', 'prompt')
    missing = [k for k in required if data.get(k) is None or
               (isinstance(data[k], str) and not data[k].strip())]
    if missing:
        raise StudioError('Укажите недостающие параметры.', missing=missing, code='missing_fields')
    for key in ('path', 'prompt', 'description', 'plan', 'soundscape', 'music', 'aspect_ratio'):
        if key in data and (not isinstance(data[key], str) or not data[key].strip()):
            raise StudioError('Нужен непустой текст.', field=key, code='invalid_field')
    if type(data.get('prepare_only', False)) is not bool:
        raise StudioError('prepare_only должен быть логическим значением.', code='invalid_prepare_only')
    if not Path(data['path']).expanduser().is_absolute():
        raise StudioError('Нужен абсолютный путь к картинке на компьютере Studio.', code='absolute_image_path')
    path = Path(data['path']).expanduser().resolve()
    if not path.is_file() or path.suffix.lower() not in IMAGE_EXTENSIONS or not 0 < path.stat().st_size <= MAX_UPLOAD_BYTES:
        raise StudioError('Укажите доступный файл изображения подходящего формата и размера.', code='invalid_image')
    fit = data.get('frame_fit', 'source' if data['aspect_ratio'] == 'source' else 'reject')
    if fit not in ('source', 'crop', 'pad', 'reject'):
        raise StudioError('Выберите source, crop, pad или reject.', code='invalid_frame_fit')
    if (data['aspect_ratio'] == 'source') != (fit == 'source'):
        raise StudioError('Для исходного формата задайте source в обоих полях. Для другого формата выберите crop или pad.', code='ambiguous_frame_fit')
    text = data['prompt'].strip()
    prefix = alignment_prefix('i2va')
    if FIELD_RE.search(text) or text.startswith(('For the target video', 'How the reference pictures', '{', '```')):
        prompt = text.replace('{{alignment_prefix_shot1}}', prefix)
        if prompt.startswith('integrated_multimodal_description:'):
            prompt = prefix + '\n\n' + prompt
        if 'soundscape' in data or 'music' in data:
            raise StudioError('Укажите звук внутри полного H3-промпта.', code='ambiguous_sound')
    else:
        body = text if text.startswith('[Shot ') else '[Shot 1] ' + text
        prompt = compose('i2va', body, data.get('soundscape', 'Natural sounds of the scene.'),
                         data.get('music', 'N/A'), prefix)
    try:
        prompt = validate_h3_prompt(prompt, picture_count=1, h3_mode='i2va')
    except StudioError as exc:
        raise StudioError(str(exc), exc.status, code='invalid_image_prompt',
                          next_action={'tool':'studio_prompt_check','arguments':{
                              'mode':'i2va','seconds':data['seconds'],'prompt':prompt}}) from exc
    options = {k: data[k] for k in ('aspect_ratio', 'resolution_mp', 'steps', 'face_refine', 'title',
                                    'seed', 'seed_mode', 'generation') if k in data}
    if '{{alignment_prefix_shot1}}' in prompt or '{{action_and_camera}}' in prompt:
        raise StudioError('Заполните поля шаблона H3 перед созданием видео.', code='placeholder')
    created = console.dispatch('create', None, dict(options, recipe='image_video', scene_count=1,
                                                     scene_duration=data['seconds']))
    pid = created['id']
    try:
        attached = console.dispatch('import_media', pid, dict(revision=created['revision'], path=str(path),
                                    purpose='first_frame', scene_index=0, frame_fit=fit))
        inputs = console.inputs(pid, 0)
        if inputs['h3_mode'] != 'i2va' or inputs['alignment_prefix_shot1'] != prefix:
            raise StudioError('Изменились входы сцены. Перечитайте inputs.', 409, code='changed_inputs')
        description = data.get('description', text)
        updated = console.dispatch('update', pid, {'revision': attached['revision'], 'plan': data.get('plan', description),
            'scenes': [{'index': 0, 'description': description, 'prompt': prompt, 'confirm_prompt': True}]})
        approved = console.dispatch('approve_plan', pid, {'revision': updated['revision']})
        prep = console.prepare(pid, {'scene_index': 0, 'revision': approved['revision']})
        review = prep['generation_review']
        run = {'prepared_id': prep['prepared_id'], **({'preview': True} if data.get('preview') is True else {})}
        result = dict(project_id=pid, revision=prep['revision'], prepared_id=prep['prepared_id'],
                      frame_geometry=attached['asset'].get('frame_geometry'), generation_review=review,
                      render_started=False, writer_called=False)
        if data.get('prepare_only'):
            result['next_action'] = dict(action='run', project_id=pid, request_id=uid(), payload=run)
            return result
        queued = console.dispatch('run', pid, run)
        return {**result, **queued, 'render_started': True}
    except StudioError as exc:
        exc.details.setdefault('project_id', pid)
        exc.details.setdefault('next_action', {'tool': 'studio_read', 'arguments':
                               {'kind': 'project', 'project_id': pid, 'summary': True}})
        raise
