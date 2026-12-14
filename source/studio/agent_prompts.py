"""H3 examples and advisory checks shared by the console and the SDK."""
import re
from .h3_prompt import (BASE_FIELDS, REFERENCE_FIELDS, FIELD_RE, alignment_prefix,
                        alignment_tokens, validate_h3_prompt, validate_ref_keyframe_prompt,
                        validate_generated_shot_clock)
from .render_spec import render_timing
from .storage import StudioError

MODES = ('t2va', 'i2va', 'l2va', 'fl2va', 'ref2va', 'audio')
SHOT = re.compile(r'\[Shot\s+([0-9]+)\]', re.I)
CHECK_FIELDS = 'prompt mode seconds scene_index picture_count video_count audio_count'
CHECK_TOOL = {'name': 'studio_prompt_check',
              'description': 'Check an H3 prompt without saving or rendering. Use project_id and scene_index for exact roles and time, or mode and seconds for a standalone draft.',
              'inputSchema': {'type': 'object', 'additionalProperties': False, 'required': ['prompt'],
                              'properties': {'prompt': {'type': 'string'}, 'project_id': {'type': 'string'},
                                             'scene_index': {'type': 'integer', 'minimum': 0},
                                             'seconds': {'type': 'number'}, 'mode': {'enum': list(MODES)},
                                             **{key: {'type': 'integer', 'minimum': 0} for key in
                                                ('picture_count', 'video_count', 'audio_count')}}}}


def compose(mode, body, sound, music, prefix='', definitions='', summary='', retention=''):
    values = ([definitions, summary, retention, body, sound, music] if mode == 'ref2va'
              else [body, sound, music])
    fields = REFERENCE_FIELDS if mode == 'ref2va' else BASE_FIELDS
    return (prefix + '\n\n' if prefix else '') + '\n\n'.join(
        name + ':\n' + value for name, value in zip(fields, values))


def template(mode, prefix=None, anchors=''):
    if prefix is None:
        prefix = '{{alignment_prefix_shot1}}' if mode in ('i2va', 'fl2va', 'l2va') else ''
    before = anchors + '\n' if anchors else ''
    body = '[Shot 1] {{action_and_camera}}'
    if mode == 'audio':
        body = '[Shot 1]\nVisual timeline:\n[0–{{seconds}} seconds] A fixed neutral frame.\n\nAudio timeline:\n[0–{{seconds}} seconds] {{sound_or_dialogue}}'
    return compose(mode, before + body, '{{physical_sound}}', '{{music_or_N/A}}', prefix,
                   before + '{{label_and_role}}', '[reference generation] {{short_task}}', '{{what_to_preserve}}')


def guide(mode):
    clock = render_timing(10)
    prefix = alignment_prefix(mode, clock['last_sampled_frame_seconds'])
    action = {
        't2va': '[Shot 1] A blue paper boat rests at the edge of a shallow pond. A breeze fills its sail.\n[Shot 2] At 00:02.000 the camera tracks beside the boat as it drifts through reflected clouds.',
        'i2va': '[Shot 1] Starting in the supplied composition, the paper boat tips gently, then floats forward. The camera tracks it at water level.',
        'l2va': '[Shot 1] A paper boat drifts toward the reeds. The camera slows to a stop on the exact supplied final composition.',
        'fl2va': '[Shot 1] From the supplied opening frame the boat follows a smooth arc through the reeds, settling into the supplied final framing.',
        'ref2va': '[Shot 1] The camera follows <Subject 1> as the paper boat crosses a sunlit pond. The folded sail stays upright. Small ripples spread behind the stern.',
        'audio': '[Shot 1]\nVisual timeline:\n[0–10 seconds] A fixed neutral frame.\n\nAudio timeline:\n[0–10 seconds] Water laps against a wooden pier. A light breeze moves the reeds.',
    }[mode]
    example = compose(mode, action, 'Soft water and wind in the reeds.', 'N/A', prefix,
                      '<Subject 1> is the blue paper boat in <Picture 1>.',
                      '[reference generation] Drifting paper boat.', 'Keep the blue paper and folded triangular sail of <Subject 1>.')
    return {'mode': mode, 'fields': REFERENCE_FIELDS if mode == 'ref2va' else BASE_FIELDS,
            'template': template(mode), 'example_prompt': example, 'example_seconds': 10,
            'example_inputs': {'t2va': [], 'i2va': ['first_frame'], 'l2va': ['last_frame'],
                               'fl2va': ['first_frame', 'last_frame'], 'ref2va': ['reference image'],
                               'audio': []}[mode],
            'placement': 'Use inputs.prompt_template for actual labels and timing. For multiple cuts use [Shot 2] At 00:02.000 ... and point the final frame at the last shot. Audio with references uses Ref2VA or audio_prepare.'}


def check(console, pid, data):
    text = data.get('prompt')
    if not isinstance(text, str) or len(text) > 60000:
        raise StudioError('Нужен текст H3 до 60 000 символов.', code='prompt_type')
    index = data.get('scene_index', 0)
    if pid is not None:
        from .storage import identifier
        pid = identifier(pid)
        actual = console.inputs(pid, index)
        mode, timing = actual['h3_mode'], actual['timing']
        counts = {k: actual[k] for k in ('picture_count', 'audio_count', 'video_count')}
    else:
        actual = {}
        mode = data.get('mode', 't2va')
        if mode not in MODES:
            raise StudioError('Неизвестный режим H3.', code='invalid_mode', supported=MODES)
        timing = render_timing(data.get('seconds', 10))
        default_images = {'i2va': 1, 'l2va': 1, 'fl2va': 2, 'ref2va': 1}.get(mode, 0)
        if data.get('audio_count') or data.get('video_count'):
            default_images = 0
        counts = dict(picture_count=data.get('picture_count', default_images),
                      audio_count=data.get('audio_count', 0), video_count=data.get('video_count', 0))
        if mode == 'audio':
            mode = 'ref2va' if any(counts.values()) else 't2va'
    fields = REFERENCE_FIELDS if mode == 'ref2va' else BASE_FIELDS
    errors, warnings = [], []
    def error(code, message, **extra):
        errors.append(dict(code=code, message=message, **extra))
    if actual and data.get('mode') not in (None, mode, 'audio'):
        error('mode_mismatch', 'Режим проекта отличается от указанного.', expected=mode)
    normalized = text.strip()
    try:
        normalized = validate_h3_prompt(text, h3_mode=mode, **counts)
    except StudioError as exc:
        missing = [key for key in fields if key not in FIELD_RE.findall(text)]
        error('missing_fields' if missing else 'prompt_format', str(exc), missing=missing)
    if FIELD_RE.findall(text) and tuple(FIELD_RE.findall(text)) != fields and not errors:
        warnings.append(dict(code='section_order', expected=fields, message='Разделы приведены к порядку H3.'))
    headings = list(FIELD_RE.finditer(normalized))
    sections = {m[1]: normalized[m.end():headings[i+1].start() if i+1 < len(headings) else None].strip()
                for i, m in enumerate(headings)}
    for name, content in sections.items():
        if not content:
            error('empty_field', 'Пустой раздел H3.', field=name)
    body = sections.get('detailed_description', sections.get('integrated_multimodal_description', ''))
    shots = list(SHOT.finditer(body))
    for pos, shot in enumerate(shots, 1):
        if shot[1] != str(pos):
            error('shot_number', 'Нарушена нумерация планов.', expected=pos, actual=shot[1])
        if pos == 1 and re.match(r'\s+At\s+[0-9]+:[0-9]{2}(?:\.[0-9]+)?(?![\d.]|\s*[ap]\.?m)', body[shot.end():], re.I):
            error('first_shot_time', 'Уберите начальную отметку времени после [Shot 1].')
        if pos > 1 and re.match(r'\s+At\s+0+:00\.000(?!\d)', body[shot.end():], re.I):
            error('shot_time', 'Следующий план должен начинаться после начала первого.', shot=pos)
        if pos > 1 and not re.match(r'\s+At\s+[0-9]+:[0-9]{2}\.[0-9]{3}(?!\d)', body[shot.end():], re.I):
            error('cut_time', 'Укажите время перехода после номера плана.', shot=pos, example='[Shot 2] At 00:02.000')
    if body and not shots:
        error('shot_missing', 'Добавьте [Shot 1] в описание действия.')
    if re.search(r'\{\{[^{}]+\}\}', normalized):
        error('placeholder', 'Заполните оставшиеся поля шаблона.')
    try:
        validate_generated_shot_clock(normalized, timing['sampled_seconds'])
    except StudioError as exc:
        error('shot_time', str(exc), duration=timing['sampled_seconds'])
    end = timing['last_sampled_frame_seconds']
    prefix = alignment_prefix(mode, end, len(shots) or 1)
    if prefix and alignment_tokens(normalized.partition('\n')[0]) != alignment_tokens(prefix):
        error('alignment', 'Замените первую строку точной привязкой для этой сцены.', expected=prefix)
    if actual.get('ref_keyframe_anchors'):
        try:
            validate_ref_keyframe_prompt(normalized, end, actual['pictures'])
        except StudioError as exc:
            error('reference_anchors', str(exc), expected=actual['ref_keyframe_anchors'])
    return {'ok': not errors, 'mode': mode, 'revision': actual.get('revision'), 'errors': errors,
            'warnings': warnings, 'expected_fields': fields, 'alignment_prefix': prefix,
            'prompt_template': template(mode, prefix, actual.get('ref_keyframe_anchors')),
            'sampled_seconds': timing['sampled_seconds'], 'normalized_prompt': normalized if not errors else None}
