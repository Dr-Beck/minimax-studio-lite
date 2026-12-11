"""Prepare a user-authored story for the existing free-motion preview."""
import copy
import json
import math
import re
import threading

from ..storage import StudioError, uid
from .from_text import validate_segments
from .prompt_rules import TECHNIQUE


def _call_motion_writer(service, system, request):
    # These explicit Motion commands request the configured writer. Keep this
    # authorization within the call and its worker thread, even on failure.
    from ..director_context import writer_authorized
    token=writer_authorized.set(True)
    try:
        return service.planner.call(system,request,cancelled=service._motion_shutdown.is_set)
    finally:
        writer_authorized.reset(token)

STORY_RULES = TECHNIQUE.replace(
    'Each segment must be 0.2 to 10 seconds and there can be at most 8 segments in Studio.',
    'Each segment must be 0.2 to 10 seconds; Studio partitions the full timeline into successive Kimodo jobs.'
) + '''
Create a motion preview plan from the user's entire brief. Return only a JSON object:
{"visual_description":"complete visual intent for final H3", "actions":[{"description":"действие на русском языке"}],
 "segments":[{"text":"English physical motion caption","duration":5}],
 "camera_points":[{"time":0,"eye":[0,1.4,3],"target":[0,1,0]}], "camera_follow":true,
 "prop":{"type":"none"}, "titles":[{"text":"exact user text","start":1,"end":3}],
 "changed_fields":["segments","camera_points","prop","timing","titles"], "changed_actions":[0], "action_mapping":[0,null,1]}.
First work out the ordered physical beats in the user's brief, then write the JSON plan. Give each meaningful physical phase or gesture its own segment: one matching short Russian action description and one short English body-motion caption, in the same order. Do not combine successive independent transitions into one caption. Synchronized body parts belonging to one coordinated gesture may share a segment, as can a stable starting posture or pose held during that gesture; camera movement, background and clothing are separate from body-motion captions. Do not invent requested actions. For example, if all are requested: stand; crouch; rise fully to straight legs; raise both arms while bending the torso moderately backwards as one coordinated gesture; lift a leg; hold the pose during the camera orbit are separate beats. Complete standing before raising arms and bending. This is an example, not a mandatory script. Apply the same decomposition when revising requested actions, preserving unrelated authored actions and staging.
Write each entire action description and visual_description in natural Russian for the user; keep English only in the separate physical-motion captions, apart from familiar names or terms in Russian text. Timing and motion_text are calculated by Studio from the segments. Each motion segment is 0.2 to 10 seconds; their total must exactly match the requested duration. Allocate time across the actual beats, including holds where appropriate. If a hold must exceed 10 seconds, continue it in another segment. Choose a feasible segment count for the requested duration; do not add artificial actions solely to reach an extra segment. Do not merge or discard actions to fit one Kimodo job: Studio can process the ordered plan in successive jobs. 30 fps quantization applies.
For a new plan, changed_fields, changed_actions and action_mapping are not needed. They are used only when editing a previous story.
Use actual camera positions in metres (Y up, subject initially at origin), with eye and target; put close-up near feet and target low if requested, make rear/front and full-body views distinct when requested, and specify moving cameras with multiple timed points. Camera coordinates are proposed staging, not observations of generated motion. Rendered subject may move: results need visual review.
Set camera_follow true for normal subject-relative staging, including close-ups and orbits. Set it false only when the user explicitly requests a fixed world camera or the subject intentionally exits the frame. With tracking, eye and target are translated together by the subject's horizontal motion from the first frame.
Anchor camera point times to the actual start and end boundaries of the relevant actions. For an orbit, use intermediate key points along an arc at an approximately constant radius; do not specify just opposite endpoints or send the camera through the body. For a 360-degree orbit include both sides and a return to the starting view. Preserve requested waist-up versus full-body framing. Camera direction belongs in camera_points, not in the English body-motion captions.
Only select chair when the user needs a chair; otherwise none. Supported props are none and chair; do not pretend other props are present in the neutral preview. Titles must exactly quote the user and only use timing requested by the user, including relative timing such as at the end; never invent a title. Never invent a title or timing. Preserve all requested visual details in visual_description. When an instruction edits an existing plan, return changed_fields containing only requested scene properties; if timing changes include timing; changed_actions lists zero-based NEW action indices explicitly changed. For insertion/removal, action_mapping contains one item per NEW action: the corresponding zero-based OLD action index, or null for an inserted action. Keep order, never reuse an old index. Preserve timing boundaries for unrelated actions where possible, and preserve all other actions, camera, and prop. If title is changed or removed, include titles in changed_fields; quote exact title text from either brief or instruction. Return the full plan and applicable edit metadata, JSON only.
'''


def _number(x):
    return type(x) in (int, float) and math.isfinite(x)


def _index_value(value):
    # Numeric JSON strings retain the schema's zero-based meaning.
    if isinstance(value,str) and re.fullmatch(r'0|[1-9][0-9]*',value):
        return int(value)
    return value


def _edit_guide(previous):
    """Make ordered, zero-based edit targets explicit without interpreting the user."""
    return {
        'старые_действия': [
            {'индекс': i, 'начало': a.get('start'), 'конец': a.get('end'), 'действие': a.get('description')}
            for i, a in enumerate(previous.get('actions', [])) if isinstance(a, dict)
        ],
        'правила': [
            'Прочитай уточнение пользователя и разложи каждую явно разделённую фазу на отдельные соседние действия и отдельные segments.',
            'Одновременно выполняемые части одной фазы оставь вместе. Не дели действие только из-за слова «и».',
            'Сохрани прочие действия и ручную камеру. Для вставленного действия укажи null в action_mapping; для изменённых новых действий укажи их индексы в changed_actions.',
            'Верни полный обновлённый план с общей прежней длительностью. Индексы начинаются с нуля.',
            'Пример ниже показывает только форму сопоставления; не добавляй его действия, если пользователь их не просил.',
        ],
        'пример_разбиения': {
            'было': ['Приседает', 'Встаёт, поднимает руки и прогибается', 'Поднимает ногу'],
            'уточнение': 'встать надо отдельно а прогунться и руки поднять это одним дублем',
            'стало': ['Приседает', 'Полностью встаёт', 'Одновременно поднимает руки и прогибается', 'Поднимает ногу'],
            'action_mapping': [0, 1, None, 2], 'changed_actions': [1, 2], 'changed_fields': ['segments', 'timing'],
        },
    }


def _russian_action(row, index):
    # Only explicit action-description fields are considered; never translate or
    # use the English Kimodo caption as a substitute for the author's label.
    def valid(value):
        return isinstance(value,str) and bool(value.strip()) and len(value)<=6000 and re.search(r'[А-Яа-яЁё]',value) is not None
    if isinstance(row,dict) and valid(row.get('description')):
        return row['description'].strip()
    values = [row] if isinstance(row, str) else ([row[k] for k in ('text', 'name', 'описание') if k in row] if isinstance(row, dict) else [])
    russian = []
    for value in values:
        if not valid(value):
            continue
        value = value.strip()
        if value not in russian:
            russian.append(value)
    if len(russian) != 1:
        raise _ActionDescriptionError(f'Действие {index + 1}: требуется одно однозначное русское описание')
    return russian[0]


def _mixed_auto_label(value):
    # A few English terms or names are normal. Ask only about a conspicuous
    # English phrase with a grammatical word, not isolated Latin tokens.
    words=re.findall(r'(?<![A-Za-z])[a-z]+(?![A-Za-z])',value)
    return len(words)>=3 and any(word in {'the','with','while','and','as','at','on','from','into','is','are'} for word in words)


def _improve_auto_labels(service, story, candidate, editing):
    actions=story['actions']
    if editing:
        changed=candidate.get('changed_actions',[])
        if isinstance(changed,(int,str)) and not isinstance(changed,bool):changed=[changed]
        changed={_index_value(x) for x in changed} if isinstance(changed,list) else set()
        mapping=candidate.get('action_mapping')
        if mapping is None:mapping=list(range(len(actions)))
        eligible={i for i in range(len(actions)) if i in changed or mapping[i] is None}
    else:
        eligible=set(range(len(actions)))
    for i in sorted(eligible):
        original=actions[i]['description']
        if not _mixed_auto_label(original):continue
        try:
            result=_call_motion_writer(service,
                'Rewrite this one UI action label in natural Russian, preserving meaning and proper names. Return only JSON {"description":"..."}. Do not add actions or camera instructions.',
                json.dumps({'description':original},ensure_ascii=False))
            replacement=_russian_action(result,i)
            if not _mixed_auto_label(replacement):actions[i]['description']=replacement
        except Exception:
            # A label-quality suggestion must not stop a valid motion plan.
            pass


class _ActionDescriptionError(ValueError):
    pass


class _CameraError(ValueError):
    pass


def _candidate_projection(candidate):
    """Only the motion-plan contract is sent back to the selected writer."""
    if not isinstance(candidate,dict):return candidate
    keys=('visual_description','actions','segments','camera_points','camera_follow','prop','titles','changed_fields','changed_actions','action_mapping')
    fields={'actions':('description','text','name','описание'), 'segments':('text','duration'),
            'camera_points':('time','eye','target'), 'prop':('type','anchor','position','yaw_degrees','seat_height'),
            'titles':('text','start','end')}
    def project(value, allowed):
        if isinstance(value,list):return [project(v,allowed) for v in value]
        if isinstance(value,dict):return {k:value[k] for k in allowed if k in value}
        return value
    return {k:project(candidate[k],fields[k]) if k in fields else candidate[k] for k in keys if k in candidate}


def _validate_camera(points, duration):
    from .generic_scene import validate_scene
    if not isinstance(points,list) or len(points)>100:
        raise _CameraError('Некорректные точки камеры')
    if any(not isinstance(p,dict) or not _number(p.get('time')) or not 0<=p['time']<=duration for p in points):
        raise _CameraError('Точки камеры должны находиться внутри макета')
    try:
        validate_scene({'camera_points':points})
    except (ValueError,TypeError,KeyError) as exc:
        raise _CameraError('Проверьте порядок точек камеры и координаты eye и target') from exc


def _repair_action_descriptions(original, revised):
    """Accept only repairs to invalid labels; preserve the candidate's staging."""
    if not isinstance(revised, dict) or not isinstance(revised.get('actions'), list) or len(revised['actions']) != len(original['actions']):
        raise ValueError('При исправлении изменился состав действий')
    result = copy.deepcopy(original)
    for i, row in enumerate(original['actions']):
        try:
            _russian_action(row, i)
        except _ActionDescriptionError:
            _russian_action(revised['actions'][i], i)
            result['actions'][i] = copy.deepcopy(revised['actions'][i])
    return result


def _frame_durations(values, duration):
    """Fit requested segment lengths to Kimodo's 30 Hz grid without losing frames."""
    target=round(duration*30)
    if not values or target<6*len(values) or target>300*len(values):
        raise ValueError('Длительность не помещается в выбранное число сегментов Kimodo.')
    if any(not _number(v) or v < .2-1/30 or v > 10+1/30 for v in values):
        raise ValueError('Каждое действие Kimodo должно занимать от 0,2 до 10 секунд.')
    if abs(sum(values)-duration)>1/30+1e-6:
        raise ValueError('Длительности действий не совпадают с заказанной длительностью.')
    raw=[v*30 for v in values]
    frames=[max(6,min(300,round(v))) for v in raw]
    while sum(frames)!=target:
        delta=1 if sum(frames)<target else -1
        eligible=[i for i,f in enumerate(frames) if (f<300 if delta>0 else f>6)]
        if not eligible:raise ValueError('Невозможно разместить все действия в заданной длительности.')
        i=max(eligible,key=lambda j: (raw[j]-frames[j])*delta)
        frames[i]+=delta
    result=[]
    for f in frames:
        value=f/30
        if int(value*30)<f:value=math.nextafter(value,math.inf)
        result.append(value)
    return result


def build_plan(candidate, brief, duration, instruction, current, previous_story):
    from .. import motion_workspace as ws
    if not isinstance(candidate, dict):
        raise ValueError('Сценарист вернул не объект плана.')
    editing=bool(instruction and previous_story)
    changes=candidate.get('changed_fields',[]) if editing else []
    if isinstance(changes,str):changes=[changes]
    if editing and (not isinstance(changes,list) or any(x not in ('segments','camera_points','prop','timing','titles') for x in changes)):
        raise ValueError('Некорректные изменяемые поля постановки. Допустимые поля: segments, camera_points, prop, timing, titles.')
    visual = candidate.get('visual_description')
    if not isinstance(visual, str) or not visual.strip() or len(visual) > 60000:
        raise ValueError('В плане нет визуального описания.')
    segments = copy.deepcopy(candidate.get('segments'))
    if not isinstance(segments,list) or not all(isinstance(x,dict) and 'text' in x and 'duration' in x for x in segments):
        raise ValueError('Нужны сегменты с текстом и длительностью.')
    segments=[{'text':x['text'],'duration':x['duration']} for x in segments]
    lengths=_frame_durations([x['duration'] for x in segments],duration)
    for segment,length in zip(segments,lengths):segment['duration']=length
    validate_segments(segments)
    points=candidate.get('camera_points') if not editing or 'camera_points' in changes else current.get('camera_points',[])
    if points is None and not editing:points=[]
    # An edit that does not request a camera change keeps the authored camera;
    # the writer's unused proposal must not block that edit.
    if not editing or 'camera_points' in changes:
        _validate_camera(points,duration)
        if type(candidate.get('camera_follow', True)) is not bool:
            raise ValueError('camera_follow должен быть true или false')
    actions = candidate.get('actions')
    if not isinstance(actions, list) or len(actions)!=len(segments):
        raise ValueError('Каждому сегменту Kimodo должно соответствовать одно действие.')
    normalized=[];cursor=0.0
    for index,(row,segment) in enumerate(zip(actions,segments)):
        description = _russian_action(row, index)
        end=cursor+segment['duration']
        normalized.append({'start':cursor,'end':end,'description':description,'motion_text':segment['text']})
        cursor=end
    normalized[-1]['end']=duration
    actions=normalized
    titles=candidate.get('titles') if not editing or 'titles' in changes else previous_story.get('titles',[])
    if titles is None and not editing:titles=[]
    if not isinstance(titles,list) or len(titles)>50:
        raise ValueError('Некорректные титры.')
    for row in titles:
        if not isinstance(row,dict) or not isinstance(row.get('text'),str) or not row['text'].strip() or row['text'] not in brief and row['text'] not in instruction and not any(row['text']==t.get('text') for t in (previous_story or {}).get('titles',[]) if isinstance(t,dict)) or not _number(row.get('start')) or not _number(row.get('end')) or not 0<=row['start']<row['end']<=duration:
            raise ValueError('Титр должен дословно присутствовать в запросе и иметь корректное время.')
    prop = candidate.get('prop') if not editing or 'prop' in changes else current.get('prop',{'type':'none'})
    if prop is None and not editing:prop={'type':'none'}
    if not isinstance(prop,dict) or prop.get('type') not in ('none','chair'):
        raise ValueError('Для макета поддерживаются стул или отсутствие реквизита.')
    old_actions = previous_story.get('actions',[]) if instruction and previous_story else []
    mapping = None
    if instruction and previous_story:
        if not isinstance(old_actions,list) or not old_actions:
            raise ValueError('Не найден исходный список действий для правки.')
        mapping=candidate.get('action_mapping')
        if isinstance(mapping,list):mapping=[_index_value(x) for x in mapping]
        if mapping is None and len(old_actions)==len(actions):mapping=list(range(len(actions)))
        if not isinstance(mapping,list) or len(mapping)!=len(actions):
            raise ValueError('Для вставки или удаления укажите action_mapping: индекс прежнего действия либо null.')
        used=[x for x in mapping if x is not None]
        if any(type(x) is not int or not 0<=x<len(old_actions) for x in used) or used!=sorted(set(used)):
            raise ValueError('Сопоставьте старые действия однократно в исходном порядке.')
        structural=len(actions)!=len(old_actions) or mapping!=list(range(len(old_actions)))
        changed=candidate.get('changed_actions',[])
        if isinstance(changed,(int,str)) and not isinstance(changed,bool):changed=[changed]
        if isinstance(changed,list):changed=[_index_value(x) for x in changed]
        if not isinstance(changed,list) or any(type(i) is not int or not 0<=i<len(actions) for i in changed):
            raise ValueError('Укажите номера изменённых действий.')
        if 'segments' in changes and not changed and not structural:
            raise ValueError('Укажите, какие действия изменены.')
        if not structural and 'timing' not in changes:
            lengths=_frame_durations([x['end']-x['start'] for x in old_actions],duration)
            cursor=0.0
            for i,length in enumerate(lengths):
                segments[i]['duration']=length;actions[i]['start']=cursor;cursor+=length;actions[i]['end']=cursor
            actions[-1]['end']=duration
        for i,old_index in enumerate(mapping):
            if old_index is not None and i not in changed:
                old=old_actions[old_index]
                actions[i]['description']=old['description'];actions[i]['motion_text']=old['motion_text'];segments[i]['text']=old['motion_text']
    else:
        structural=False
    # A new story owns its staging. Editing an existing story preserves its
    # authored pose/camera/prop unless the user specifically changes them.
    scene=copy.deepcopy(current if editing else ws.FREE_DEFAULT)
    if scene.get('mode')!='free':
        raise ValueError('Выберите свободный режим движения.')
    if not editing or structural or 'segments' in changes or 'timing' in changes or (editing and changed):
        scene['segments']=copy.deepcopy(segments)
    if not editing or 'camera_points' in changes:
        scene['camera_points']=copy.deepcopy(points)
        scene['camera_follow']=candidate.get('camera_follow', True)
    if not editing or 'prop' in changes:
        scene['prop']={**scene['prop'],**copy.deepcopy(prop)}
    if instruction and previous_story and (structural or 'timing' in changes):
        pairs=[(old_actions[old_index],actions[i]) for i,old_index in enumerate(mapping) if old_index is not None]
        def retime(t):
            if not pairs:
                return max(0,min(duration,t * duration / previous_story['duration']))
            for old,new in pairs:
                if old['start']<=t<=old['end']:
                    return new['start']+(t-old['start'])*(new['end']-new['start'])/(old['end']-old['start'])
            edges=[(old[edge],new[edge]) for old,new in pairs for edge in ('start','end')]
            return min(edges,key=lambda pair:abs(pair[0]-t))[1]
        if 'camera_points' not in changes:
            points=scene.get('camera_points',[])
            for point in points:point['time']=retime(point['time'])
            # Several points inside a removed action may map to one boundary.
            # Keep every authored position and make times strictly ordered.
            for i in range(1,len(points)):
                if points[i]['time']<=points[i-1]['time']:
                    points[i]['time']=math.nextafter(points[i-1]['time'],math.inf)
            if points and points[-1]['time']>duration:
                points[-1]['time']=duration
                for i in range(len(points)-2,-1,-1):
                    if points[i]['time']>=points[i+1]['time']:
                        points[i]['time']=math.nextafter(points[i+1]['time'],-math.inf)
        for pose in scene.get('pose_edits',[]):
            t=pose['time'];half=pose['duration']/2;pose['time']=retime(t)
            pose['duration']=max(.05,retime(min(previous_story['duration'],t+half))-retime(max(0,t-half)))
        if 'titles' not in changes:
            titles=copy.deepcopy(previous_story.get('titles',[]))
            for title in titles:
                title['start']=retime(title['start']);title['end']=retime(title['end'])
                if title['end']<=title['start']:
                    raise ValueError('Титр привязан к удалённому действию. Уточните новый момент титра.')
    elif instruction and previous_story and 'titles' not in changes:
        titles=copy.deepcopy(previous_story.get('titles',[]))
    scene['source_text']=brief
    scene=ws._validate(scene)
    if abs(sum(x['duration'] for x in scene['segments'])-duration)>1e-6:
        raise ValueError('Сохранённая дорожка не соответствует новой длительности. Уточните изменение тайминга.')
    revisions=[]
    if instruction and isinstance(previous_story,dict):
        saved=previous_story.get('revision_instructions')
        if isinstance(saved,list):
            revisions=[entry for entry in saved if isinstance(entry,str) and entry.strip()]
        elif isinstance(previous_story.get('instruction'),str) and previous_story['instruction'].strip():
            revisions=[previous_story['instruction']]
        if instruction.strip() and (not revisions or revisions[-1].strip()!=instruction.strip()):
            revisions.append(instruction)
    elif instruction.strip():
        revisions=[instruction]
    story={'schema':'studio.motion.story.v1','brief':brief,'duration':duration,
           'visual_description':visual,'actions':copy.deepcopy(actions),'titles':copy.deepcopy(titles),
           'instruction':instruction,'revision_instructions':revisions}
    if instruction and structural and not any(i is not None for i in mapping):
        story['mapping_notice']='Все действия заменены; прежние точки камеры, позы и титры сохранены по относительному времени. Проверьте их в макете.'
    return story, scene


def start(service, pid, data):
    from .. import motion_workspace as ws
    from .. import motion_free_workspace as free
    brief=data.get('brief'); duration=data.get('duration'); instruction=data.get('instruction','')
    if not isinstance(brief,str) or not brief.strip() or len(brief)>60000:
        raise StudioError('Опишите весь замысел движения.')
    if not _number(duration) or not .2<=duration<=80:
        raise StudioError('Укажите длительность от 0,2 до 80 секунд с точностью до кадра 30 FPS. Для более длинного макета создайте несколько частей.')
    requested_duration=duration
    duration=round(duration*30)/30
    if not isinstance(instruction,str) or len(instruction)>6000:
        raise StudioError('Правка должна быть текстом до 6000 символов.')
    index=data.get('scene_index',0)
    with service.store.lock:
        project,target=ws._checked(service.store,pid,data)
        binding=ws._preview_binding(project,index,data)
        state=target.setdefault('motion',{})
        if (state.get('story_status',{}).get('status') in ('planning','planning_edit') and state.get('story_status',{}).get('token') in getattr(service,'_motion_story_tokens',set())) or (pid,target['id']) in ws._scene_running(service):
            raise StudioError('План или макет этой сцены уже создаётся.',409)
        current=copy.deepcopy(ws._current(state)); previous=copy.deepcopy(state.get('story'))
        if ws._mode(current)!='free':
            raise StudioError('Выберите свободный режим движения.',409)
        token=uid(); draft={'brief':brief,'duration':duration,'requested_duration':requested_duration,'instruction':instruction}
        state.pop('story_edit_draft',None)
        state['story_draft']=draft;state['story_status']={'status':'planning','token':token,'attempt':1}
        service.store.save(project,'motion_story_planning')
        if not hasattr(service,'_motion_shutdown'):
            service._motion_shutdown=threading.Event();service._motion_threads=set()
        if service._motion_shutdown.is_set():
            state['story_status'].update(status='failed',error='Studio завершает работу.');service.store.save(project,'motion_story_failed');return ws.view(service,pid,index)
        if not hasattr(service,'_motion_story_tokens'):service._motion_story_tokens=set()
        service._motion_story_tokens.add(token)
    def worker():
        try:
            request={'brief':brief,'duration':duration,'instruction':instruction,'previous_story':previous if instruction else None,'current_scene':current if instruction else copy.deepcopy(ws.FREE_DEFAULT)}
            if instruction and isinstance(previous,dict) and isinstance(previous.get('actions'),list):
                request['edit_guide']=_edit_guide(previous)
            correction=None; repair_source=None; repair_kind=None; repaired_kinds=set()
            for attempt in range(3):
                response=_call_motion_writer(service,STORY_RULES,json.dumps({**request,**({'correction':correction} if correction else {})},ensure_ascii=False))
                try:
                    if repair_kind=='actions':
                        response=_repair_action_descriptions(repair_source,response)
                    elif repair_kind=='camera_points':
                        if not isinstance(response,dict) or 'camera_points' not in response:
                            raise _CameraError('При исправлении отсутствуют точки камеры')
                        corrected=copy.deepcopy(repair_source);corrected['camera_points']=response['camera_points'];response=corrected
                    story,scene=build_plan(response,brief,duration,instruction,current,previous);break
                except (ValueError,TypeError,StudioError) as exc:
                    kind='actions' if isinstance(exc,_ActionDescriptionError) else 'camera_points' if isinstance(exc,_CameraError) else 'general'
                    if attempt==2 or kind in repaired_kinds or (kind=='general' and attempt):raise
                    repaired_kinds.add(kind)
                    repair_source=copy.deepcopy(response);repair_kind=kind
                    correction={'reason':str(exc), 'candidate':_candidate_projection(response),
                        'instruction':'Исправьте указанную ошибку в предыдущем плане. Верните полный объект по схеме, сохранив остальные действия, движения, длительности, камеру, реквизит и титры без изменений.'}
                    with service.store.lock:
                        project=service.store.get(pid);state=ws._scene(project,index).get('motion',{})
                        if state.get('story_status',{}).get('token')!=token:
                            return
                        state['story_status']['attempt']=attempt+2
                        service.store.save(project,'motion_story_correcting')

            _improve_auto_labels(service,story,response,bool(instruction and previous))
            with service.store.lock:
                project=service.store.get(pid); target=ws._scene(project,index);state=target.get('motion',{})
                if state.get('story_status',{}).get('token')!=token:
                    return
                if service._motion_shutdown.is_set():
                    raise StudioError('Studio закрывается; план не запущен.',409)
                if binding:
                    try:
                        ws._checked(service.store,pid,dict(binding,revision=project['revision']))
                    except StudioError as exc:
                        state['story_status'].update(status='conflict',error=str(exc))
                        service.store.save(project,'motion_story_conflict');return
                if ws._current(state)!=current or state.get('story')!=previous:
                    state['story_status'].update(status='conflict',error='Дорожка изменилась во время подготовки. Исходный текст сохранён; повторите подготовку.')
                    service.store.save(project,'motion_story_conflict');return
                history=state.setdefault('undo',[]);history.append(copy.deepcopy(current));del history[:-30]
                state['scene']=scene;state['story']=story;state['story_status']={'status':'planned','token':token}
                if state.get('render',{}).get('status')=='completed':state['previous_render']=state['render']
                state.pop('render',None)
                project=service.store.save(project,'motion_story_planned')
                try:
                    started=free.action(service,pid,{'revision':project['revision'],'scene_index':index,**(binding or {})},'generate')
                except Exception as exc:
                    project=service.store.get(pid);state=ws._scene(project,index)['motion']
                    state['story_status']={'status':'failed','token':token,'error':'План сохранён, макет не запущен: '+str(exc)[:1000]}
                    service.store.save(project,'motion_story_preview_failed');return
                project=service.store.get(pid);state=ws._scene(project,index)['motion']
                state['story_status']={'status':'generating','token':token,'generation_token':started.get('generation',{}).get('token')}
                service.store.save(project,'motion_story_preview_started')
        except Exception as exc:
            with service.store.lock:
                try:
                    project=service.store.get(pid);state=ws._scene(project,index).get('motion',{})
                    if state.get('story_status',{}).get('token')==token:
                        state['story_status'].update(status='failed',error='Не удалось подготовить план: '+str(exc)[:1000].rstrip(' .!?…')+'. Черновик сохранён; повторите со сценаристом или настройте дорожку вручную.')
                        service.store.save(project,'motion_story_failed')
                except Exception:
                    pass
        finally:
            with service.store.lock:
                service._motion_threads.discard(threading.current_thread());service._motion_story_tokens.discard(token)
    thread=threading.Thread(target=worker,name='studio-motion-story',daemon=True)
    with service.store.lock:
        if service._motion_shutdown.is_set():
            service._motion_story_tokens.discard(token)
            project=service.store.get(pid);state=ws._scene(project,index).get('motion',{})
            if state.get('story_status',{}).get('token')==token:
                state['story_status'].update(status='failed',error='Studio завершает работу.')
                service.store.save(project,'motion_story_failed')
        else:
            service._motion_threads.add(thread);thread.start()
    return ws.view(service,pid,index,data.get('take_id'))


def edit(service, pid, data, _translations=None, _expected=None):
    """Revision-checked manual retiming, without writer or inference."""
    from .. import motion_workspace as ws
    index=data.get('scene_index',0)
    with service.store.lock:
        project,target=ws._checked(service.store,pid,data);state=target.setdefault('motion',{})
        if (_translations is None and state.get('story_status',{}).get('status') in ('planning','planning_edit') and state.get('story_status',{}).get('token') in getattr(service,'_motion_story_tokens',set())) or (pid,target['id']) in ws._scene_running(service):
            raise StudioError('Дождитесь подготовки или остановите создание макета.',409)
        old_story=copy.deepcopy(state.get('story'));scene=copy.deepcopy(ws._current(state))
        if not isinstance(old_story,dict) or not isinstance(old_story.get('actions'),list):
            raise StudioError('Сначала подготовьте план истории.',409)
        if _expected is not None and (old_story!=_expected[0] or scene!=_expected[1]):
            raise StudioError('Дорожка изменилась во время перевода. Черновик сохранён; повторите правку.',409)
        old=old_story['actions'];new=copy.deepcopy(data.get('actions'))
        if len(scene.get('segments',[]))!=len(old) or any(s.get('text')!=a.get('motion_text') or abs(s.get('duration',0)-(a.get('end',0)-a.get('start',0)))>1e-6 for s,a in zip(scene.get('segments',[]),old)):
            raise StudioError('Дорожка движения изменена отдельно. Сначала согласуйте план с текущими действиями.',409)
        if not isinstance(new,list) or len(new)!=len(old) or not old:
            raise StudioError('Передайте все существующие отрезки в исходном порядке.')
        segments=[];cursor=0.0
        for row, original in zip(new,old):
            if not isinstance(row,dict) or set(row)!={'start','end','description'} or not _number(row['start']) or not _number(row['end']) or abs(row['start']-cursor)>1/30+1e-6 or not isinstance(row['description'],str) or not row['description'].strip() or len(row['description'])>6000:
                raise StudioError('Проверьте границы и описание каждого действия.')
            length=row['end']-row['start'];segments.append({'text':original.get('motion_text',''),'duration':length});cursor=row['end']
        if abs(cursor-old_story['duration'])>1/30+1e-6:
            raise StudioError('Общая длительность должна оставаться прежней.')
        try:
            lengths=_frame_durations([s['duration'] for s in segments],old_story['duration'])
            cursor=0.0
            for i,(segment,length) in enumerate(zip(segments,lengths)):
                segment['duration']=length;new[i]['start']=cursor;cursor+=length;new[i]['end']=cursor
            new[-1]['end']=old_story['duration']
            validate_segments(segments)
        except (ValueError,TypeError) as exc:raise StudioError(str(exc)) from exc
        changed=[i for i,(a,b) in enumerate(zip(old,new)) if a['description']!=b['description']]
        if changed and _translations is None:
            token=uid();state['story_edit_draft']=copy.deepcopy(new);state['story_status']={'status':'planning_edit','operation':'story_edit','token':token}
            service.store.save(project,'motion_story_edit_planning')
            if not hasattr(service,'_motion_shutdown'):
                service._motion_shutdown=threading.Event();service._motion_threads=set()
            if not hasattr(service,'_motion_story_tokens'):service._motion_story_tokens=set()
            service._motion_story_tokens.add(token)
            expected=(copy.deepcopy(old_story),copy.deepcopy(scene))
            def translate():
                try:
                    request={'brief':old_story['brief'],'changes':[{'index':i,'description':new[i]['description'],
                             'previous_motion_text':old[i].get('motion_text','')} for i in changed]}
                    result=_call_motion_writer(service,TECHNIQUE+' Return only JSON {"translations":[{"index":0,"text":"English motion caption"}]}. Translate only requested body movements; preserve timing and do not invent actions.',json.dumps(request,ensure_ascii=False))
                    values=result.get('translations') if isinstance(result,dict) else None
                    if not isinstance(values,list) or len(values)!=len(changed) or any(not isinstance(x,dict) or set(x)!={'index','text'} or type(x['index']) is not int or not isinstance(x['text'],str) for x in values):
                        raise ValueError('Сценарист вернул некорректный перевод действий.')
                    translations={x['index']:x['text'] for x in values}
                    if set(translations)!=set(changed):raise ValueError('Сценарист изменил состав действий.')
                    with service.store.lock:
                        project=service.store.get(pid);current=ws._scene(project,index).get('motion',{})
                        if current.get('story_status',{}).get('token')!=token:return
                        if service._motion_shutdown.is_set():raise StudioError('Studio закрывается.',409)
                        edit(service,pid,{'revision':project['revision'],'scene_index':index,'actions':new},_translations=translations,_expected=expected)
                except Exception as exc:
                    with service.store.lock:
                        try:
                            project=service.store.get(pid);current=ws._scene(project,index).get('motion',{})
                            if current.get('story_status',{}).get('token')==token:
                                current['story_status'].update(status='failed',error='Не удалось подготовить изменения: '+str(exc)[:1000].rstrip(' .!?…')+'. Черновик сохранён; повторите со сценаристом.')
                                service.store.save(project,'motion_story_edit_failed')
                        except Exception:pass
                finally:
                    with service.store.lock:
                        service._motion_threads.discard(threading.current_thread());service._motion_story_tokens.discard(token)
            thread=threading.Thread(target=translate,name='studio-motion-story-edit',daemon=True)
            service._motion_threads.add(thread);thread.start()
            return ws.view(service,pid,index)
        for i,segment in enumerate(segments):
            if _translations and i in _translations:segment['text']=_translations[i]
            new[i]['motion_text']=segment['text']
        try:validate_segments(segments)
        except (ValueError,TypeError) as exc:raise StudioError(str(exc)) from exc
        def map_time(t):
            for a,b in zip(old,new):
                if t<=a['end']+1e-8:
                    return b['start']+(t-a['start'])*(b['end']-b['start'])/(a['end']-a['start'])
            return t
        for point in scene.get('camera_points',[]):point['time']=map_time(point['time'])
        for pose in scene.get('pose_edits',[]):
            t=pose['time'];half=pose['duration']/2
            pose['time']=map_time(t)
            # Keep both edges of the local pose interval attached to the action.
            pose['duration']=max(.05,map_time(min(old_story['duration'],t+half))-map_time(max(0,t-half)))
        story=copy.deepcopy(old_story)
        for title in story.get('titles',[]):title['start']=map_time(title['start']);title['end']=map_time(title['end'])
        story['actions']=copy.deepcopy(new);scene['segments']=segments
        state.pop('story_edit_draft',None)
        try:scene=ws._validate(scene)
        except (StudioError,ValueError,TypeError) as exc:raise StudioError(str(exc)) from exc
        history=state.setdefault('undo',[]);history.append(copy.deepcopy(ws._current(state)));del history[:-30]
        state['scene']=scene;state['story']=story
        if state.get('render',{}).get('status')=='completed':state['previous_render']=state['render']
        state.pop('render',None);state['story_status']={'status':'edited','message':'План сохранён. Обновите макет.'}
        service.store.save(project,'motion_story_edit')
    return ws.view(service,pid,index)
