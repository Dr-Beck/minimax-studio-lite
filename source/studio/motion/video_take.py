"""Submit the reviewed Motion preview through Studio's normal scene renderer."""
from ..agent_console import AgentConsole
from ..media_inputs import input_contract
from ..storage import StudioError, atomic_json, read_json, identifier, uid


def _prompt(brief, movement, labels, asset_id, *, boundary_frame=False):
    bindings = []
    motion_label = None
    for item in labels:
        label = '<' + item['label'] + '>'
        if item['asset_id'] == asset_id:
            motion_label = label
            role = 'body movement, timing, and physical contacts' if boundary_frame else 'the blocking, timing, body poses and camera path'
            bindings.append(f"{label} provides {role}.")
        else:
            bindings.append(f"{label}: {item.get('description') or item.get('role') or 'scene reference'}.")
    if motion_label is None:
        raise StudioError('Пульт не нашёл движение среди входов Ref2VA.', 409)
    if boundary_frame:
        retention = (f"Transfer the body movement, timing and contacts from {motion_label}. Preserve the real performer, "
                     "clothes, camera viewpoint, framing, and room from the supplied first frame. Keep the shot continuous "
                     "in that room. The neutral preview provides movement only. Keep the photographed scene clean and unobstructed.")
    else:
        retention = (f"Transfer the sequence, contacts, speeds and camera framing of {motion_label}. "
                     "Render a natural human performer and real furnishings.")
    return (f"subject_definitions:\n<Subject 1> is the live-action performer. {' '.join(bindings)}\n\n"
            f"summary:\n[reference generation] Human performer.\n\n"
            f"retention_analysis:\n{retention}\n\n"
            f"detailed_description:\n[Shot 1] {brief}\n{movement}\n\n"
            "overall_soundscape:\nNatural location sound synchronized with the action.\n\n"
            "non_diegetic_music:\nN/A")


def start(service, pid, data):
    from .. import motion_workspace as workspace
    from ..quick_render import dispatch
    from ..agent_console import fingerprint
    from ..author_context import request_id as request_context

    request_id = identifier(data.get('request_id') or request_context.get() or uid())
    digest = fingerprint({'project_id': pid, 'payload': {k: v for k, v in data.items() if k not in ('request_id', 'revision')}})
    receipt_path = service.store.data / 'private' / 'motion-video' / (request_id + '.json')
    with service.store.lock:
        old = read_json(receipt_path)
        if old and old.get('digest') != digest:
            raise StudioError('Этот request_id уже использован с другими параметрами.', 409)
        if old and old.get('state') == 'completed':
            return old['result']
        if old and old.get('state') == 'dispatching':
            job = next((j for j in service.jobs.values() if j.get('agent_request_id') == request_id and j.get('project_id') == pid), None)
            if not job:
                raise StudioError('Исход запуска неизвестен. Проверьте задания перед повтором.', 409, code='motion_video_uncertain')
            result = {'job_id': job['id'], 'project_id': pid, 'status': job['status'], 'reused': True}
            atomic_json(receipt_path, {**old, 'state': 'completed', 'result': result})
            return result
        effective = dict(data)
        if old:
            current = service.store.get(pid)
            if current['revision'] != old.get('last_revision'):
                raise StudioError('Проект изменился после ошибки. Прочитайте проект перед новым запуском.', 409)
            effective['revision'] = current['revision']
        project, scene = workspace._checked(service.store, pid, effective)
        index = effective.get('scene_index', 0)
        state = workspace.view(service, pid, index)
        if state['render'].get('status') != 'completed':
            raise StudioError('Сначала рассчитайте актуальный предпросмотр движения.', 409)
        token = state['render']['token']
        imported = state.get('import') or {}
        imported_duration = imported.get('duration_seconds')
        if data.get('duration') is None and type(imported_duration) in (int, float) and imported_duration > 15:
            if imported_duration > 60:
                raise StudioError('Движение длиннее 60 секунд. Выберите участок до 60 секунд перед запуском.', 409)
            brief = data.get('description', '')
            supplied = data.get('prompt')
            if not isinstance(brief, str) or (supplied is not None and (not isinstance(supplied, str) or not supplied.strip())):
                raise StudioError('Проверьте описание и промпт.')
            receipt = {'digest': digest, 'state': 'started', 'project_id': pid, 'last_revision': project['revision']}
            atomic_json(receipt_path, receipt)
            context_token = request_context.set(request_id)
            try:
                workspace.apply(service, pid, {**effective, '_long_motion_range': {'start': 0, 'end': imported_duration}})
                updated = service.store.get(pid)
                target = updated['scenes'][index]
                asset = next(a for a in updated['references'] if a.get('motion_scene_id') == target['id'])
                receipt.update(state='dispatching', last_revision=updated['revision'])
                atomic_json(receipt_path, receipt)
                from ..long_motion_worker import start as start_long
                labels = input_contract(updated, index)['labels']
                description = brief.strip() or target.get('description') or updated.get('idea') or ''
                prompt = supplied or _prompt(description, 'Follow the movement, timing and body poses shown in the motion reference.', labels, asset['id'])
                options = {'prompt': prompt}
                result = start_long(service, pid, {'revision':updated['revision'], 'scene_index':index, 'asset_id':asset['id'], **options})
                atomic_json(receipt_path, {**receipt, 'state':'completed', 'result':result})
                return result
            except Exception:
                found = next ( (j for j in service.jobs.values() if j.get('agent_request_id') == request_id and j.get('project_id') == pid), None)
                receipt.update(state='dispatching' if found else 'failed', last_revision=service.store.get(pid)['revision'])
                atomic_json(receipt_path, receipt)
                raise
            finally:
                request_context.reset(context_token)
        brief = data.get('description', '')
        if not isinstance(brief, str):
            raise StudioError('Описание кадра должно быть текстом.')
        duration = data.get('duration')
        imported = state.get('import') or {}
        imported_duration = imported.get('duration_seconds')
        if duration is None and type(imported_duration) in (int, float):
            if 2 <= imported_duration <= 15:
                duration = imported_duration
            else:
                raise StudioError('Длительность движения %.2f с. Для видео выберите подходящий фрагмент или маршрут длинного движения.' % imported_duration, 409)
        if duration is not None and (type(duration) not in (int, float) or not 2 <= duration <= 15):
            raise StudioError('Длительность видео: от 2 до 15 секунд.')
        from ..storage import legal_frames
        parent = workspace._parent(project, index, effective.get('take_id'))
        requested = duration if duration is not None else scene['duration']
        selected = next((t for t in scene.get('takes', []) if t.get('id') == effective.get('take_id')), None)
        selected_config = (selected or {}).get('config') or {}
        previously_anchored = bool(selected_config.get('boundary_parent_take_id'))
        fallback = data.get('boundary_frame_fallback', previously_anchored)
        if type(fallback) is not bool:
            raise StudioError('Некорректный выбор продолжения от кадра.')
        continuity = selected_config.get('continuity', scene.get('continuity', 'none'))
        context = selected_config.get('context_frames', scene.get('context_frames', 22))
        if parent and continuity != 'none' and legal_frames(requested, context) > 362 and not fallback:
            raise StudioError('Длительность вместе с контекстом превышает сетку H3. Можно создать видео от последнего кадра предыдущей части и макета движения.',
                              409, code='motion_context_budget', alternative={'action': 'motion_video', 'boundary_frame_fallback': True,
                                  'requested_seconds': requested, 'native_frames': legal_frames(requested),
                                  'native_seconds': legal_frames(requested) / 24})
        supplied_prompt = data.get('prompt')
        if supplied_prompt is not None and (not isinstance(supplied_prompt, str) or not supplied_prompt.strip()):
            raise StudioError('Промпт должен быть непустым текстом.')
        description = brief.strip() or scene.get('description') or project.get('idea') or ''
        movement = ('' if state.get('import') else ' '.join(s['text'] for s in state['scene'].get('segments', [])))
        if not movement:
            movement = ('Follow the movement, timing and body poses shown in the motion reference.' if state.get('import') else 'The performer picks up the phone, looks at the display and taps Play.')
        receipt = {'digest': digest, 'state': 'started', 'project_id': pid, 'last_revision': project['revision']}
        atomic_json(receipt_path, receipt)
        context_token = request_context.set(request_id)
        try:
            workspace.apply(service, pid, effective)
            project = service.store.get(pid)
            scene = project['scenes'][index]
            asset = next(a for a in project['references'] if a.get('motion_scene_id') == scene['id'])
            bindings = input_contract(project, index)['labels']
            saved = scene.get('prompt', '')
            motion = scene.setdefault('motion', {})
            previous_auto = motion.get('auto_prompt')
            if supplied_prompt is not None:
                prompt = supplied_prompt
                if not fallback: motion.pop('auto_prompt', None)
            elif saved.strip() and saved != previous_auto:
                prompt = saved
                if not fallback: motion.pop('auto_prompt', None)
            else:
                prompt = _prompt(description, movement, bindings, asset['id'], boundary_frame=fallback)
                if not fallback: motion['auto_prompt'] = prompt
            if fallback:
                from .boundary_reference import extract
                boundary = extract(service, project, index, parent)
                receipt.update(state='dispatching', last_revision=project['revision'])
                atomic_json(receipt_path, receipt)
                result = service.render(pid, index, {'revision': project['revision'],
                    'motion_boundary_asset_id': boundary['id'], 'motion_boundary_prompt': prompt,
                    **({'motion_target_take_id': effective['take_id']} if effective.get('take_id') else {}),
                    **({'scene_duration_override': duration} if duration is not None and duration != scene.get('duration') else {})})
                job = service.jobs[result['job_id']]
                job['motion_preview_token'] = token
                service.persist_job(job)
                atomic_json(receipt_path, {**receipt, 'state': 'completed', 'result': result})
                return result
            project = service.store.save(project, 'motion_video_prompt')
            receipt.update(state='dispatching', last_revision=project['revision'])
            atomic_json(receipt_path, receipt)
            # One scene can be rendered even if other scenes are not written.
            result = dispatch(AgentConsole(service), 'render', pid, {
                'revision': project['revision'], 'scene_index': index, 'prompt': prompt, 'approve_plan': False,
                **({'motion_target_take_id': effective['take_id']} if effective.get('take_id') else {}),
                **({'motion_duration': duration} if duration is not None and duration != scene.get('duration') else {})})
            job = service.jobs[result['job_id']]
            job['motion_preview_token'] = token
            service.persist_job(job)
            atomic_json(receipt_path, {**receipt, 'state':'completed', 'result':result})
            return result
        except Exception:
            found = next((j for j in service.jobs.values() if j.get('agent_request_id') == request_id and j.get('project_id') == pid), None)
            receipt['state'] = 'dispatching' if found else 'failed'
            try:
                receipt['last_revision'] = service.store.get(pid)['revision']
                atomic_json(receipt_path, receipt)
            except (OSError, StudioError):
                pass
            raise
        finally:
            request_context.reset(context_token)
