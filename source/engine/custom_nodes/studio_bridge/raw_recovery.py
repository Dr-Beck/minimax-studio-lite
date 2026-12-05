"""Durable, explicit recovery for supported direct ComfyUI /prompt workflows."""
import copy
import hashlib
import json
import logging
import os
import re
import uuid
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from studio.storage import atomic_json, read_json

ROOT=Path(__file__).resolve().parents[3]
BASE=ROOT/'runtime'/'raw-recovery'
ENABLE_PARTIAL_EULER=True  # Enable eligible partial Euler checkpoints; unsupported graphs remain native.
ENABLE_RECOVERY_CLASS_GATE=False
RECOVERY_BUDGET_BYTES=16 * 1024**3
TYPES={'SamplerCustomAdvanced':{0:'LATENT',1:'LATENT'},'KSampler':{0:'LATENT'},
       'KSamplerAdvanced':{0:'LATENT'},'VAEDecode':{0:'IMAGE'},
       'VAEDecodeTiled':{0:'IMAGE'},'VAEDecodeAudio':{0:'AUDIO'}}

def directory(prompt_id):
    if not isinstance(prompt_id,str) or not 1<=len(prompt_id)<=256:raise ValueError('Invalid prompt id')
    return BASE/hashlib.sha256(prompt_id.encode()).hexdigest()

def token(node,slot,run_id):
    return hashlib.sha256((str(run_id)+"\0"+str(node)+'\0'+str(slot)).encode()).hexdigest()

def credential_key(name):
    # Normalize camelCase/PascalCase and separators without matching ordinary
    # token counts such as max_tokens, token_count or token_budget.
    key=re.sub(r'([A-Z]+)([A-Z][a-z])',r'\1_\2',str(name))
    key=re.sub(r'([a-z0-9])([A-Z])',r'\1_\2',key).lower().replace('-','_')
    return (key in {'password','passwd','api_key','access_token','refresh_token','secret','authorization',
                    'credential','token','auth_token','bearer_token','api_token'}
            or key.endswith(('_api_key','_password','_secret','_access_token','_refresh_token',
                             '_auth_token','_bearer_token','_api_token')))

def redact_secrets(graph):
    """Do not persist credential widget values; caller must supply them again."""
    def clean(value):
        if isinstance(value,list):return [clean(item) for item in value]
        if isinstance(value,dict):
            result={}
            for name,item in value.items():
                secret=credential_key(name)
                link=(isinstance(item,list) and len(item)==2 and isinstance(item[0],str)
                      and item[0] in graph and type(item[1]) is int)
                result[name]='' if secret and not link else clean(item)
            return result
        return value
    value=copy.deepcopy(graph)
    for node in value.values():
        if isinstance(node,dict) and isinstance(node.get('inputs'),dict):
            node['inputs']=clean(node['inputs'])
    return value

def output_edges(graph):
    """Find connected, potentially serializable outputs from registered node classes."""
    try:
        import nodes
        mappings = nodes.NODE_CLASS_MAPPINGS
    except ImportError:
        mappings = {}
    edges = {}
    for consumer in graph.values():
        for value in consumer.get('inputs', {}).values():
            if not (isinstance(value, list) and len(value) == 2 and isinstance(value[0], str)
                    and type(value[1]) is int and value[1] >= 0):
                continue
            source = graph.get(value[0], {})
            name = source.get('class_type', '')
            if name.startswith(('StudioRawCheckpoint', 'StudioRawLoad')):
                continue
            cls = mappings.get(name)
            try:
                outputs = getattr(cls, 'RETURN_TYPES', ())
                typ = outputs[value[1]] if isinstance(outputs, (tuple, list)) and value[1] < len(outputs) else TYPES.get(name, {}).get(value[1])
            except Exception:
                logging.warning('Raw recovery could not inspect output %s/%s', value[0], value[1])
                continue
            # Runtime objects and literal text may contain credentials or cannot be
            # reconstructed safely. Unknown custom types are attempted as data.
            if not isinstance(typ, str) or typ.upper() in {'MODEL','CLIP','VAE','STRING','*'}:
                continue
            edges[(value[0], value[1])] = typ
    # Only retain the last image in a processing chain. A completed image at
    # an output node is still checkpointed, so a failed save can be retried
    # even when the sampler checkpoint could not be written. Non-image values
    # (including sampler latents and audio) keep their existing protection.
    consumers = {node: set() for node in graph}
    for consumer, row in graph.items():
        for value in row.get('inputs', {}).values():
            if (isinstance(value, list) and len(value) == 2 and
                    isinstance(value[0], str) and type(value[1]) is int and value[0] in consumers):
                consumers[value[0]].add(consumer)
    image_nodes = {node for (node, _), typ in edges.items() if typ.upper() == 'IMAGE'}
    def redundant_image(node):
        def covered(current, seen):
            if current in seen:
                return False
            cls = mappings.get(graph.get(current, {}).get('class_type', ''))
            if getattr(cls, 'OUTPUT_NODE', False):
                return False
            if current in image_nodes:
                return True
            children = consumers.get(current, ())
            return bool(children) and all(covered(child, seen | {current}) for child in children)
        children = consumers.get(node, ())
        return bool(children) and all(covered(child, {node}) for child in children)
    return {edge: typ for edge, typ in edges.items()
            if typ.upper() != 'IMAGE' or not redundant_image(edge[0])}

def inject(prompt_id,graph,run_id,selected=None):
    original=copy.deepcopy(graph); edges=output_edges(original)
    if selected is not None:edges={key:typ for key,typ in edges.items() if key in selected}
    if not edges:return None
    for index,((node,slot),typ) in enumerate(edges.items()):
        new='studio-recovery-'+str(index)
        while new in graph:new+='x'
        for consumer in graph.values():
            for key,value in consumer.get('inputs',{}).items():
                if value == [node,slot]:consumer['inputs'][key]=[new,0]
        graph[new]={'class_type':'StudioRawCheckpointGeneric','inputs':{'value':[node,slot],
            'prompt_id':prompt_id,'node_id':node,'slot':slot,'run_id':run_id,'value_type':typ}}
    return original

def euler_samplers(graph):
    found=[]
    for node,row in graph.items():
        if row.get('class_type')!='SamplerCustomAdvanced':continue
        inputs=row.get('inputs',{})
        sampler=inputs.get('sampler');sigmas=inputs.get('sigmas')
        if not (isinstance(sampler,list) and len(sampler)==2 and isinstance(sigmas,list) and len(sigmas)==2):continue
        select=graph.get(sampler[0],{});schedule=graph.get(sigmas[0],{})
        if (select.get('class_type')=='KSamplerSelect' and select.get('inputs',{}).get('sampler_name')=='euler'
            and schedule.get('class_type')=='BasicScheduler' and schedule.get('inputs',{}).get('scheduler')=='simple'):
            found.append(node)
    return found


def instrument_model_loaders(graph,original,sampler_id):
    """Wrap only the supported, explicit model chain; return False otherwise."""
    from .euler_verified_loaders import graph_file_token
    row=original.get(sampler_id,{});link=row.get('inputs',{}).get('guider')
    if not isinstance(link,list) or len(link)!=2:return False
    guider=original.get(link[0],{})
    if guider.get('class_type')!='BasicGuider':return False
    link=guider.get('inputs',{}).get('model');seen=set();loaders=[]
    allowed={'UNETLoader','LoraLoaderModelOnly','MiniMaxH3SigmaShift','H3SLAAttention',
             'ModelAttentionBackend','StudioH3TorchSettings'}
    while isinstance(link,list) and len(link)==2 and isinstance(link[0],str):
        node=link[0]
        if node in seen or node not in original or node not in graph:return False
        seen.add(node);source=original[node];kind=source.get('class_type');inputs=source.get('inputs',{})
        if kind not in allowed:return False
        if kind=='UNETLoader':
            loaders.append((node,'StudioVerifiedUNETLoader','diffusion_models',inputs.get('unet_name')))
            break
        if kind=='LoraLoaderModelOnly':loaders.append((node,'StudioVerifiedLoraLoaderModelOnly','loras',inputs.get('lora_name')))
        link=inputs.get('model')
    else:return False
    for node,kind,category,name in loaders:
        if not isinstance(name,str) or not name:return False
        row=graph[node]
        if row.get('class_type') not in (original[node].get('class_type'),kind):return False
        row['class_type']=kind
        row['inputs']['studio_file_token']=graph_file_token(category,name)
    return True

def instrument_euler(graph,node,prompt_id,run_id,resume=False):
    row=graph[node]
    row['class_type']='StudioEulerRecoverySampler'
    row['inputs'].update(source_prompt_id=prompt_id,source_node_id=node,source_run_id=run_id,resume=resume)


def partial_checkpoint(folder,node,run_id,filename=None):
    from studio.euler_checkpoint import checkpoint_path
    key=token(node,0,run_id);path=(folder/filename) if filename else checkpoint_path(folder,key)
    warning=read_json(folder/('sampler-'+key+'.warning.json'),{})
    if not path.is_file():return None,warning
    try:
        from safetensors import safe_open
        with safe_open(str(path),framework='pt',device='cpu') as file:
            meta=file.metadata() or {};keys=set(file.keys())
            required={'x','x_before','denoised','latent','noise','sigmas','cpu_rng'}
            if meta.get('format')!='euler-completed-step-v2' or not required.issubset(keys):raise ValueError('Invalid checkpoint structure')
            step=int(meta['step']);total=file.get_slice('sigmas').get_shape()[0]-1
            if not 0<=step<total:raise ValueError('Invalid completed step')
        return {'node_id':node,'completed_steps':step+1,'total_steps':total,'kind':'h3_euler_simple',
                'identity_scheme':meta.get('identity_scheme','legacy-sha-v1'),
                'model_metadata_available':meta.get('model_metadata_available')=='True',
                '_model_fingerprints':json.loads(meta.get('model_fingerprints','{}')),
                'checkpoint_file':path.name},warning
    except Exception:
        return None,{'node_id':node,'error':'Промежуточный checkpoint повреждён или недоступен; сохранён прежний граф.'}

def build_recovery(prompt_id):
    folder=directory(prompt_id); receipt=read_json(folder/'workflow.json',{})
    if receipt.get('prompt_id')!=prompt_id or not isinstance(receipt.get('prompt'),dict):raise ValueError('Workflow not found')
    graph=copy.deepcopy(receipt['prompt']); found=[];warnings=list(receipt.get('warnings',[]));run_id=receipt.get('run_id','')
    # Persisted edge descriptions also work when a custom node is unavailable
    # after restart. Old receipts use the original static type table.
    edges = receipt.get('edges')
    if not isinstance(edges,list):
        edges=[{'node_id':node,'slot':slot,'type':typ} for node,row in graph.items()
               for slot,typ in TYPES.get(row.get('class_type'),{}).items()]
    for edge in edges:
        node,slot,typ=edge['node_id'],edge['slot'],edge['type']
        key=token(node,slot,run_id);meta=read_json(folder/(key+'.json'),{})
        failure=read_json(folder/(key+'.error.json'),{})
        if failure:warnings.append(failure)
        if meta.get('prompt_id')!=prompt_id or meta.get('node_id')!=node or meta.get('slot')!=slot or meta.get('type')!=typ or not (folder/(key+'.safetensors')).is_file():continue
        new='studio-restore-'+key[:24]
        while new in graph:new+='x'
        for consumer in graph.values():
            for name,value in consumer.get('inputs',{}).items():
                if value == [node,slot]:consumer['inputs'][name]=[new,0]
        generic=meta.get('output_list',False)
        graph[new]={'class_type':'StudioRawLoadGeneric' if generic else 'StudioRawLoad'+typ.title(),
                    'inputs':{'prompt_id':prompt_id,'node_id':node,'slot':slot,'run_id':run_id}}
        if generic:graph[new]['inputs']['value_type']=typ
        found.append({'node_id':node,'slot':slot,'type':typ,'artifact_id':key,
                      'data_url':f'/studio/recovery/{prompt_id}/artifact/{key}/data',
                      'metadata_url':f'/studio/recovery/{prompt_id}/artifact/{key}/metadata'})
    partial=[]
    verified_partial={}
    if receipt.get('samplers'):
        from studio.euler_checkpoint import available as available_euler
        verified_partial={row['node_id']:row for row in available_euler(ROOT,prompt_id,verify=False)}
    for node in receipt.get('samplers',[]):
        selected=verified_partial.get(node)
        item,failure=partial_checkpoint(folder,node,run_id,selected.get('checkpoint_file') if selected else None)
        if failure:warnings.append(failure)
        if item and (node not in verified_partial or item.get('checkpoint_file')!=verified_partial[node].get('checkpoint_file')):
            warnings.append({'node_id':node,'error':'Контрольная сумма промежуточного checkpoint не совпала; используйте исходный граф или новый дубль.'})
            continue
        if item and node in graph:
            try:
                trial=copy.deepcopy(graph)
                if not instrument_model_loaders(trial,receipt['prompt'],node):
                    raise ValueError('Не удалось подтвердить исходную цепочку модели.')
                instrument_euler(trial,node,prompt_id,run_id,resume=True)
                from studio.euler_checkpoint import checkpoint_candidates
                key=token(node,0,run_id)
                candidates=checkpoint_candidates(folder,key)
                versions=[]
                for candidate in candidates:
                    if not candidate.is_file():continue
                    prior,_=partial_checkpoint(folder,node,run_id,candidate.name)
                    if prior:versions.append({'checkpoint_file':candidate.name,'completed_steps':prior['completed_steps']})
                item['checkpoint_versions']=versions
                trial[node]['inputs'].update(checkpoint_file=item['checkpoint_file'],
                    checkpoint_candidates=json.dumps([p.name for p in candidates if p.is_file()]))
                if item['identity_scheme']=='legacy-sha-v1':
                    item['model_metadata_state']='legacy-unverified'
                else:
                    try:
                        from .euler_provenance import current_model_fingerprints
                        actual,available=current_model_fingerprints(receipt['prompt'],trial,node)
                        item['model_metadata_state']=('unknown' if not available or not item['model_metadata_available']
                            else 'matching-metadata' if actual==item['_model_fingerprints'] else 'changed')
                    except Exception:
                        item['model_metadata_state']='unknown'
                item.pop('_model_fingerprints',None)
                graph=trial;partial.append(item)
            except Exception as exc:
                warnings.append({'node_id':node,'error':'Частичное восстановление недоступно: '+str(exc)[:300]})
    if partial:
        warnings.append({'error':'Модель проверяется по недорогим метаданным файла, не по содержимому; версия загруженного кода не подтверждена. При продолжении в отдельный дубль результат и декодирование VAE могут отличаться.'})
        if any(item.get('identity_scheme')=='legacy-sha-v1' for item in partial):
            warnings.append({'error':'Checkpoint старой версии: прежние model и prepared hashes невозможно сверить без исходных данных; параметры исходного графа проверяются, но совпадение подготовленного conditioning не подтверждено.'})
        if any(item.get('model_metadata_state')=='changed' for item in partial):
            warnings.append({'error':'Метаданные файла модели изменились. Можно продолжить в новый дубль по явному выбору; результат может отличаться, исходный checkpoint сохраняется.'})
        if any(item.get('model_metadata_state')=='matching-metadata' for item in partial):
            warnings.append({'error':'Метаданные файла модели совпадают; это не подтверждает совпадение содержимого модели.'})
        if any(not item.get('model_metadata_available') and item.get('identity_scheme')!='legacy-sha-v1' for item in partial):
            warnings.append({'error':'Метаданные загруженной модели недоступны; совпадение модели не подтверждено.'})
    message = ('Restore credentials and edit missing inputs if needed, then submit this prompt explicitly. Replaced upstream nodes are not required by the restored links.'
               if found or partial else 'No checkpoint is available; this workflow still requires its original upstream work.')
    if partial:
        message += (' For direct /prompt without a Studio job, first confirm that the original renderer has stopped and its queue is clear; '
                    'edit every output destination to a new path or take, review possible differences, '
                    'then submit with a new prompt_id. Custom nodes can have side effects and must be reviewed.')
    return {'prompt_id':prompt_id,'prompt':graph,'checkpoints':found,'partial_samplers':partial,'warnings':warnings,'message':message}

def install():
    import execution
    from aiohttp import web
    from server import PromptServer
    from .raw_recovery_retention import install as install_retention
    install_retention(root=lambda: ROOT, base=lambda: BASE)
    original=execution.validate_prompt
    if getattr(original,'_studio_raw_recovery',False):return
    old_put=execution.PromptQueue.put
    def gated_put(queue, item):
        # Comfy PromptQueue uses an RLock; marker creation precedes the
        # Studio-side final queue check, closing the submission race.
        with queue.mutex:
            def reject(reason):
                body={'error':{'type':'prompt_queue_conflict','message':reason,
                               'details':'No prompt was queued.',
                               'extra_info':{'agent_guide_url':'/studio/agent-guide',
                                             'diagnostics_url':f'/studio/prompt-diagnostics/{item[1]}'}}}
                raise web.HTTPConflict(text=json.dumps(body),content_type='application/json')
            if (ROOT/'runtime/data-cleanup-request.json').is_file():
                reject('Studio cleanup is pending; prompt was not queued.')
            from studio.deletion_guard import queue_rejection
            reason=queue_rejection(ROOT,item[2])
            if reason:reject(reason)
            if ENABLE_RECOVERY_CLASS_GATE and isinstance(item[3],dict) and item[3].get('_studio_recovery_class_check') is True:
                from .recovery_class_check import verified_classes
                kinds={row.get('class_type') for row in item[2].values() if isinstance(row,dict)}
                if any(not isinstance(kind,str) for kind in kinds) or set(verified_classes(sorted(kinds)))!=kinds:
                    reject('Recovery node classes changed or could not be verified; review side effects before retrying.')
            return old_put(queue,item)
    execution.PromptQueue.put=gated_put
    @PromptServer.instance.routes.post('/studio/deletion-check')
    async def deletion_check(request):
        from studio.storage import Store, identifier
        from .deletion_check import independent
        try:
            data=await request.json()
            pid=identifier(data.get('project_id'))
            folder=Store(ROOT).project_dir(pid)
            return web.json_response({'independent':independent(PromptServer.instance.prompt_queue,folder)})
        except Exception:
            logging.exception('Cannot prove project independence')
            return web.json_response({'independent':False})
    @PromptServer.instance.routes.post('/studio/recovery-class-check')
    async def recovery_class_check(request):
        from .recovery_class_check import verified_classes
        try:
            data=await request.json();names=data.get('classes')
            if not isinstance(names,list) or len(names)>1024 or any(not isinstance(x,str) for x in names):
                return web.json_response({'verified':[]},status=400)
            return web.json_response({'verified':verified_classes(names)})
        except Exception:
            logging.exception('Cannot verify recovery classes')
            return web.json_response({'verified':[]},status=500)
    reservations=set()
    async def validate_inner(prompt_id,prompt,targets):
        if (directory(prompt_id)/'workflow.json').is_file():
            return (False, {'type':'duplicate_prompt_id',
                            'message':'This prompt ID already has a saved workflow. Use a new UUID to preserve the previous result.',
                            'details':str(prompt_id), 'extra_info':{}}, [], {})
        valid=await original(prompt_id,prompt,targets)
        if not valid[0]:return valid
        run_id=uuid.uuid4().hex
        before=copy.deepcopy(prompt)
        all_edges=output_edges(before)
        if not all_edges:return valid
        candidate=copy.deepcopy(before)
        inject(prompt_id,candidate,run_id)
        checked=await original(prompt_id,candidate,targets)
        # Comfy may report a valid prompt while silently dropping individual
        # invalid output branches. Instrumentation must preserve precisely the
        # outputs already accepted for the user's original prompt/targets.
        def keeps_outputs(result):
            return bool(result[0]) and set(result[2]) == set(valid[2])
        selected=set(all_edges); warnings=[]
        if not keeps_outputs(checked):
            # A custom validator may reject the wildcard. Keep every edge that
            # validates, instead of discarding protection for the entire graph.
            selected=set(); candidate=copy.deepcopy(before);checked=valid
            for edge,typ in all_edges.items():
                trial=copy.deepcopy(before)
                inject(prompt_id,trial,run_id,selected | {edge})
                trial_check=await original(prompt_id,trial,targets)
                if keeps_outputs(trial_check):
                    selected.add(edge);candidate=trial;checked=trial_check
                else:
                    warnings.append({'node_id':edge[0],'slot':edge[1],'type':typ,
                                     'error':'Checkpoint insertion failed workflow validation; original link retained.'})
            logging.warning('Raw recovery: %s links could not be instrumented',len(warnings))
        samplers=[]
        for node in (euler_samplers(before) if ENABLE_PARTIAL_EULER else []):
            trial=copy.deepcopy(candidate)
            if not instrument_model_loaders(trial,before,node):
                warnings.append({'node_id':node,'error':'Неподтверждённая цепочка модели; обычный запуск сохранён.'})
                continue
            instrument_euler(trial,node,prompt_id,run_id)
            trial_check=await original(prompt_id,trial,targets)
            if keeps_outputs(trial_check):
                samplers.append(node);candidate=trial;checked=trial_check
            else:
                warnings.append({'node_id':node,'error':'Промежуточный sampler checkpoint не подключён; обычный запуск сохранён.'})
        try:
            atomic_json(directory(prompt_id)/'workflow.json',{'prompt_id':prompt_id,'run_id':run_id,
                'prompt':redact_secrets(before),'warnings':warnings,'samplers':samplers,
                'edges':[{'node_id':n,'slot':slot,'type':typ} for (n,slot),typ in all_edges.items() if (n,slot) in selected]})
        except Exception:
            logging.exception('Raw recovery workflow could not be saved; original workflow retained')
            return valid
        prompt.clear();prompt.update(candidate)
        return checked
    async def validate(prompt_id,prompt,targets):
        if prompt_id in reservations:
            return (False, {'type':'duplicate_prompt_id',
                            'message':'This prompt ID is already being submitted. Check its status or use a new UUID.',
                            'details':str(prompt_id),'extra_info':{}}, [], {})
        reservations.add(prompt_id)
        try:return await validate_inner(prompt_id,prompt,targets)
        finally:reservations.discard(prompt_id)
    validate._studio_raw_recovery=True
    execution.validate_prompt=validate
    @PromptServer.instance.routes.get('/studio/recovery')
    async def list_recoveries(request):
        records=[]
        if BASE.is_dir():
            for folder in BASE.iterdir():
                if not folder.is_dir():continue
                receipt=read_json(folder/'workflow.json',{})
                pid=receipt.get('prompt_id')
                if not isinstance(pid,str) or directory(pid)!=folder:continue
                try:
                    item=build_recovery(pid)
                    records.append({'prompt_id':pid,'checkpoints':item['checkpoints'],'partial_samplers':item['partial_samplers'],'warnings':item['warnings'],
                                    'recovery_url':'/studio/recovery/'+pid})
                except (ValueError,OSError):continue
        return web.json_response({'recoveries':records})
    @PromptServer.instance.routes.get('/studio/recovery/{prompt_id}/artifact/{key}/{kind}')
    async def artifact(request):
        pid=request.match_info['prompt_id'];key=request.match_info['key'];kind=request.match_info['kind']
        try:
            receipt=build_recovery(pid)
            if kind not in ('data','metadata') or not any(item['artifact_id']==key for item in receipt['checkpoints']):
                raise ValueError('Checkpoint not found')
            path=directory(pid)/(key+('.safetensors' if kind=='data' else '.json'))
            return web.FileResponse(path)
        except (ValueError,OSError):return web.json_response({'error':'Checkpoint not found'},status=404)
    @PromptServer.instance.routes.get('/studio/recovery/{prompt_id}')
    async def recovery(request):
        try:return web.json_response(build_recovery(request.match_info['prompt_id']))
        except (ValueError,OSError) as exc:return web.json_response({'error':str(exc)},status=404)

# Tensor structures are encoded as JSON metadata and safetensors; pickle is never used.
class RecoveryBudgetExceeded(RuntimeError):
    pass

@contextmanager
def recovery_budget(value):
    """Serialize optional raw writes across processes; never block a render."""
    import torch
    BASE.parent.mkdir(parents=True, exist_ok=True)
    lock_path = BASE.parent/'raw-recovery-budget.lock'
    with lock_path.open('a+b') as lock:
        lock.seek(0, os.SEEK_END)
        if not lock.tell(): lock.write(b'0'); lock.flush()
        lock.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise RecoveryBudgetExceeded('Raw checkpoint skipped: recovery storage budget is busy; render continues') from None
        try:
            def tensor_bytes(obj):
                if getattr(obj, 'is_nested', False) and callable(getattr(obj, 'unbind', None)):
                    return sum(tensor_bytes(item) for item in obj.unbind())
                if isinstance(obj, torch.Tensor): return obj.numel() * obj.element_size()
                if isinstance(obj, dict): return sum(tensor_bytes(item) for item in obj.values())
                if isinstance(obj, (tuple, list)): return sum(tensor_bytes(item) for item in obj)
                return 0
            used = 0
            if BASE.is_dir():
                for folder in BASE.iterdir():
                    if not folder.is_dir() or folder.is_symlink(): continue
                    for path in folder.iterdir():
                        if (path.name.endswith('.safetensors') or ('.safetensors.' in path.name and path.name.endswith('.partial'))) and not path.is_symlink():
                            used += path.stat().st_size
            # Include a generous header allowance before copying tensor data to CPU.
            if used + tensor_bytes(value) + 1024 * 1024 > RECOVERY_BUDGET_BYTES:
                raise RecoveryBudgetExceeded('Raw checkpoint skipped: raw recovery storage exceeds 16 GiB budget; render continues')
            def check(path):
                if used + path.stat().st_size > RECOVERY_BUDGET_BYTES:
                    raise RecoveryBudgetExceeded('Raw checkpoint skipped: raw recovery storage exceeds 16 GiB budget; render continues')
            yield check
        finally:
            lock.seek(0)
            if os.name == 'nt': msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else: fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

def save_value(value,prompt_id,node_id,slot,run_id,typ,output_list=False):
    import torch
    from safetensors.torch import save_file
    folder=directory(prompt_id)
    key=token(node_id,slot,run_id);partial=folder/(key+'.partial.safetensors'); tensors={}
    def encode(obj, labels=False):
        if isinstance(obj,torch.Tensor) and getattr(obj,'is_nested',False):
            if obj.layout != torch.strided:raise TypeError('Unsupported nested tensor layout: '+str(obj.layout))
            return {'torch_nested':[encode(x) for x in obj.unbind()]}
        if getattr(obj,'is_nested',False) and callable(getattr(obj,'unbind',None)):
            return {'nested':[encode(x) for x in obj.unbind()]}
        if isinstance(obj,torch.Tensor):
            name='t'+str(len(tensors));tensors[name]=obj.detach().cpu().contiguous();return {'tensor':name}
        if isinstance(obj,dict) and all(isinstance(k,str) for k in obj):
            for k in obj:
                if credential_key(k):
                    raise TypeError('Checkpoint contains a credential field')
            return {'dict':{k:encode(v, labels=(typ=='LATENT' and k=='labels' and isinstance(v,(tuple,list)))) for k,v in obj.items()}}
        if isinstance(obj,tuple):return {'tuple':[encode(v,labels=labels) for v in obj]}
        if isinstance(obj,list):return {'list':[encode(v,labels=labels) for v in obj]}
        # Retain legacy LATENT labels, but never persist arbitrary text or
        # token-shaped values from unknown custom structures.
        if type(obj) is str:
            if labels and re.fullmatch(r'[A-Za-z][A-Za-z _-]{0,31}',obj):return {'scalar':obj}
            raise TypeError('Unsupported text value in checkpoint')
        if obj is None or type(obj) in (int,float,bool):return {'scalar':obj}
        raise TypeError('Unsupported checkpoint value: '+type(obj).__name__)
    try:
        folder.mkdir(parents=True,exist_ok=True)
        with recovery_budget(value) as check:
            structure=encode(value)
            save_file(tensors,str(partial))
            check(partial)
            os.replace(partial,folder/(key+'.safetensors'))
            atomic_json(folder/(key+'.json'),{'prompt_id':prompt_id,'node_id':node_id,'slot':slot,'type':typ,'structure':structure,'output_list':output_list})
        (folder/(key+'.error.json')).unlink(missing_ok=True)
    except Exception as exc:
        if isinstance(exc,(TypeError,RecoveryBudgetExceeded)):
            logging.info('Raw checkpoint %s/%s was skipped: %s',node_id,slot,str(exc)[:300])
        else:
            logging.exception('Could not save raw checkpoint %s/%s',node_id,slot)
        try:atomic_json(folder/(key+'.error.json'),{'node_id':node_id,'slot':slot,'type':typ,'error':str(exc)[:1000]})
        except OSError:pass
        try:partial.unlink(missing_ok=True)
        except OSError:pass
    return (value,)

def load_value(prompt_id,node_id,slot,run_id,typ):
    import comfy.nested_tensor
    import torch
    from safetensors.torch import load_file
    folder=directory(prompt_id);key=token(node_id,slot,run_id);meta=read_json(folder/(key+'.json'),{})
    if (meta.get('prompt_id'),meta.get('node_id'),meta.get('slot'),meta.get('type'))!=(prompt_id,node_id,slot,typ):raise ValueError('Checkpoint identity mismatch')
    tensors=load_file(str(folder/(key+'.safetensors')))
    def decode(obj):
        if 'tensor' in obj:return tensors[obj['tensor']]
        if 'torch_nested' in obj:return torch.nested.nested_tensor([decode(v) for v in obj['torch_nested']])
        if 'nested' in obj:return comfy.nested_tensor.NestedTensor(tuple(decode(v) for v in obj['nested']))
        if 'dict' in obj:return {k:decode(v) for k,v in obj['dict'].items()}
        if 'tuple' in obj:return tuple(decode(v) for v in obj['tuple'])
        if 'list' in obj:return [decode(v) for v in obj['list']]
        if 'scalar' in obj:return obj['scalar']
        raise ValueError('Invalid checkpoint structure')
    return (decode(meta['structure']),)

@lru_cache(maxsize=1)
def node_classes():
    result={}
    for typ in ('LATENT','IMAGE','AUDIO'):
        def checkpoint_type(value_type):
            class Checkpoint:
                @classmethod
                def INPUT_TYPES(cls):return {'required':{'value':(value_type,), 'prompt_id':('STRING',), 'node_id':('STRING',),'slot':('INT',),'run_id':('STRING',)}}
                RETURN_TYPES=(value_type,);FUNCTION='save';CATEGORY='MiniMax Studio/Recovery'
                def save(self,value,prompt_id,node_id,slot,run_id):return save_value(value,prompt_id,node_id,slot,run_id,value_type)
            return Checkpoint
        def load_type(value_type):
            class Load:
                @classmethod
                def INPUT_TYPES(cls):return {'required':{'prompt_id':('STRING',),'node_id':('STRING',),'slot':('INT',),'run_id':('STRING',)}}
                RETURN_TYPES=(value_type,);FUNCTION='load';CATEGORY='MiniMax Studio/Recovery'
                def load(self,prompt_id,node_id,slot,run_id):return load_value(prompt_id,node_id,slot,run_id,value_type)
            return Load
        result['StudioRawCheckpoint'+typ.title()]=checkpoint_type(typ)
        result['StudioRawLoad'+typ.title()]=load_type(typ)
    class GenericCheckpoint:
        INPUT_IS_LIST=True
        OUTPUT_IS_LIST=(True,)
        RETURN_TYPES=('*',);FUNCTION='save';CATEGORY='MiniMax Studio/Recovery'
        @classmethod
        def INPUT_TYPES(cls):return {'required':{'value':('*',),'prompt_id':('STRING',),'node_id':('STRING',),'slot':('INT',),'run_id':('STRING',),'value_type':('STRING',)}}
        def save(self,value,prompt_id,node_id,slot,run_id,value_type):
            save_value(value,prompt_id[0],node_id[0],slot[0],run_id[0],value_type[0],output_list=True)
            return (value,)
    class GenericLoad:
        OUTPUT_IS_LIST=(True,)
        RETURN_TYPES=('*',);FUNCTION='load';CATEGORY='MiniMax Studio/Recovery'
        @classmethod
        def INPUT_TYPES(cls):return {'required':{'prompt_id':('STRING',),'node_id':('STRING',),'slot':('INT',),'run_id':('STRING',),'value_type':('STRING',)}}
        def load(self,prompt_id,node_id,slot,run_id,value_type):
            return load_value(prompt_id,node_id,slot,run_id,value_type)
    result['StudioRawCheckpointGeneric']=GenericCheckpoint
    result['StudioRawLoadGeneric']=GenericLoad
    return result
