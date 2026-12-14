"""Build a full Motion story from explicitly approved, time-sliced H3 takes.

The user project and accepted takes remain untouched. Each source interval has
its own ordinary Studio child project and H3 job; final assembly is a derivative.
"""
from __future__ import annotations
import copy
import math
import os
from pathlib import Path
import shutil
import threading
import time

from ..storage import StudioError, atomic_json, contained, identifier, uid

ACTIVE = ('queued', 'running', 'cancelling')


def _workers(service):
    if not hasattr(service, '_story_film_workers'):
        service._story_film_workers = {}
    return service._story_film_workers


def _target(project, index):
    if type(index) is not int or not 0 <= index < len(project['scenes']):
        raise StudioError('Выберите существующую сцену.')
    return project['scenes'][index]


def _state(service, pid, scene_id):
    project = service.store.get(pid)
    scene = next((x for x in project['scenes'] if x.get('id') == scene_id), None)
    if scene is None:
        raise StudioError('Сцена больше не найдена.', 404)
    return project, scene, scene.get('motion', {}).get('story_film')


def _save(service, pid, scene_id, film_id, update):
    with service.store.lock:
        p, scene, record = _state(service, pid, scene_id)
        if not record or record.get('job_id') != film_id:
            raise StudioError('Задание заменено; дальнейший запуск остановлен.', 409)
        update(record)
        service.store.save(p, 'motion_story_progress')
        return copy.deepcopy(record)


def _parts(duration, actions):
    if type(duration) not in (int, float) or not math.isfinite(duration) or duration < 2:
        raise StudioError('Укажите длительность сцены от 2 секунд.')
    count=math.ceil(duration/15)
    cuts = [0.0]
    boundaries = sorted({float(a['end']) for a in actions if isinstance(a, dict) and type(a.get('end')) in (int, float) and math.isfinite(a['end']) and 0 < a['end'] < duration})
    for i in range(1,count):
        previous=cuts[-1]; remaining_parts=count-i
        low=max(previous+2,duration-15*remaining_parts)
        high=min(previous+15,duration-2*remaining_parts)
        ideal=previous+(duration-previous)/(remaining_parts+1)
        choices=[x for x in boundaries if low <= x <= high]
        cuts.append(min(choices,key=lambda x:abs(x-ideal)) if choices else ideal)
    cuts.append(duration)
    parts = []
    for i, (start, end) in enumerate(zip(cuts, cuts[1:])):
        overlaps = []
        for action in actions:
            if not isinstance(action, dict):
                raise StudioError('Повреждён план движения.')
            a,b = action.get('start'), action.get('end')
            if any(type(x) not in (int, float) or not math.isfinite(x) for x in (a,b)) or not 0 <= a < b <= duration + .05:
                raise StudioError('Время действия выходит за пределы дорожки.')
            if a < end and b > start:
                label = action.get('description') or ''
                movement = action.get('motion_text') or ''
                text = label + (' — ' if label and movement and movement != label else '') + (movement if movement != label else '')
                if text:
                    overlaps.append(f"{max(a,start)-start:.2f}–{min(b,end)-start:.2f} с: {text}")
        parts.append({'index':i, 'start':start, 'end':end, 'duration':end-start,
                      'description':'\n'.join(overlaps), 'status':'pending'})
    return parts


def _media_duration(path):
    from ..media_inputs import probe
    data = probe(path)
    video = next((s for s in data['streams'] if s.get('codec_type') == 'video' and not s.get('disposition',{}).get('attached_pic')), None)
    if not video:
        raise StudioError('В макете нет видеодорожки.', 415)
    value = float(video.get('duration') or data.get('format',{}).get('duration') or 0)
    if not math.isfinite(value) or value <= 0:
        raise StudioError('Не удалось определить длительность макета.', 415)
    return value


def view(service, pid, scene_index=0):
    with service.store.lock:
        project = service.store.get(pid)
        target = _target(project, scene_index)
        film = copy.deepcopy(target.get('motion', {}).get('story_film') or {})
        if not film:
            return {'status':'idle','segments':[], 'history':copy.deepcopy(target.get('motion',{}).get('story_film_history',[]))}
        if film.get('status') in ACTIVE and film.get('job_id') not in _workers(service):
            film.update(status='interrupted', error='Studio закрылась. Проверьте состояние последнего задания перед продолжением.')
        # Show real job state even across a host restart, without re-submitting.
        for part in film.get('segments', []):
            child = service.jobs.get(part.get('job_id'), {})
            if not child and part.get('request_id'):
                child = next((j for j in service.jobs.values() if j.get('agent_request_id') == part['request_id']), {})
            if child:
                part['job_id'] = child.get('id')
                part['status'] = child.get('status', part.get('status'))
                part['message'] = child.get('message', '')
        value={k:film.get(k) for k in ('job_id','status','segments','output_url','reference_url','error','duration','message','titles','prompt_map_warning','prompt_map_reason','endpoint_warning') if k in film}
        value['history']=copy.deepcopy(target.get('motion',{}).get('story_film_history',[]))
        return value


def start(service, pid, data):
    from ..author_context import request_id as request_context
    from .. import motion_workspace as motion
    from ..generation_options import motion_full_steps, motion_overrides
    full_steps = motion_full_steps(data)
    if data.get('approved') is not True:
        raise StudioError('Сначала просмотрите и подтвердите актуальный макет.', 409)
    rid = identifier(data.get('request_id') or request_context.get() or uid())
    from ..agent_console import fingerprint
    request_digest=fingerprint({'project_id':pid,'payload':{k:v for k,v in data.items() if k not in ('request_id','revision')}})
    index = data.get('scene_index', 0)
    with service.store.lock:
        project = service.store.get(pid)
        target = _target(project, index)
        previous = target.get('motion', {}).get('story_film') or {}
        if previous.get('request_id') == rid or rid in previous.get('request_ids', []):
            old_digest=previous.get('request_digests',{}).get(rid) or previous.get('request_digest')
            if old_digest and old_digest != request_digest:
                raise StudioError('Этот request_id уже использован с другими параметрами.',409)
            return view(service, pid, index)
        if previous.get('status') in ACTIVE and previous.get('job_id') in _workers(service):
            current=view(service,pid,index)
            current.update(reused=True,message='Это видео уже создаётся; новое задание не запущено.')
            return current
        if type(data.get('revision')) is not int or data['revision'] != project['revision']:
            from ..storage import revision_error
            raise revision_error(project, data.get('revision'))
        motion_state = target.get('motion') or {}
        story, scene, preview = motion_state.get('story'), motion_state.get('scene'), motion_state.get('render') or {}
        if previous and previous.get('status') != 'completed':
            from ..storage import read_json
            recipe = read_json(contained(service.store.project_dir(pid),previous['manifest']))
            changed = bool(recipe and (recipe.get('motion_full_steps', False) != full_steps or recipe.get('scene') != scene or recipe.get('story') != story or previous.get('preview_token') != preview.get('token')))
            if data.get('resume') is not True and not changed:
                return view(service,pid,index)
            if data.get('resume') is not True and changed:
                recipe = None  # A new approved edit starts a separate preserved attempt.
            if recipe is None and data.get('resume') is not True:
                pass
            else:
                if not recipe or recipe.get('scene') != scene or recipe.get('story') != story or previous.get('preview_token') != preview.get('token'):
                    raise StudioError('Макет изменился после остановки. Сохранённые части доступны в истории; создайте новое видео.',409)
                for part in previous.get('segments',[]):
                    if part.get('status') == 'completed' and Path(part.get('output_path','')).is_file(): continue
                    child=service.jobs.get(part.get('job_id'),{})
                    if not child and part.get('request_id'):
                        child=next((j for j in service.jobs.values() if j.get('agent_request_id')==part['request_id']),{})
                    if part.get('status') == 'dispatching' and not child:
                        raise StudioError('Исход отправки части неизвестен. Проверьте задания движка перед повтором.',409)
                    if child and child.get('status') not in ACTIVE + ('completed',) and (child.get('submitted') or child.get('submit_started_at')):
                        raise StudioError('Часть уже отправлена в движок. Сначала восстановите её по job_id.',409,job_id=child['id'])
                previous.setdefault('request_ids',[]).append(rid)
                previous.setdefault('request_digests',{})[rid]=request_digest
                previous.update(status='queued',error='',message='Продолжение сохранённых частей')
                service.store.save(project,'motion_story_resume')
                event=threading.Event()
                thread=threading.Thread(target=_worker,args=(service,pid,target['id'],previous['job_id'],event),daemon=True,name='studio-motion-story')
                _workers(service)[previous['job_id']]={'thread':thread,'cancel':event,'project_id':pid,'scene_id':target['id']}
                thread.start()
                return view(service,pid,index)
        # Do not approve a previous preview while a newer plan, edit or render
        # is pending/failed. A same-id retry and explicit unchanged resume
        # above refer to an already approved immutable recipe.
        current=motion.view(service,pid,index)
        if current.get('render', {}).get('status') != 'completed':
            raise StudioError('Формат кадра изменился. Пересчитайте и проверьте макет.', 409)
        story_status=current.get('story_status',{}).get('status')
        generation=current.get('generation') or {}
        if story_status and story_status != 'completed':
            raise StudioError('Последний план или правка ещё не рассчитаны. Пересчитайте и просмотрите актуальный макет.',409,code='motion_preview_outdated')
        if generation and (generation.get('status') != 'completed' or
                           (generation.get('token') and generation.get('token') != preview.get('token'))):
            raise StudioError('Последний макет не готов или изменился. Пересчитайте и просмотрите его перед созданием видео.',409,code='motion_preview_outdated')
        if not isinstance(story, dict) or story.get('schema') != 'studio.motion.story.v1':
            raise StudioError('Сначала подготовьте сценарий движения.', 409)
        if not isinstance(scene, dict) or preview.get('status') != 'completed' or not preview.get('main'):
            raise StudioError('Сначала рассчитайте и просмотрите актуальный макет.', 409)
        segments=scene.get('segments')
        actions=story.get('actions')
        if not isinstance(segments,list) or not isinstance(actions,list) or len(segments)!=len(actions):
            raise StudioError('Движения и сценарий разошлись. Пересогласуйте дорожку и обновите макет.',409)
        position=0.0
        for segment,action in zip(segments,actions):
            if not isinstance(segment,dict) or not isinstance(action,dict) or segment.get('text') != action.get('motion_text'):
                raise StudioError('Движения и сценарий разошлись. Пересогласуйте дорожку и обновите макет.',409)
            seconds=segment.get('duration')
            if type(seconds) not in (int,float) or not math.isfinite(seconds) or seconds <= 0 or type(action.get('start')) not in (int,float) or type(action.get('end')) not in (int,float) or abs(action['start']-position) > 1/24 or abs(action['end']-(position+seconds)) > 1/24:
                raise StudioError('Время действий отличается от дорожки. Пересогласуйте сценарий и обновите макет.',409)
            position += seconds
        if type(story.get('duration')) not in (int,float) or abs(position-story['duration']) > 1/24:
            raise StudioError('Длительность дорожки отличается от сценария. Пересогласуйте и обновите макет.',409)
        source = contained(service.store.project_dir(pid), preview['main'])
        if not source.is_file():
            raise StudioError('Полный видеомакет не найден; пересчитайте его.', 404)
        duration = story.get('duration')
        parts = _parts(duration, story.get('actions', []))
        actual = _media_duration(source)
        if abs(actual-duration) > max(1/24+.005, .05):
            raise StudioError(f'Макет длится {actual:.2f} с, а сценарий — {duration:.2f} с. Пересчитайте макет по сохранённому сценарию.', 409)
        titles = copy.deepcopy(story.get('titles', []))
        for title in titles:
            if not isinstance(title,dict) or not isinstance(title.get('text'),str) or not title['text'].strip():
                raise StudioError('Проверьте текст титра.')
            a,b=title.get('start'),title.get('end')
            if any(type(x) not in (int,float) or not math.isfinite(x) for x in (a,b)) or not 0 <= a < b <= duration:
                raise StudioError('Проверьте время титра внутри фильма.')
        film_id=uid()
        # Pin the exact approved main view in the project, distinct from generated takes.
        assets=service.store.project_dir(pid)/'assets'; assets.mkdir(parents=True,exist_ok=True)
        reference_id=uid(); pinned=assets/(reference_id+'.mp4')
        try:
            try:
                os.link(source,pinned)
            except OSError:
                shutil.copyfile(source,pinned)
        except Exception:
            pinned.unlink(missing_ok=True)
            raise
        relative_ref=str(pinned.relative_to(service.store.project_dir(pid)))
        source_scene={k:copy.deepcopy(target[k]) for k in ('id','seed','seed_mode','steps','generation','quality','attention','face_refine','refmods','generation_mode','media') if k in target}
        if full_steps:
            source_scene.update(motion_overrides(source_scene))
        recipe={'motion_full_steps':full_steps,'story':copy.deepcopy(story),'scene':copy.deepcopy(scene), 'reference_path':relative_ref,
                'source_project':{'id':pid,'aspect_ratio':project['aspect_ratio'],'resolution_mp':project.get('resolution_mp',.6),'motion_exact_aspect':project.get('motion_exact_aspect'),
                    'references':copy.deepcopy(project.get('references',[])),'notes':project.get('notes',''),'scenes':[source_scene]},'source_index':0}
        manifest=service.store.project_dir(pid)/'motion-story'/(film_id+'.json')
        try:
            atomic_json(manifest,recipe)
            film={'job_id':film_id,'request_id':rid,'request_digest':request_digest,'status':'queued','duration':duration,'segments':parts,
                  'reference_url':f'/media/{pid}/assets/{reference_id}.mp4','reference_path':relative_ref,
                  'preview_token':preview.get('token'),'manifest':str(manifest.relative_to(service.store.project_dir(pid))),'titles':titles}
            motion_target=target.setdefault('motion',{})
            if previous:
                summary={k:copy.deepcopy(previous[k]) for k in ('job_id','status','output_url','reference_url','duration','error','segments','titles') if k in previous}
                motion_target.setdefault('story_film_history',[]).append(summary)
            motion_target['story_film']=film
            service.store.save(project,'motion_story_start')
        except Exception:
            manifest.unlink(missing_ok=True); pinned.unlink(missing_ok=True)
            raise
        event=threading.Event()
        thread=threading.Thread(target=_worker,args=(service,pid,target['id'],film_id,event),daemon=True,name='studio-motion-story')
        _workers(service)[film_id]={'thread':thread,'cancel':event,'project_id':pid,'scene_id':target['id']}
        thread.start()
    return view(service,pid,index)


def _clone_reference(store, source, target, asset, remap):
    from ..input_library import InputAsset, attach, publish
    from ..media_inputs import asset_path
    original = copy.deepcopy(asset)
    path = asset_path(store, source['id'], original)
    publish(store, original, path)
    attached = attach(store, target, InputAsset(store, original['input_id']), 'reference')
    for key in ('video_reference','reference_role','description','audio_role','speaker_asset_id'):
        if key in original: attached[key]=copy.deepcopy(original[key])
    remap[original['id']]=attached['id']
    return attached


def _make_child(service, original, source_index, story, part, reference, previous_part=None, prompt_map=None):
    from ..media_inputs import upload_asset
    from ..input_library import atomic_json as write_asset
    from ..clip_edit import reference_roles
    from .video_take import _prompt
    from ..agent_console import AgentConsole
    store=service.store
    base=original['scenes'][source_index]
    def without_titles(text):
        text=str(text or '')
        for title in story.get('titles',[]):
            literal=title.get('text','') if isinstance(title,dict) else ''
            if literal: text=text.replace(literal,'[exact lettering added in final overlay]')
        return text
    text=without_titles(story.get('visual_description') or '') + '\n' + without_titles(part['description'])
    with store.lock:
        child=store.prepare_create({'title':f"Motion · часть {part['index']+1}", 'idea':text or story.get('brief',''),
                            'scene_count':1,'scene_duration':part['duration'],
                            'aspect_ratio':original['aspect_ratio'],'resolution_mp':original.get('resolution_mp',.6)})
        if original.get('motion_exact_aspect'): child['motion_exact_aspect'] = original['motion_exact_aspect']
        child['motion_story_source']={'project_id':original['id'],'scene_id':base['id'],'part':part['index']}
        child=store.save(child, 'create')
    scene=child['scenes'][0]
    for key in ('seed','seed_mode','steps','generation','quality','attention','face_refine','refmods'):
        if key in base: scene[key]=copy.deepcopy(base[key])
    scene.update(description=text or story.get('brief',''),continuity='none',generation_mode='standard')
    user_endpoints = (base.get('media') or {}) if base.get('generation_mode') == 'keyframes' else {}
    slots = ([('first_frame', user_endpoints['first_frame'])] if previous_part is None and user_endpoints.get('first_frame') else [])
    if part.get('is_final') and user_endpoints.get('last_frame'):
        slots.append(('last_frame', user_endpoints['last_frame']))
    from ..resolution import matches_aspect
    deferred_slots = [(slot, endpoint) for slot, endpoint in slots
                      if not matches_aspect(endpoint.get('width', 0), endpoint.get('height', 0), original['aspect_ratio'])]
    slots = [(slot, endpoint) for slot, endpoint in slots if (slot, endpoint) not in deferred_slots]
    if previous_part is not None or slots:
        scene.update(generation_mode='keyframes', keyframe_model='ref2va')
    roles=reference_roles(original); remap={}
    for asset in original.get('references', []):
        if asset.get('motion_scene_id') or asset.get('reference_scene_id') not in (None, base['id']):
            continue
        attached=_clone_reference(store,original,child,asset,remap)
        role=roles.get(asset['id'],{})
        if isinstance(role,dict) and role.get('description'): attached['description']=role['description']
        child['references'].append(attached)
    for asset in child['references']:
        if asset.get('speaker_asset_id'):
            asset['speaker_asset_id']=remap.get(asset['speaker_asset_id'],asset['speaker_asset_id'])
        write_asset(store.project_dir(child['id'])/'assets'/(asset['id']+'.json'),asset)
    child=store.save(child,'motion_story_child')
    if slots or deferred_slots:
        from ..media_inputs import asset_path
        for slot, endpoint in slots + deferred_slots:
            path = asset_path(store, original['id'], endpoint)
            as_reference = (slot, endpoint) in deferred_slots
            upload_asset(store, child['id'], child['revision'], path.read_bytes(), path.name,
                         'reference' if as_reference else slot, scene_index=None if as_reference else 0,
                         description=endpoint.get('description', '') or ('Пользовательский кадр: пропорции отличаются от формата фильма' if as_reference else ''))
            child = store.get(child['id'])
        if deferred_slots:
            child['motion_story_source']['endpoint_notice'] = 'Кадр с другими пропорциями добавлен как референс без обрезки; точная привязка к краю не применена.'
            child = store.save(child, 'motion_story_endpoint_notice')
    if previous_part is not None:
        previous_project = store.get(identifier(previous_part.get('child_project_id')))
        previous_take = identifier(previous_part.get('take_id'))
        expected_video = contained(store.project_dir(previous_project['id']), f'takes/{previous_take}/video.mp4')
        if previous_part.get('status') != 'completed' or not expected_video.is_file() or Path(previous_part.get('output_path', '')).resolve() != expected_video.resolve():
            raise StudioError('Предыдущая готовая часть недоступна. Восстановите её перед продолжением.', 409)
        from ..scene_memory import _frame
        source = {'scene_id': previous_project['scenes'][0]['id'], 'scene_index': part['index'] - 1,
                  'take_id': previous_take}
        boundary_frames = round(previous_part['end'] * 24) - round(previous_part['start'] * 24)
        frame = _frame(store, previous_project, source, recent=True, boundary_frames=boundary_frames)
        frame_path = contained(store.project_dir(previous_project['id']) / 'assets', frame['filename'])
        anchor = upload_asset(store, child['id'], child['revision'], frame_path.read_bytes(), frame_path.name,
                     'first_frame', scene_index=0,
                     description='The actual final frame of the previous part: continue this performer, costume and location; follow the current movement video for subsequent body motion and camera.')
        child = store.get(child['id'])
        child['motion_story_source']['previous'] = {'project_id': previous_project['id'], 'take_id': previous_take,
            'anchor_asset_id': anchor['id'], **frame['memory_source']}
        child = store.save(child, 'motion_story_anchor')
    asset=upload_asset(store,child['id'],child['revision'],reference,reference.name,'reference',
                       description='Use this exact section of the movement video for the performer and camera.',
                       video_edit={'start':part['start'],'end':part['end'],'role':'motion','include_audio':False})
    child=store.get(child['id'])
    inputs=AgentConsole(service).inputs(child['id'],0)
    from .film_prompt import build as build_film_prompt
    prompt=build_film_prompt(story,part,inputs['labels'],asset['id'],prompt_map)
    return child, prompt, asset


def _worker(service,pid,scene_id,film_id,cancel):
    from ..agent_console import AgentConsole
    from ..quick_render import dispatch
    from ..author_context import request_id as request_context
    try:
        with service.store.lock:
            p, target, film = _state(service,pid,scene_id)
            from ..storage import read_json
            recipe=read_json(contained(service.store.project_dir(pid),film['manifest']))
            if not isinstance(recipe,dict): raise StudioError('Манифест задания отсутствует.',409)
            story=copy.deepcopy(recipe['story']); original=copy.deepcopy(recipe['source_project'])
            source_index=recipe['source_index']; reference=contained(service.store.project_dir(pid),recipe['reference_path'])
        if 'prompt_map' not in recipe:
            if cancel.is_set() or service.closing.is_set(): raise InterruptedError('Сборка остановлена.')
            from .film_prompt import prepare
            prompt_map = prepare(service, story, film['segments'], cancelled=cancel.is_set)
            if cancel.is_set() or service.closing.is_set(): raise InterruptedError('Сборка остановлена.')
            recipe['prompt_map'] = prompt_map
            atomic_json(contained(service.store.project_dir(pid),film['manifest']),recipe)
            if prompt_map.get('warning'):
                _save(service,pid,scene_id,film_id,lambda row:row.update(prompt_map_warning=prompt_map['warning'],prompt_map_reason=prompt_map.get('reason','')))
        for index in range(len(film['segments'])):
            if cancel.is_set() or service.closing.is_set(): raise InterruptedError('Сборка остановлена.')
            with service.store.lock:
                current,target,state=_state(service,pid,scene_id)
                if target.get('motion',{}).get('scene') != recipe['scene'] or target.get('motion',{}).get('story') != story:
                    raise StudioError('Дорожка изменилась. Готовые части сохранены; запустите новый фильм после просмотра.',409)
                part=copy.deepcopy(state['segments'][index])
                part['is_final'] = index == len(state['segments']) - 1
            if part.get('status') == 'completed' and Path(part.get('output_path','')).is_file():
                continue
            existing=service.jobs.get(part.get('job_id'),{})
            if not existing and part.get('request_id'):
                existing=next((j for j in service.jobs.values() if j.get('agent_request_id')==part['request_id']),{})
            if existing and existing.get('status') in ACTIVE + ('completed',):
                child_job=existing['id']
                _wait_child(service,pid,scene_id,film_id,index,child_job,cancel)
                continue
            if part.get('status') == 'dispatching' and not existing:
                raise StudioError('Исход отправки части неизвестен; повторный запуск остановлен.',409)
            if existing and (existing.get('submitted') or existing.get('submit_started_at')):
                raise StudioError('Часть уже отправлена. Сначала восстановите её по job_id.',409,job_id=existing['id'])
            previous_part = copy.deepcopy(state['segments'][index-1]) if index else None
            child, prompt, asset = _make_child(service,original,source_index,story,part,reference,previous_part,recipe['prompt_map'])
            attempt=len(part.get('attempts',[]))
            request_id=film_id+'_'+str(index)+'_'+str(attempt)
            def reserve(row):
                part=row['segments'][index]
                notice=child.get('motion_story_source',{}).get('endpoint_notice')
                if notice: row['endpoint_warning']=notice
                part.pop('job_id',None)
                part.setdefault('attempts',[]).append({'child_project_id':child['id'],'request_id':request_id,'status':'dispatching'})
                part.update(status='dispatching',child_project_id=child['id'],request_id=request_id,reference_asset_id=asset['id'])
            _save(service,pid,scene_id,film_id,reserve)
            token=request_context.set(request_id)
            try:
                result=dispatch(AgentConsole(service),'render',child['id'],{'revision':child['revision'],'scene_index':0,'prompt':prompt,'approve_plan':False})
            except Exception:
                known=next((j for j in service.jobs.values() if j.get('agent_request_id')==request_id),None)
                def mark_error(row):
                    part=row['segments'][index]
                    part['attempts'][-1]['status']='submitted' if known else 'failed_before_submission'
                    part['status']='running' if known else 'failed_before_submission'
                    if known: part['job_id']=known['id']; part['attempts'][-1]['job_id']=known['id']
                _save(service,pid,scene_id,film_id,mark_error)
                raise
            finally:
                request_context.reset(token)
            child_job=result['job_id']
            def mark_running(row):
                row.update(status='running',message=f'Создаётся часть {index+1} из {len(row["segments"])}')
                part=row['segments'][index]
                part['attempts'][-1].update(job_id=child_job,status='submitted')
                part.update(job_id=child_job,status='running')
            _save(service,pid,scene_id,film_id,mark_running)
            _wait_child(service,pid,scene_id,film_id,index,child_job,cancel)
        _save(service,pid,scene_id,film_id,lambda row:row.update(status='running',message='Собирается полный фильм'))
        with service.store.lock:
            _,_,current=_state(service,pid,scene_id)
            snapshot=copy.deepcopy(current)
        result=_assemble(service,pid,snapshot,cancel)
        _save(service,pid,scene_id,film_id,lambda row:row.update(status='completed',output_url=result,message='Полное видео готово'))
    except Exception as exc:
        status='cancelled' if cancel.is_set() else 'interrupted' if service.closing.is_set() else 'failed'
        try:
            _save(service,pid,scene_id,film_id,lambda row:row.update(status=status,error=str(exc)[:2000]))
        except (StudioError,OSError): pass
    finally:
        with service.store.lock: _workers(service).pop(film_id,None)


def _wait_child(service,pid,scene_id,film_id,index,child_job,cancel):
    while True:
        if cancel.is_set() or service.closing.is_set():
            job=service.jobs.get(child_job,{})
            if job.get('status') in ACTIVE and job.get('owned') is True:
                service.cancel(child_job)
            raise InterruptedError('Сборка остановлена. Готовые дубли сохранены.')
        job=service.jobs.get(child_job)
        if not job: raise StudioError('Состояние дочернего задания неизвестно; повторный запуск не выполнялся.',409)
        if job.get('status') == 'completed': break
        if job.get('status') not in ACTIVE:
            raise StudioError(job.get('message') or 'Часть фильма не завершена.',409)
        cancel.wait(.5)
    from ..job_status import output
    artifact=output(service,job)
    if not artifact.get('output_path'):
        raise StudioError('Готовое задание не предоставило файл дубля.',409)
    _save(service,pid,scene_id,film_id,lambda row: row['segments'][index].update(status='completed',take_id=job.get('result_take_id') or job.get('take_id'),output_path=artifact['output_path'],download_url=artifact['download_url']))

def cancel(service,pid,data):
    with service.store.lock:
        project=service.store.get(pid); scene=_target(project,data.get('scene_index',0))
        record=scene.get('motion',{}).get('story_film') or {}
        worker=_workers(service).get(record.get('job_id'))
        if worker:
            worker['cancel'].set();record['status']='cancelling';service.store.save(project,'motion_story_cancel')
        else:
            for part in record.get('segments',[]):
                job=service.jobs.get(part.get('job_id'),{})
                if not job and part.get('request_id'):
                    job=next((j for j in service.jobs.values() if j.get('agent_request_id')==part['request_id']),{})
                if job.get('owned') is True and job.get('status') in ACTIVE:
                    service.cancel(job['id'])
            if record.get('status') in ACTIVE:
                record['status']='cancelled';service.store.save(project,'motion_story_cancel')
        return view(service,pid,data.get('scene_index',0))


def shutdown(service):
    with service.store.lock:
        workers=list(_workers(service).values())
        for worker in workers: worker['cancel'].set()
    for worker in workers: worker['thread'].join()


def _filter_path(path):
    # FFmpeg filter scripts have their own colon and quote escaping.
    return str(Path(path).resolve()).replace('\\','/').replace(':',r'\:').replace("'",r"\'")


def _assemble(service, pid, film, cancel):
    """Use Studio's canonical PCM assembly plan; leave original takes intact."""
    from fractions import Fraction
    from ..assembly_plan import pcm_concat_plan
    from ..media_inputs import probe, run_media
    folder=service.store.project_dir(pid)
    output_dir=folder/'exports'; output_dir.mkdir(parents=True,exist_ok=True)
    work=output_dir/(film['job_id']+'-work'); work.mkdir(parents=True,exist_ok=True)
    output=output_dir/(film['job_id']+'.mp4')
    temp=work/'final.mp4'
    try:
        sources=[];videos=[]; audio_policy=[]; audio_lengths=[]
        for i,part in enumerate(film['segments']):
            if cancel.is_set() or service.closing.is_set(): raise InterruptedError('Сборка остановлена.')
            video=Path(part['output_path'])
            if not video.is_file(): raise StudioError('Файл готовой части больше не найден.',404)
            info=probe(video)
            vs=next((s for s in info['streams'] if s.get('codec_type')=='video' and not s.get('disposition',{}).get('attached_pic')),None)
            aud=next((s for s in info['streams'] if s.get('codec_type')=='audio'),None)
            if not vs: raise StudioError('В одной из готовых частей нет видео.',415)
            fps=float(Fraction(vs.get('avg_frame_rate') or vs.get('r_frame_rate') or '24/1'))
            native=int(vs.get('nb_frames') or round(float(vs.get('duration') or info['format']['duration'])*fps))
            if fps <= 0 or native <= 0: raise StudioError('Не удалось определить кадры готовой части.',415)
            # Studio master uses a 24-fps reference clock. Convert count faithfully.
            native24=max(1,round(native*24/fps))
            frames=round(part['end']*24)-round(part['start']*24)
            pcm=work/(f'audio-{i}.wav')
            if aud:
                args=['ffmpeg.exe','-y','-v','error','-nostdin','-i',video,'-map','0:a:0','-ar','48000','-ac','2','-c:a','pcm_s16le',pcm]
                audio_policy.append('decoded original audio')
            else:
                args=['ffmpeg.exe','-y','-v','error','-nostdin','-f','lavfi','-i','anullsrc=r=48000:cl=stereo','-t',native24/24,'-c:a','pcm_s16le',pcm]
                audio_policy.append('source has no audio')
            run_media(args,root=service.store.root,timeout=7200,cancelled=cancel.is_set)
            pcm_info=probe(pcm)
            pcm_duration=float(pcm_info.get('format',{}).get('duration') or 0)
            if pcm_duration <= 0: raise StudioError('Не удалось прочитать звук части.',415)
            audio_lengths.append(pcm_duration)
            sources.append({'meta':{'width':int(vs['width']),'height':int(vs['height']),'frames':native24},
                            'target_frames':frames,'pcm':pcm,'take_id':part.get('take_id')})
            videos.append(video)
        plan=pcm_concat_plan(sources,videos,24)
        filters=plan['filters']
        # Fit the complete decoded audio to the video clock before the normal
        # Studio assembly tempo; this avoids cutting speech on longer audio.
        from ..assembly_plan import atempo_chain
        for i,(source,seconds) in enumerate(zip(sources,audio_lengths)):
            base_seconds=source['meta']['frames']/24
            if abs(seconds-base_seconds) > 1/48000:
                needle=f'[{2*i+1}:a]aresample=48000,'
                filters[2*i+1]=filters[2*i+1].replace(needle,needle+atempo_chain(seconds/base_seconds)+',',1)
        if film.get('titles'):
            font=Path(os.environ.get('WINDIR', 'C:/Windows'))/'Fonts'/'arial.ttf'
            if not font.is_file():
                raise StudioError('Не найден шрифт для титра. Укажите доступный шрифт в настройках системы.',409)
            filters[-1]=filters[-1].replace('[vout][aout]','[vbase][aout]')
            current='vbase'
            for i,title in enumerate(film['titles']):
                textfile=work/(f'title-{i}.txt');textfile.write_text(title['text'],encoding='utf-8')
                out='vout' if i==len(film['titles'])-1 else f'vt{i}'
                filters.append(f"[{current}]drawtext=fontfile='{_filter_path(font)}':textfile='{_filter_path(textfile)}':expansion=none:fontcolor=white:fontsize=h/18:box=1:boxcolor=black@0.55:boxborderw=12:x=(w-text_w)/2:y=h-text_h-h/12:enable='between(t,{float(title['start']):.6f},{float(title['end']):.6f})'[{out}]")
                current=out
        graph=work/'filters.txt';graph.write_text(';\n'.join(filters),encoding='utf-8')
        args=['ffmpeg.exe','-y','-v','error','-nostdin']
        for item in plan['inputs']: args += ['-i',item]
        args += ['-filter_complex',';'.join(filters),'-map','[vout]','-map','[aout]',
                 '-c:v','libx264','-crf','18','-pix_fmt','yuv420p','-c:a','aac','-movflags','+faststart',temp]
        run_media(args,root=service.store.root,timeout=7200,cancelled=cancel.is_set)
        result=probe(temp)
        out_duration=float(result.get('format',{}).get('duration') or 0)
        if abs(out_duration-plan['duration']) > .08 or not any(s.get('codec_type')=='audio' for s in result.get('streams',[])):
            raise StudioError('Собранный файл не прошёл проверку длительности и звука; исходные части сохранены.',409)
        os.replace(temp,output)
        atomic_json(work/'verification.json',{'duration':out_duration,'target_frames':plan['canonical_frames'],
            'audio':audio_policy,'audio_processing':'PCM 48 kHz, tempo adjustment to clip clock, AAC export',
            'titles':film.get('titles',[]),'source_take_ids':[x.get('take_id') for x in film['segments']]})
        return f'/media/{pid}/exports/{film["job_id"]}.mp4'
    finally:
        for i in range(len(film['segments'])):
            (work/(f'audio-{i}.wav')).unlink(missing_ok=True)
        temp.unlink(missing_ok=True)
