"""Conservative provenance for native Studio H3 Euler recovery.

Only model branches whose loaders and modifications are known are eligible.
Model file metadata is inexpensive, not a content hash. Unsupported graphs
keep native sampling.
"""
import copy
import hashlib
import json
import inspect
import sys
from pathlib import Path
import torch
import folder_paths
from .euler_verified_loaders import file_token, StudioVerifiedUNETLoader, StudioVerifiedLoraLoaderModelOnly
from studio.storage import read_json

MODEL_CHAIN={'UNETLoader','LoraLoaderModelOnly','MiniMaxH3SigmaShift','H3SLAAttention',
             'ModelAttentionBackend','StudioH3TorchSettings'}
LOADER_FIELDS={'UNETLoader':('diffusion_models','unet_name'),
               'LoraLoaderModelOnly':('loras','lora_name'),
               'StudioH3CLIPLoader':('text_encoders','clip_name'),
               'CLIPLoader':('text_encoders','clip_name'),
               'VAELoader':('vae','vae_name'),'StudioVAELoader':('vae','vae_name')}


def _node_link(graph, link):
    if not isinstance(link,list) or len(link)!=2 or not isinstance(link[0],str) or type(link[1]) is not int:
        raise ValueError('Неподдерживаемая динамическая связь графа.')
    if link[0] not in graph:raise ValueError('Узел исходного графа недоступен.')
    return link[0],graph[link[0]]


def _ancestors(graph,node):
    seen=set();pending=[node]
    while pending:
        key=pending.pop()
        if key in seen:continue
        seen.add(key);row=graph[key]
        for value in row.get('inputs',{}).values():
            if isinstance(value,list) and len(value)==2 and isinstance(value[0],str) and type(value[1]) is int and value[0] in graph:
                pending.append(value[0])
    return seen

def verify_original_literals(receipt_path,sampler_id,current,allow_model_change=False,allow_workflow_change=False):
    """Legacy hashes cannot be unpacked; still compare original scalar inputs."""
    from .raw_recovery import credential_key
    receipt=read_json(receipt_path,{})
    graph=receipt.get('prompt')
    if not isinstance(graph,dict) or sampler_id not in graph:raise ValueError('Исходный граф недоступен.')
    changed=[]
    for node in _ancestors(graph,sampler_id):
        old=graph[node];new=current.get(node)
        if not isinstance(new,dict):
            changed.append(node)
            continue
        kind=old.get('class_type')
        for key,value in old.get('inputs',{}).items():
            if credential_key(key):continue
            if allow_model_change and kind in ('UNETLoader','LoraLoaderModelOnly') and key in ('unet_name','lora_name'):
                continue
            if value is None or type(value) in (str,int,float,bool):
                if new.get('inputs',{}).get(key)!=value:
                    changed.append(node)
    if changed and not allow_workflow_change:
        raise ValueError('Параметры исходного графа изменены; требуется явное продолжение.')
    return changed


def _trusted_class(name):
    import nodes
    import comfy.samplers
    from .torch_settings_node import StudioH3TorchSettings
    expected={'StudioVerifiedUNETLoader':StudioVerifiedUNETLoader,
              'StudioVerifiedLoraLoaderModelOnly':StudioVerifiedLoraLoaderModelOnly,
              'StudioH3TorchSettings':StudioH3TorchSettings}
    registered=nodes.NODE_CLASS_MAPPINGS.get(name)
    if name in expected:return registered is expected[name]
    # Comfy loads built-in extra nodes by absolute filename rather than by
    # package import; importing the same source as comfy_extras.* yields a
    # different class object. Verify the actual registered module and path.
    extras={'KSamplerSelect':'nodes_custom_sampler.py','BasicScheduler':'nodes_custom_sampler.py',
            'BasicGuider':'nodes_custom_sampler.py','MiniMaxH3SigmaShift':'nodes_minimax_h3.py',
            'ModelAttentionBackend':'nodes_model_advanced.py'}
    if name in extras and registered is not None:
        try:
            expected_path=Path(comfy.samplers.__file__).resolve().parent.parent/'comfy_extras'/extras[name]
            module=sys.modules.get(registered.__module__)
            return (Path(inspect.getfile(registered)).resolve()==expected_path.resolve() and module is not None
                    and getattr(module,name,None) is registered)
        except (TypeError,OSError):return False
    if name=='H3SLAAttention' and registered is not None:
        try:
            expected_path=Path(__file__).resolve().parents[1]/'H3SLA'/'sla_node.py'
            module=sys.modules.get(registered.__module__)
            return (Path(inspect.getfile(registered)).resolve()==expected_path.resolve() and module is not None
                    and getattr(module,'H3SLAAttention',None) is registered)
        except (TypeError,OSError):return False
    return False


def _model_chain(graph,current,sampler_id,allow_model_change=False):
    sampler=graph[sampler_id]
    gid,grow=_node_link(graph,sampler['inputs']['guider'])
    if grow.get('class_type')!='BasicGuider' or not _trusted_class('BasicGuider'):
        raise ValueError('Для частичного восстановления нужен штатный BasicGuider.')
    sid,srow=_node_link(graph,sampler['inputs']['sampler'])
    if srow.get('class_type')!='KSamplerSelect' or srow.get('inputs',{}).get('sampler_name')!='euler' or not _trusted_class('KSamplerSelect'):
        raise ValueError('Частичное восстановление доступно для штатного Euler.')
    tid,trow=_node_link(graph,sampler['inputs']['sigmas'])
    if trow.get('class_type')!='BasicScheduler' or trow.get('inputs',{}).get('scheduler')!='simple' or not _trusted_class('BasicScheduler'):
        raise ValueError('Частичное восстановление доступно для штатного расписания Simple.')
    current_guider=current.get(gid,{})
    if current_guider.get('class_type')!='BasicGuider' or current_guider.get('inputs',{}).get('model')!=grow.get('inputs',{}).get('model'):
        raise ValueError('Модель в графе восстановления изменилась.')
    key,row=_node_link(graph,grow['inputs']['model']);seen=set();loaders=[]
    replacements={'UNETLoader':'StudioVerifiedUNETLoader','LoraLoaderModelOnly':'StudioVerifiedLoraLoaderModelOnly'}
    while True:
        if key in seen:raise ValueError('Цикл в цепочке модели.')
        seen.add(key);kind=row.get('class_type')
        if kind not in MODEL_CHAIN:raise ValueError('Неподтверждённая модификация модели: '+str(kind))
        current_kind=replacements.get(kind,kind);actual=current.get(key,{})
        if not _trusted_class(current_kind) or actual.get('class_type')!=current_kind:
            raise ValueError('Не подтверждён зарегистрированный узел модели: '+key)
        actual_inputs=dict(actual.get('inputs',{}));actual_inputs.pop('studio_file_token',None)
        expected_inputs=dict(row.get('inputs',{}))
        if allow_model_change and kind in replacements:
            _,field=LOADER_FIELDS[kind]
            expected_inputs[field]=actual_inputs.get(field)
        if actual_inputs!=expected_inputs:
            raise ValueError('Параметры или цепочка модели изменились: '+key)
        if kind in replacements:
            category,field=LOADER_FIELDS[kind]
            loaders.append((key,category,field,actual_inputs[field],actual.get('inputs',{}).get('studio_file_token')))
        if kind=='UNETLoader':return loaders
        key,row=_node_link(graph,row.get('inputs',{}).get('model'))

def current_model_fingerprints(graph,current,sampler_id):
    """Compare cheap metadata, without loading or reading model content."""
    from .euler_verified_loaders import graph_file_token
    result={};available=True
    for key,category,field,name,_ in _model_chain(graph,current,sampler_id):
        token=graph_file_token(category,name)
        if token=='unavailable':available=False
        result[key+':'+field]=hashlib.sha256((name+'\0'+token).encode('utf8')).hexdigest()
    return result,available

def identity(receipt_path,sampler_id,current,device,patcher,allow_model_change=False):
    receipt=read_json(receipt_path,{})
    graph=receipt.get('prompt')
    if not isinstance(graph,dict) or sampler_id not in graph:raise ValueError('Исходный граф восстановления недоступен.')
    loaders=_model_chain(graph,current,sampler_id,allow_model_change)
    records=patcher.model_options.get('transformer_options',{}).get('_studio_model_provenance',[])
    if not isinstance(records,list) or len(records)!=len(loaders):raise ValueError('Не подтверждена загрузка всех файлов модели и LoRA.')
    metadata={};available=True
    for key,category,field,name,token in loaders:
        matches=[row for row in records if isinstance(row,dict) and row.get('node_id')==key and row.get('category')==category and row.get('name')==name]
        if len(matches)!=1:raise ValueError('Нет подтверждения загруженного файла модели: '+key)
        observed=matches[0].get('token','unavailable')
        try:
            path=folder_paths.get_full_path(category,name)
            current_token=file_token(path) if path else 'unavailable'
        except (OSError,ValueError,TypeError):current_token='unavailable'
        if current_token!=observed:observed='unavailable'
        if observed=='unavailable':available=False
        metadata[key+':'+field]=name+'\0'+str(observed)
    fingerprints={key:hashlib.sha256(value.encode('utf8')).hexdigest() for key,value in metadata.items()}
    descriptor={'scheme':'model-stat-v1','graph':graph,'models':metadata}
    identity=hashlib.sha256(json.dumps(descriptor,sort_keys=True,ensure_ascii=False,
                                      separators=(',',':'),allow_nan=False).encode('utf8')).hexdigest()
    return identity,available,fingerprints
