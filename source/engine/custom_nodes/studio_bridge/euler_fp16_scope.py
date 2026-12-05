"""Narrow recognition of the audited Studio FP16-scope callback pair.

Only this exact reviewed source version is recognized. Unknown callback code,
backend, closure state or source bytes refuse experimental partial resume.
"""
import hashlib,json,sys,types
from pathlib import Path
import torch

SOURCE_SHA256='ea391dc9506ef1d531d5795a5d5c960afa652ae2f96a2feedacd6aa7a451324f'


def _same_code(a,b):
    fields=('co_code','co_names','co_varnames','co_freevars','co_cellvars','co_argcount','co_kwonlyargcount')
    if any(getattr(a,key)!=getattr(b,key) for key in fields) or len(a.co_consts)!=len(b.co_consts):return False
    for x,y in zip(a.co_consts,b.co_consts):
        if isinstance(x,types.CodeType) and isinstance(y,types.CodeType):
            if not _same_code(x,y):return False
        elif type(x) is not type(y) or x!=y:return False
    return True


def _code_children(source):
    top=compile(source,'<verified-studio-fp16>','exec')
    bind=next(c for c in top.co_consts if isinstance(c,types.CodeType) and c.co_name=='bind_fp16_scope')
    return {c.co_name:c for c in bind.co_consts if isinstance(c,types.CodeType)}


def approved_fp16_callbacks(patcher):
    callbacks=[fn for groups in patcher.callbacks.values() for entries in groups.values() for fn in entries]
    if not callbacks:return {}
    if len(callbacks)!=2:raise ValueError('Unverified model-patcher callbacks')
    validated={}
    for fn in callbacks:
        if type(fn) is not types.FunctionType:raise ValueError('Unverified callback type')
        module=sys.modules.get(fn.__module__)
        if module is None or fn.__globals__ is not vars(module):raise ValueError('Unverified callback module')
        path=Path(getattr(module,'__file__',''))
        if path.name!='torch_settings_node.py' or not path.is_file():raise ValueError('Unverified FP16 source path')
        raw=path.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=SOURCE_SHA256:raise ValueError('Unverified FP16 source version')
        children=_code_children(raw.decode('utf-8-sig'))
        if fn.__code__.co_name not in ('enter','leave') or not _same_code(fn.__code__,children[fn.__code__.co_name]):
            raise ValueError('Unverified FP16 callback code')
        cells=dict(zip(fn.__code__.co_freevars,fn.__closure__ or ()))
        if cells.get('backend') is None or cells['backend'].cell_contents is not torch.backends.cuda.matmul:
            raise ValueError('Unverified FP16 backend')
        previous=cells.get('previous')
        if previous is None or type(previous.cell_contents) is not list:raise ValueError('Unverified FP16 history')
        validated[fn.__code__.co_name]=(fn,cells)
    if set(validated)!={'enter','leave'}:raise ValueError('Incomplete FP16 callback pair')
    enter,leave=validated['enter'][1],validated['leave'][1]
    previous=enter['previous'].cell_contents
    if previous is not leave['previous'].cell_contents or len(previous)!=1 or type(previous[0]) is not bool:
        raise ValueError('FP16 callback history differs')
    if 'enabled' not in enter or type(enter['enabled'].cell_contents) is not bool:
        raise ValueError('Unverified FP16 setting')
    enabled=enter['enabled'].cell_contents
    if getattr(torch.backends.cuda.matmul,'allow_fp16_accumulation',None) is not enabled:
        raise ValueError('Current FP16 setting differs from callback')
    # Values participate in a hash only and are never written as plaintext.
    semantic=hashlib.sha256(json.dumps({'source_sha256':SOURCE_SHA256,'previous':previous[0],
                                       'enabled':enabled},sort_keys=True).encode()).hexdigest()
    return {id(fn):'studio-fp16-'+name+':'+semantic for name,(fn,_) in validated.items()}
