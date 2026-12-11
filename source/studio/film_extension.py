"""Append a reviewed continuation without replacing the film already shot."""
import copy
import math

from .prompt_state import bind, state as prompt_state
from .take_dependencies import uses_previous, needs_previous
from .storage import StudioError, new_scene, uid, validate_scene, read_json
from .refmods import inherit_cast, CAST_WRITER_RULES


def extend(service, project_id, payload):
    with service.store.lock:
        project = service.checked(project_id, payload)
        if project.get('workspace') in ('audio', 'clip_edit'):
            raise StudioError('Продолжение сценария доступно в разделе «Видео».', 409)
        if len(project['scenes']) == 1:
            scene=project['scenes'][0]
            choices=[t for t in scene['takes'] if t.get('status')=='completed' and not t.get('stale')]
            requested=payload.get('source_take_id')
            selected=next((t for t in choices if t['id']==requested),None) if requested else (choices[0] if not scene.get('accepted_take_id') and len(choices)==1 else None)
            if requested and not selected:
                raise StudioError('Выбранный фильм больше недоступен. Выберите готовый ролик.',409)
            if selected and scene.get('accepted_take_id')!=selected['id']:
                scene.update(accepted_take_id=selected['id'], status='accepted',
                             selection={'origin':'continuation', 'user_reviewed':False})
            from .single_film import add_single_films
            add_single_films(project, service.store.project_dir(project_id))
        for index, scene in enumerate(project['scenes']):
            take = next((t for t in scene['takes'] if t['id'] == scene.get('accepted_take_id')), None)
            if not take or take.get('status') != 'completed' or take.get('stale'):
                raise StudioError(f'Сначала выберите готовый дубль сцены {index+1}.', 409)
            if index and uses_previous(take.get('config', {})) and take.get('config', {}).get('previous_take_id') != project['scenes'][index-1]['accepted_take_id']:
                raise StudioError(f'Обновите продолжение сцены {index+1} после смены предыдущего дубля.', 409)
        if take.get('config', {}).get('generation_mode') == 'intro':
            raise StudioError('Продолжение после составного Intro пока недоступно: его контекст относится к началу исходника, а не к концу фильма.', 409)
        count, duration = payload.get('count', 1), payload.get('duration', 8)
        idea = payload.get('idea', '')
        if type(count) is not int or not 1 <= count <= 12:
            raise StudioError('За один раз можно добавить от 1 до 12 сцен. Продолжать фильм можно повторно.')
        if type(duration) not in (int, float) or not math.isfinite(duration) or not 2 <= duration <= 15:
            raise StudioError('Длина сцены продолжения: от 2 до 15 секунд.')
        if not isinstance(idea, str) or len(idea) > 20000:
            raise StudioError('Опишите продолжение текстом до 20000 знаков.')
        if payload.get('auto_render') is True and count != 1:
            raise StudioError('За один запуск создаётся только одна новая сцена.')
        continuity = {}
        if 'continuity' in payload or 'context_frames' in payload:
            candidate = new_scene(len(project['scenes']), duration)
            candidate.update({k:payload[k] for k in ('continuity','context_frames') if k in payload})
            validate_scene(candidate)
            from .render_spec import render_timing
            continuity = {k:candidate[k] for k in ('continuity','context_frames')}
            context = candidate['context_frames'] if candidate['continuity'] != 'none' else 0
            from .storage import legal_frames
            # Planning without rendering still permits Kimodo's last-frame choice.
            # Do not reduce duration or switch the actual render automatically.
            if count == 1 and payload.get('auto_render') is False and legal_frames(duration, context) > 362:
                continuity['defer_frame_choice'] = True
                context = 0
            render_timing(duration, context)
        if len(project['scenes']) == 1:
            service.store.save(project, 'single_film_ready_for_extension')
        return service.launch(project, 'plan', lambda job: worker(service, job), extra={
            'auto_render': payload.get('auto_render') is True,
            'extension': {'count': count, 'duration': duration, 'idea': idea.strip(), 'user_input': idea, **continuity},
            'project_status_before': project['status'], 'message': 'Сценарист придумывает продолжение фильма'})


def proposal(planner, project, options, cancelled):
    # Include the accepted final take as well as the earlier accepted lineage.
    project = copy.deepcopy(project)
    store = getattr(planner.settings, 'store', None)
    if store:
        for scene in project['scenes']:
            accepted = scene.get('accepted_take_id')
            saved = read_json(store.project_dir(project['id'])/'takes'/accepted/'request.json', {}) if accepted else {}
            snapshot = saved.get('scene', {}) if isinstance(saved, dict) else {}
            if not isinstance(snapshot, dict):
                snapshot = {}
            for key in ('description','control_card','prompt','generation','steps','generation_mode','keyframe_model','continuity','context_frames','quality','attention'):
                if key in snapshot:
                    scene[key] = copy.deepcopy(snapshot[key])
    # The extension follows the filmed versions, not an unrendered rewrite.
    project['plan'] = '\n\n'.join(f"{s['index']+1}. {s['title']}\n{s['description']}" for s in project['scenes'])
    context = planner.film_packet(project, len(project['scenes'])-1)
    last = project['scenes'][-1]
    take = next(t for t in last['takes'] if t['id'] == last['accepted_take_id'])
    after_keyframes = take.get('config', {}).get('generation_mode', last.get('generation_mode')) == 'keyframes'
    request = {**context, 'schema': 'studio.writer.extension.v1', 'request_id': uid(),
               'extension': options, 'last_accepted_take': {**{k:copy.deepcopy(take.get(k)) for k in ('id','prompt')}, 'control_card': last['control_card']},
               'first_new_scene_index': len(project['scenes'])}
    system = ('Write a continuation of the supplied accepted film in Russian. Return ONLY a JSON object '
              'with scenes: [{title, description, control_card: {entry_anchor, exit_anchor}}]. '
              'Return exactly extension.count NEW scenes, each lasting extension.duration seconds. '
              'Do not rewrite, repeat, replace or summarize existing scenes. Continue the last accepted '
              'take and its motion, characters and setting, following extension.idea. Each description '
              'must be concrete and shootable. Continue AFTER the accepted video ends; do not repeat '
              'its first/last image sequence. Describe entry and exit composition consistently with '
              'the accepted film and the requested transition. Never return H3 prompts or take state.')
    if project.get('refmod_cast'):
        system += '\n\n' + CAST_WRITER_RULES
    def validate(result):
        rows = result.get('scenes')
        if not isinstance(rows, list) or len(rows) != options['count']:
            raise StudioError('Сценарист вернул неверное число новых сцен. Продолжение не добавлено.', 502)
        scenes = []
        for offset, row in enumerate(rows):
            if not isinstance(row, dict) or any(not isinstance(row.get(k), str) or not row[k].strip() for k in ('title', 'description')):
                raise StudioError('В продолжении нужны название и описание каждой новой сцены.', 502)
            scene = new_scene(len(project['scenes'])+offset, options['duration'])
            scene['duration_custom'] = abs(float(options['duration']) - float(project['scene_duration'])) > 1e-9
            for key in ('quality', 'attention', 'steps', 'generation', 'face_refine'):
                if key in last:
                    scene[key] = copy.deepcopy(last[key])
            if after_keyframes:
                # Reuse the final native AV latents; reset only the FL model's
                # sampling defaults when moving to a standard Ref2VA scene.
                scene['generation'], scene['steps'] = {}, None
            scene.update(title=row['title'], description=row['description'], control_card=row.get('control_card'))
            scene.update({k:options[k] for k in ('continuity','context_frames') if k in options})
            inherit_cast(project, [scene])
            validate_scene(scene)
            timing_scene = dict(scene, continuity='none') if options.get('defer_frame_choice') else scene
            planner.scene_timing(timing_scene, scene['index'])
            scenes.append(scene)
        return scenes
    return planner.validated_call(project, 'extension', system, request, validate, cancelled)


def worker(service, job):
    project = service.store.get(job['project_id'])
    cancelled = lambda: service.cancel_events[job['id']].is_set() or service.closing.is_set()
    job.update(message='Сценарист дописывает новые сцены. Готовые дубли сохранены.')
    service.persist_job(job)
    scenes = service.writer_call(job, 'Сценарист дописывает продолжение', lambda: proposal(service.planner, project, job['extension'], cancelled))
    with service.store.lock:
        if cancelled():
            service.finish(job, 'cancelled', 'Продолжение не добавлено. Готовый фильм сохранён.')
            return
        current = service.store.get(project['id'])
        if current.get('active_job_id') != job['id'] or current['scenes'] != project['scenes']:
            raise StudioError('Фильм изменился во время подготовки продолжения. Ответ не применён.', 409)
        ready = [i for i in range(len(current['scenes'])) if prompt_state(current, i) == 'ready']
        current['pending_extension'] = {'start':len(current['scenes']), 'plan_prefix':current['plan'].rstrip()}
        if job.get('auto_render') and (len(current['scenes'])==1 or current.get('auto_film_mode')):
            current['auto_film_chain']={'scene_index':len(current['scenes'])}
        previous_scene = current['scenes'][-1]
        for scene in scenes:
            scene['user_request'] = {'text': job['extension'].get('user_input', job['extension']['idea']), 'kind': 'extension',
                                     'job_id': job['id'], 'parent_scene_id': previous_scene['id'],
                                     'parent_take_id': previous_scene.get('accepted_take_id')}
            previous_scene = scene
        current['scenes'].extend(scenes)
        current['scene_count'] = len(current['scenes'])
        if current.get('duration_mode') == 'total':
            current['total_duration'] = sum(scene['duration'] for scene in current['scenes'])
        addition = '\n\n'.join(f"{s['index']+1}. {s['title']}\n{s['description']}" for s in scenes)
        current['plan'] = current['plan'].rstrip() + '\n\n' + addition
        current.update(plan_approved=False, status='plan')
        for index in ready:
            bind(current, index, 'preserved_before_extension')
        for export in current.get('exports', []):
            export['stale'] = True
        service.store.save(current, 'film_extended')
        service.finish(job, 'completed', 'Продолжение добавлено. Проверьте новые сцены и утвердите сценарий; затем создавайте видео по одному.')
        if job.get('auto_render'):
            service.continue_requested_video(job, scenes[0]['index'])


def append_external(service, project_id, payload):
    """Append agent-authored screenplay without invoking the internal writer."""
    with service.store.lock:
        current = service.checked(project_id, payload)
        if current.get('workspace') in ('audio', 'clip_edit'):
            raise StudioError('Продолжение доступно только для фильма.', 409)
        for index, scene in enumerate(current['scenes']):
            take = next((t for t in scene['takes'] if t['id'] == scene.get('accepted_take_id')), None)
            if not take or take.get('status') != 'completed' or take.get('stale'):
                raise StudioError('Сначала пользователь должен принять все прежние сцены.', 409)
            if index and uses_previous(take.get('config', {})) and take.get('config', {}).get('previous_take_id') != current['scenes'][index-1]['accepted_take_id']:
                raise StudioError('Цепочка принятых сцен устарела.', 409)
        if take.get('config', {}).get('generation_mode') == 'intro':
            raise StudioError('Продолжение после составного Intro пока недоступно.', 409)
        rows = payload.get('scenes')
        if not isinstance(rows, list) or not 1 <= len(rows) <= 12:
            raise StudioError('Добавьте от 1 до 12 новых сцен.')
        last = current['scenes'][-1]
        after_keyframes = take.get('config', {}).get('generation_mode', last.get('generation_mode')) == 'keyframes'
        scenes = []
        for offset, row in enumerate(rows):
            if not isinstance(row, dict) or set(row) - {'title', 'description', 'duration', 'control_card'}:
                raise StudioError('Новая сцена содержит только title, description, duration, control_card.')
            if any(not isinstance(row.get(k), str) or not row[k].strip() for k in ('title', 'description')):
                raise StudioError('Нужны название и описание новой сцены.')
            duration = row.get('duration', 8)
            if type(duration) not in (int, float) or not math.isfinite(duration) or not 2 <= duration <= 15:
                raise StudioError('Длина продолжения: 2–15 секунд.')
            scene = new_scene(len(current['scenes']) + offset, duration)
            scene['duration_custom'] = abs(float(duration) - float(current['scene_duration'])) > 1e-9
            for key in ('quality', 'attention', 'steps', 'generation', 'face_refine'):
                if key in last:
                    scene[key] = copy.deepcopy(last[key])
            if after_keyframes:
                scene.update(generation={}, steps=None)
            scene.update(copy.deepcopy(row))
            inherit_cast(current, [scene])
            validate_scene(scene)
            service.planner.scene_timing(scene, scene['index'])
            scenes.append(scene)
        ready = [i for i in range(len(current['scenes'])) if prompt_state(current, i) == 'ready']
        current['pending_extension'] = {'start': len(current['scenes']), 'plan_prefix': current['plan'].rstrip()}
        current['scenes'].extend(scenes)
        current['scene_count'] = len(current['scenes'])
        if current.get('duration_mode') == 'total':
            current['total_duration'] = sum(scene['duration'] for scene in current['scenes'])
        current['plan'] = current['plan'].rstrip() + '\n\n' + '\n\n'.join(f"{s['index']+1}. {s['title']}\n{s['description']}" for s in scenes)
        current.update(plan_approved=False, status='plan')
        for index in ready:
            bind(current, index, 'preserved_before_extension')
        for export in current.get('exports', []):
            export['stale'] = True
        service.store.save(current, 'agent_film_extended')
        return service.project(project_id)
