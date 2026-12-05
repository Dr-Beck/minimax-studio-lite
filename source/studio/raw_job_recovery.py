"""Explicit direct-engine recovery of a Studio job; never finalize a Studio job."""
import copy
import hashlib
import json
import shutil
import uuid
from pathlib import Path
from urllib.parse import quote,urlencode
from .storage import StudioError, identifier, atomic_json, read_json

INSTRUCTIONS = ('Review warnings and checkpoints; restore removed credentials and repair missing inputs. '
    'Submit the edited prompt explicitly to POST /api/jobs/{job_id}/raw-recovery for a NEW prompt_id and separate Studio writer destinations. '
    'This direct ComfyUI graph does not reconnect or complete the Studio job. '
    'For partial Euler, model, graph, code or conditioning may differ; the result may differ. '
    'Inspect its outputs and finish Studio publication separately. Custom nodes may write to their own paths; inspect those before submission. '
    'Class mapping checks cannot prove that methods were not monkeypatched in memory or changed after queueing.')
DIRECT_INSTRUCTIONS=('Review the recovery graph and custom-node side effects; restore credentials. Model, graph, code or conditioning may differ. '
    'Submit to POST /api/direct-recovery with prompt_id and a new request_id. '
    'Check GET /api/direct-recovery?prompt_id=...&request_id=... or studio_read(kind=direct_recovery,prompt_id=...,request_id=...). '
    'Agent submission uses studio_do(action=direct_raw_recovery_submit). Known Studio writers and SaveVideo get separate destinations; custom writers must be reviewed. '
    'Live class mapping checks do not establish that methods were not monkeypatched in memory or changed after queueing.')

KNOWN_GRAPH_NODES={'BasicGuider','BasicScheduler','KSamplerSelect','RandomNoise','SamplerCustomAdvanced',
    'MiniMaxH3ReferenceToVideo','StudioStrictH3ReferenceToVideo','MiniMaxH3SigmaShift','ModelAttentionBackend','H3SLAAttention','UNETLoader',
    'LoraLoaderModelOnly','VAELoader','VAEDecode','VAEDecodeAudio','CreateVideo','SaveVideo',
    'StudioCheckpointLatent','StudioContinuation','StudioH3CLIPLoader','StudioH3TorchSettings',
    'StudioSaveTake','StudioSaveAudio','StudioFaceLoad','StudioFaceSave','StudioUnloadTextEncoder',
    'StudioVerifiedUNETLoader','StudioVerifiedLoraLoaderModelOnly','StudioEulerRecoverySampler',
    'StudioRawLoadGeneric','StudioRawLoadImage','StudioRawLoadLatent','StudioRawLoadAudio'}
ENABLE_CLASS_REVIEW=False

def _unknown_nodes(graph):
    if not isinstance(graph,dict):return []
    return sorted({str(row.get('class_type')) for row in graph.values() if isinstance(row,dict)
                   and (not isinstance(row.get('class_type'),str) or row.get('class_type') not in KNOWN_GRAPH_NODES)})

def _require_class_review(service,graph,acknowledged):
    if not ENABLE_CLASS_REVIEW or acknowledged is True:return
    unknown=_unknown_nodes(graph)
    names=sorted({row.get('class_type') for row in graph.values() if isinstance(row,dict) and isinstance(row.get('class_type'),str)}) if isinstance(graph,dict) else []
    if not unknown and names:
        try:
            response=service.engine.call('/studio/recovery-class-check',{'classes':names})
            verified=response.get('verified') if isinstance(response,dict) else None
            if not isinstance(verified,list):raise ValueError('unavailable')
            unknown=[name for name in names if name not in verified]
        except Exception:
            unknown=names
    if unknown:
        raise StudioError('Не подтверждены реализации узлов: '+', '.join(unknown[:12])+'. Проверьте пути и подтвердите возможные побочные эффекты.',409)

def _warn_live_writer(service,prompt_id,receipt):
    try:
        from .euler_checkpoint import available
        from .process_identity import state
        if any(state(item.get('writer_process'))=='alive' for item in available(service.store.root,prompt_id)):
            receipt.setdefault('warnings',[]).append({'error':'Процесс, записавший checkpoint, ещё жив. Проверьте его статус: параллельное восстановление может выполнить оставшиеся шаги повторно.'})
    except Exception:
        pass

def candidates(service):
    """List saved Studio render jobs without returning prompts or credentials."""
    with service.store.lock:
        jobs = [dict(job) for job in service.jobs.values()
                if job.get('kind') in ('render', 'export') and job.get('submitted')
                and (job.get('prompt_id') or job.get('partial_recovery_source'))]
    jobs.sort(key=lambda j: str(j.get('updated_at') or j.get('created_at') or ''), reverse=True)
    rows = []
    projects = {}
    for job in jobs:
        try:
            job_id = identifier(job.get('id'))
            project_id = identifier(job.get('project_id'))
            if project_id not in projects:
                projects[project_id] = service.store.get(project_id)
            project = projects[project_id]
        except (StudioError, OSError, TypeError, ValueError):
            continue
        if project.get('trashed_at'):
            continue
        scene_index = job.get('scene_index')
        if type(scene_index) is not int or scene_index < 0:
            scene_index = None
        scenes = project.get('scenes', [])
        scene = scenes[scene_index] if scene_index is not None and scene_index < len(scenes) else {}
        take = next((t for t in scene.get('takes', []) if t.get('id') == job.get('take_id')), {})
        take_id = take.get('id')
        has_result = False
        if take.get('status') == 'completed' and take_id:
            try:
                folder = service.store.project_dir(project_id) / 'takes' / identifier(take_id)
                has_result = any((folder / name).is_file() for name in ('video.mp4', 'audio.wav', 'composite.mp4'))
            except (StudioError, OSError):
                pass
        rows.append({'id': job_id, 'project_id': project_id,
                     'project_title': str(project.get('title') or 'Проект')[:200],
                     'workspace': project.get('workspace') if project.get('workspace') in ('audio', 'clip_edit') else 'video',
                     'scene_index': scene_index, 'scene_title': str(scene.get('title') or '')[:200],
                     'status': job.get('status'), 'created_at': job.get('created_at'),
                     'has_result': has_result})
    return {'jobs': rows}


def get(service, job_id):
    job = service.jobs.get(identifier(job_id))
    if not job:
        raise StudioError('Задание не найдено.', 404)
    prompt_id = job.get('partial_recovery_source') or job.get('prompt_id')
    if not prompt_id:
        raise StudioError('Для задания нет сохранённого prompt_id движка.', 404)
    receipt = service.engine.call('/studio/recovery/' + quote(str(prompt_id), safe=''))
    _warn_live_writer(service,prompt_id,receipt)
    receipt['instructions'] = INSTRUCTIONS
    receipt['job_id'] = job_id
    folder=service.store.root/'runtime'/'raw-recovery-attempts'/identifier(job_id)
    receipt['attempts']=[]
    for path in sorted(folder.glob('*.json')) if folder.exists() else ():
        try:
            item=read_json(path,{})
            if isinstance(item,dict) and item.get('request_id')==path.stem:
                receipt['attempts'].append({key:item.get(key) for key in ('request_id','prompt_id','state')})
        except (OSError,ValueError,UnicodeError):continue
    return receipt

def _attempt_status(service,namespace,request_id):
    request_id=identifier(request_id)
    receipt=read_json(service.store.root/'runtime'/'raw-recovery-attempts'/namespace/(request_id+'.json'),{})
    if not receipt:raise StudioError('Попытка восстановления не найдена.',404)
    result={**receipt,'engine_status':'unknown','outputs':[]}
    entry=None
    prompt_id=receipt.get('prompt_id')
    try:
        queue=service.engine.call('/queue')
        if not isinstance(queue,dict) or any(not isinstance(queue.get(k),list) for k in ('queue_running','queue_pending')):
            raise ValueError('incomplete queue')
        if any(isinstance(row,(list,tuple)) and len(row)>1 and row[1]==prompt_id for k in ('queue_running','queue_pending') for row in queue[k]):
            result['engine_status']='active'
        else:
            history=service.engine.call('/history/'+quote(str(prompt_id),safe=''))
            entry=history.get(prompt_id) if isinstance(history,dict) else None
            status=entry.get('status',{}) if isinstance(entry,dict) else {}
            if status.get('status_str') in ('success','error'):result['engine_status']=status['status_str']
    except Exception:
        result['engine_status']='unknown'
    for item in receipt.get('recovery_takes',[]):
        try:
            project,take=identifier(item['project_id']),identifier(item['take_id'])
            folder=service.store.project_dir(project)/'takes'/take
            if not (folder/'complete.json').is_file():continue
            for name in ('video.mp4','audio.wav'):
                if (folder/name).is_file():
                    result['outputs'].append({'project_id':project,'take_id':take,'name':name,
                        'url':'/media/'+quote(project,safe='')+'/takes/'+quote(take,safe='')+'/'+name})
        except (KeyError,TypeError,ValueError,StudioError,OSError):
            continue
    # Native SaveVideo reports its generated filename in Comfy history.
    # Only expose entries inside this attempt's isolated prefix.
    expected='MiniMaxRecovery/'+str(receipt.get('output_nonce',''))
    def saved(value):
        if isinstance(value,dict):
            filename,subfolder,kind=value.get('filename'),value.get('subfolder'),value.get('type')
            normalized=subfolder.replace('\\','/') if isinstance(subfolder,str) else None
            if (isinstance(filename,str) and filename==Path(filename).name and filename not in ('.','..')
                    and normalized==expected and kind=='output'):
                item={'name':filename,'comfy_path':expected+'/'+filename}
                try:
                    base=service.engine.settings.get()['comfy_url'].rstrip('/')
                    item['url']=base+'/view?'+urlencode({'filename':filename,'subfolder':normalized,'type':'output'})
                except (AttributeError,KeyError,TypeError):pass
                result['outputs'].append(item)
            for child in value.values():saved(child)
        elif isinstance(value,list):
            for child in value:saved(child)
    if isinstance(entry,dict):saved(entry.get('outputs',{}))
    return result

def attempt_status(service,job_id,request_id):
    job_id=identifier(job_id)
    if job_id not in service.jobs:raise StudioError('Задание не найдено.',404)
    return _attempt_status(service,job_id,request_id)

def _direct_namespace(prompt_id):
    if not isinstance(prompt_id,str) or not 1<=len(prompt_id)<=256:raise StudioError('Неверный prompt_id.',400)
    return 'direct-'+hashlib.sha256(prompt_id.encode('utf8')).hexdigest()

def direct_get(service,prompt_id):
    namespace=_direct_namespace(prompt_id)
    receipt=service.engine.call('/studio/recovery/'+quote(prompt_id,safe=''))
    _warn_live_writer(service,prompt_id,receipt)
    receipt['instructions']=DIRECT_INSTRUCTIONS
    folder=service.store.root/'runtime'/'raw-recovery-attempts'/namespace
    receipt['attempts']=[]
    for path in sorted(folder.glob('*.json')) if folder.exists() else ():
        try:
            item=read_json(path,{})
            if isinstance(item,dict) and item.get('request_id')==path.stem:
                receipt['attempts'].append({key:item.get(key) for key in ('request_id','prompt_id','state')})
        except (OSError,ValueError,UnicodeError):continue
    return receipt

def direct_status(service,prompt_id,request_id):
    return _attempt_status(service,_direct_namespace(prompt_id),request_id)

def _submit(service, output_nonce,graph, prompt_id, on_destination, on_send,require_class_proof):
    if not isinstance(graph, dict) or not graph:
        raise StudioError('Нужен непустой граф восстановления.')
    # Studio writers use their own fresh take directory. Source nodes still read
    # the original take; never alter the graph supplied by the caller.
    graph = copy.deepcopy(graph)
    destinations = {}
    writers = {'StudioSaveTake', 'StudioSaveAudio', 'StudioCheckpointLatent', 'StudioFaceSave'}
    for node_id,row in graph.items():
        if isinstance(row,dict) and row.get('class_type')=='SaveVideo':
            # Isolate even if another renderer writes the original prefix.
            suffix=hashlib.sha256(str(node_id).encode()).hexdigest()[:16]
            row.setdefault('inputs',{})['filename_prefix']='MiniMaxRecovery/'+output_nonce+'/'+suffix
        if not isinstance(row, dict) or row.get('class_type') not in writers:
            continue
        inputs = row.get('inputs', {})
        project_id, take_id = inputs.get('project_id'), inputs.get('take_id')
        if not isinstance(project_id, str) or not isinstance(take_id, str):
            raise StudioError('Для безопасного сохранения укажите project_id и take_id явно.')
        project_id, take_id = identifier(project_id), identifier(take_id)
        key = (project_id, take_id)
        if key not in destinations:
            target_id = uuid.uuid4().hex
            with service.store.lock:
                base = service.store.project_dir(project_id) / 'takes'
                target = base / target_id
                target.mkdir(parents=True, exist_ok=False)
                destinations[key] = (target_id, target)
                on_destination(project_id,take_id,target_id,target)
            request=base/take_id/'request.json'
            if request.is_file():shutil.copy2(request,target/'request.json')
        target_id, target = destinations[key]
        if row['class_type'] == 'StudioFaceSave':
            source = service.store.project_dir(project_id) / 'takes' / take_id
            video = source / 'video-before-face.mp4'
            if not video.is_file(): video = source / 'video.mp4'
            if not video.is_file(): raise StudioError('Не найден исходный файл видео для FaceRefine.')
            destination = target / video.name
            if not destination.exists(): shutil.copy2(video, destination)
            selection = source / 'face-reference-selection.json'
            if selection.is_file() and not (target / selection.name).exists(): shutil.copy2(selection, target / selection.name)
        inputs['take_id'] = target_id
    on_send()
    payload={'prompt': graph, 'prompt_id': prompt_id}
    if ENABLE_CLASS_REVIEW and require_class_proof:payload['extra_data']={'_studio_recovery_class_check':True}
    result = service.engine.call('/prompt',payload)
    if result.get('error') and result.get('prompt_id') != prompt_id:
        error=StudioError('Движок отклонил граф восстановления: ' + str(result.get('error') or result.get('node_errors') or 'нет prompt_id')[:1000])
        error.engine_validation=True
        raise error
    if result.get('prompt_id') != prompt_id:
        raise StudioError('Движок не подтвердил prompt_id.')
    return {'prompt_id':prompt_id,'node_errors':result.get('node_errors',{}),'recovery_takes':[{'project_id':p,'source_take_id':t,'take_id':v[0], 'path':str(v[1])} for (p,t),v in destinations.items()], 'message':'Граф отправлен в ComfyUI. Исходное задание Studio не завершено автоматически; проверьте результат и сохраните его отдельно. Побочные эффекты сторонних узлов зависят от их кода и указанных путей.'}


def submit(service, job_id, graph, request_id, acknowledge_unknown=False,acknowledge_side_effects=False):
    job_id, request_id = identifier(job_id), identifier(request_id)
    _require_class_review(service,graph,acknowledge_side_effects)
    job=service.jobs.get(job_id)
    if not job or not job.get('prompt_id'):raise StudioError('Нет задания с сохранённым prompt_id.',404)
    return _submit_recovery(service,job.get('partial_recovery_source') or job['prompt_id'],job_id,graph,request_id,acknowledge_unknown,
                            current_prompt=job['prompt_id'],acknowledge_side_effects=acknowledge_side_effects)

def direct_submit(service,source_prompt_id,graph,request_id,acknowledge_unknown=False,acknowledge_side_effects=False):
    namespace=_direct_namespace(source_prompt_id)
    _require_class_review(service,graph,acknowledge_side_effects)
    return _submit_recovery(service,source_prompt_id,namespace,graph,identifier(request_id),acknowledge_unknown,
                            current_prompt=source_prompt_id,acknowledge_side_effects=acknowledge_side_effects)

def _submit_recovery(service,source,namespace,graph,request_id,acknowledge_unknown,current_prompt,acknowledge_side_effects):
    if not isinstance(graph, dict) or not graph:
        raise StudioError('Нужен непустой граф восстановления.')
    fingerprint = hashlib.sha256(json.dumps(graph,sort_keys=True,ensure_ascii=False,allow_nan=False).encode('utf8')).hexdigest()
    from .recovery_lease import source_lease
    with source_lease(service.store.root,source):
        folder = service.store.root/'runtime'/'raw-recovery-attempts'/namespace
        path = folder/(request_id+'.json')
        old = read_json(path,{})
        if old:
            if old.get('fingerprint') != fingerprint:
                raise StudioError('Этот ID попытки уже использован с другим графом.',409)
            return {**old, 'reused':True}
        queue = service.engine.call('/queue')
        if (not isinstance(queue,dict) or any(not isinstance(queue.get(kind),list) for kind in ('queue_running','queue_pending'))
                or any(not isinstance(row,(list,tuple)) or len(row)<2 or not isinstance(row[1],str)
                       for kind in ('queue_running','queue_pending') for row in queue[kind])):
            raise StudioError('Очередь движка не подтверждена; граф не отправлен. Попробуйте проверить ещё раз.',409)
        active = {str(row[1]) for kind in ('queue_running','queue_pending') for row in queue.get(kind,[]) if isinstance(row,(list,tuple)) and len(row)>1}
        if str(current_prompt) in active:
            return {'request_id':request_id,'prompt_id':current_prompt,'state':'active_source',
                    'message':'Исходный prompt ещё выполняется или ожидает очередь; повтор не отправлен.'}
        partial=[row for row in graph.values() if isinstance(row,dict) and row.get('class_type')=='StudioEulerRecoverySampler'
                 and row.get('inputs',{}).get('resume') is True]
        if partial:
            from .euler_checkpoint import available
            if str(source) in active:
                return {'request_id':request_id,'prompt_id':source,'state':'active_source',
                        'message':'Исходный prompt ещё находится в очереди; повтор не отправлен.'}
            for row in partial:
                inputs=row.get('inputs',{})
                if inputs.get('source_prompt_id')!=source:
                    raise StudioError('Для продолжения выберите исходный checkpoint.',409)
                verified=available(service.store.root,source,verify=False,checkpoint_file=inputs.get('checkpoint_file'))
                match=next((item for item in verified if item['node_id']==inputs.get('source_node_id')),None)
                if not match or inputs.get('checkpoint_file')!=match.get('checkpoint_file'):
                    raise StudioError('Выбранный checkpoint изменился. Заново откройте граф восстановления.',409)
        for existing in folder.glob('*.json') if folder.exists() else ():
            attempt=read_json(existing,{})
            pid=attempt.get('prompt_id')
            if not pid:continue
            if pid in active:
                raise StudioError('Предыдущий граф восстановления ещё в очереди: '+pid,409)
        # Job and direct routes may address the same source. Do not treat them
        # as independent while another route has an unresolved attempt.
        attempts_root=folder.parent
        for other in attempts_root.glob('*/*.json') if attempts_root.exists() else ():
            if other.parent==folder:continue
            try:attempt=read_json(other,{})
            except (OSError,ValueError,UnicodeError):continue
            if not isinstance(attempt,dict) or attempt.get('source_prompt_id')!=source:continue
            pid=attempt.get('prompt_id')
            if not pid:continue
            if pid in active:raise StudioError('Другая попытка этого графа ещё в очереди: '+pid,409)
        try:
            parsed=uuid.UUID(request_id)
            prompt_id=request_id if str(parsed)==request_id else str(uuid.uuid5(uuid.NAMESPACE_URL,namespace+':'+request_id))
        except ValueError:
            # Studio action IDs may be human-readable; current Comfy requires
            # canonical UUIDs. The deterministic mapping keeps retries stable.
            prompt_id=str(uuid.uuid5(uuid.NAMESPACE_URL,namespace+':'+request_id))
        if prompt_id in active or prompt_id in service.engine.call('/history/'+quote(prompt_id,safe='')):
            raise StudioError('ID попытки уже существует в движке; используйте новый ID.',409)
        receipt={'request_id':request_id,'prompt_id':prompt_id,'source_prompt_id':source,'output_nonce':uuid.uuid4().hex,'fingerprint':fingerprint,'acknowledged_previous_unknown':acknowledge_unknown is True,'state':'dispatching',
                 'message':'Отправка начата. Если ответ потерян, проверьте этот prompt ID в очереди и истории; автоматического повтора нет.'}
        atomic_json(path,receipt)
        sending=False
        def on_destination(project_id, source_take, take_id, target):
            receipt.setdefault('recovery_takes',[]).append({'project_id':project_id,'source_take_id':source_take,'take_id':take_id,'path':str(target)})
            atomic_json(path,receipt)
        def on_send():
            nonlocal sending
            sending=True
            receipt['state']='sending'
            atomic_json(path,receipt)
        try:
            result=_submit(service,receipt['output_nonce'],graph,prompt_id,on_destination,on_send,acknowledge_side_effects is not True)
            receipt.update(result,state='submitted')
        except Exception as exc:
            if not sending:
                receipt.update(state='failed',message='Не удалось подготовить граф восстановления: '+str(exc)[:1000])
            elif getattr(exc,'engine_validation',False):
                receipt.update(state='rejected',message='Движок отклонил граф: '+str(exc)[:1000])
            else:
                receipt.update(state='uncertain',message='Статус отправки не подтверждён. Проверьте этот prompt ID в очереди и истории; автоматического повтора нет.')
            atomic_json(path,receipt)
            return receipt
        atomic_json(path,receipt)
        return receipt
