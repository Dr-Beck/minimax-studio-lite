"""Compact feature evidence from frozen job/take data, never editable scene forms."""


def features(job, take=None):
    take = take or {}
    config = take.get('config', {})
    spec = config.get('render_spec', {})
    profile = spec.get('generation_profile', {})
    result = []
    running = job.get('status') in ('queued', 'running', 'cancelling')
    sampled = bool(job.get('sampling_started'))
    face_only = bool(job.get('face_only'))

    def add(key, label, state, detail):
        result.append({'key': key, 'label': label, 'state': state, 'detail': detail})

    if not face_only and profile.get('pipeline') == 'deno_7_1':
        memory = job.get('memory_optimization') or config.get('memory_optimization') or {}
        mode = memory.get('mode')
        if mode == 'accelerated':
            add('opt', 'OPT+', 'active' if running else 'done', 'Ускорение на GPU включено: запас видеопамяти проверен.')
        elif mode == 'economical':
            add('opt', 'OPT', 'neutral', 'Экономный режим: ускорение не требуется или недостаточно запаса видеопамяти. Генерация продолжается.')
        else:
            add('opt', 'OPT', 'pending' if running else 'unknown', 'Автоматический выбор видеопамяти; включение ускорения пока не подтверждено.')
    if config.get('face_refine') or config.get('face_refine_skipped') or job.get('face_refine') or face_only:
        face = take.get('face_refine') or config.get('face_refine_skipped') or {}
        state = 'done' if face.get('status') == 'completed' else 'skipped' if face.get('status') in ('skipped', 'no_face') else 'active' if running and job.get('phase') == 'face_refine' else 'pending' if running else 'unknown'
        add('face', 'FACE', state, face.get('message') or 'Коррекция лица: ' + {'done': 'обработка завершена.', 'skipped': 'пропущена.', 'active': 'выполняется.', 'pending': 'запланирована после генерации.', 'unknown': 'результат не подтверждён.'}[state])
    replacement = config.get('clip_replacement') or job.get('clip_replacement') or {}
    clip_result = take.get('clip_result') or {}
    # Report the frozen request/result for this job; global enablement alone is
    # not proof that the color correction was actually applied.
    color_enabled = replacement.get('auto_color') if 'auto_color' in replacement else spec.get('bookend_auto_color')
    if type(color_enabled) is bool:
        color = clip_result.get('color_match') or (take.get('composite') or {}).get('color_match') or {}
        status = color.get('status')
        if not color_enabled:
            state, detail = 'neutral', 'Автоцвет выключен для этого задания.'
        else:
            state = 'done' if status in ('corrected', 'matched') else 'skipped' if status in ('skipped', 'disabled', 'protected') else 'active' if running and 'цвет' in job.get('stage', '').lower() else 'pending' if running else 'unknown'
            detail = {'corrected': 'Цвет и яркость согласованы с исходником.', 'matched': 'Цвет уже совпадает: поправка не нужна.', 'skipped': color.get('reason') or 'Коррекция цвета пропущена.', 'protected': color.get('reason') or 'Исходные пиксели вне маски сохранены.', 'disabled': 'Коррекция цвета выключена.'}.get(status, 'Автоцвет включён и выполняется.' if state == 'active' else 'Автоцвет включён и запланирован при сборке.' if state == 'pending' else 'Автоцвет был включён; результат коррекции не подтверждён.')
        label = ('C-CORRECT · Автоцвет выключен' if not color_enabled else
                 'C-CORRECT · Цвет скорректирован' if status == 'corrected' else
                 'C-CORRECT · Цвет совпадает' if status == 'matched' else
                 'C-CORRECT · Автоцвет пропущен' if state == 'skipped' else
                 'C-CORRECT · Автоцвет включён')
        add('color', label, state, detail)
    if not face_only:
        extra = profile.get('extra_lora')
        if extra or profile.get('lora'):
            state = 'active' if running and sampled else 'done' if job.get('status') == 'completed' else 'pending' if running else 'unknown'
            adapters = []
            if profile.get('lora'):
                adapters.append('Ускоряющая LoRA: ' + str(profile['lora']) + ' ×' + str(profile.get('lora_strength', '')))
            for item in profile.get('extra_loras', [extra] if extra else []):
                adapters.append('Дополнительная LoRA: ' + str(item.get('name', '')) + ' ×' + str(item.get('strength', '')))
            add('lora', 'LoRA', state, '; '.join(adapters) + ('. Подключена к генерации.' if sampled else '. Сохранена в запросе.'))
        mods = (spec.get('input_contract') or {}).get('refmods') or []
        if mods:
            state = 'active' if running and sampled else 'done' if job.get('status') == 'completed' else 'pending' if running else 'unknown'
            add('mod', 'MOD' + (f' ×{len(mods)}' if len(mods) > 1 else ''), state,
                'Моды персонажей: ' + ', '.join(str(m.get('name', 'Персонаж')) for m in mods) + ('. Подключены к генерации.' if sampled else '. Сохранены в запросе.'))
    if not face_only and (replacement or spec.get('generation_mode') in ('intro', 'outro')):
        composite = take.get('composite') or {}
        verified = bool(clip_result.get('geometry')) or bool(composite.get('boundary_reconstruction_frames'))
        state = 'done' if verified else 'skipped' if composite.get('boundary_policy') == 'hard-splice' else 'pending' if running else 'unknown'
        add('seam', 'SEAM', state, 'Согласование геометрии и сглаживание стыка: ' + {'done': 'сборка подтверждена; визуальную плавность оцените в ролике.', 'skipped': 'смешивание границы не применялось.', 'pending': 'запланировано при сборке.', 'unknown': 'результат не подтверждён.'}[state])
    return result
