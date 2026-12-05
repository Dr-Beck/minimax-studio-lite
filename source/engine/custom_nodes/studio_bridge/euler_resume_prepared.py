"""Strict, bounded hash of *prepared* H3 conditioning and model options.

Unknown objects fail explicitly; this is a prototype, not a proof of the
model weights, hooks, operating environment or external code identity.
"""
import hashlib
import math
import struct
import uuid
import types
from pathlib import Path
import torch
import comfy.conds
import comfy.model_patcher
import comfy.ldm.modules.attention as attention
from comfy.ldm.minimax.model import PackedLayout

_COND_TYPES=(comfy.conds.CONDRegular,comfy.conds.CONDNoiseShape,comfy.conds.CONDCrossAttn,
             comfy.conds.CONDConstant,comfy.conds.CONDList)

class UnsupportedPreparedState(TypeError):pass


def known_native_attention_override(obj):
    """Identify only the stock ModelPatcher closure and registered backend."""
    if type(obj) is not types.FunctionType or obj.__globals__ is not vars(comfy.model_patcher):return None
    candidates=[c for c in comfy.model_patcher.ModelPatcher.set_model_optimized_attention.__code__.co_consts
                if isinstance(c,types.CodeType) and c.co_name=='optimized_attention_override']
    if len(candidates)!=1 or obj.__code__ is not candidates[0] or obj.__code__.co_freevars!=('optimized_attention',):return None
    if not obj.__closure__ or len(obj.__closure__)!=1:return None
    target=obj.__closure__[0].cell_contents
    for name in ('pytorch','comfy_kitchen_int8'):
        registered=attention.get_attention_function(name,None)
        if registered is None or target is not registered:continue
        if set(vars(obj)) - {'container_function'}:return None
        if getattr(obj,'container_function',None) is not getattr(registered,'container_function',None):return None
        return name
    return None


def prepared_identity(conditions, options, approved_functions=None, *, lightweight=False):
    digest=hashlib.sha256();seen=set()
    approved_functions=approved_functions or {}
    def put(tag,data=b''):
        digest.update(tag);digest.update(struct.pack('>Q',len(data)));digest.update(data)
    def visit(obj, *, path=(), generated_uuid=False):
        if obj is None:put(b'N');return
        if isinstance(obj,uuid.UUID) and generated_uuid:
            # convert_cond makes this per-run marker anew. It is passed to
            # wrappers, so callers must prove there are no unknown wrappers.
            put(b'U');return
        if type(obj) is bool:put(b'B',b'1' if obj else b'0');return
        if type(obj) is int:put(b'I',str(obj).encode());return
        if type(obj) is float:
            if not math.isfinite(obj):raise UnsupportedPreparedState('Non-finite float')
            put(b'F',struct.pack('>d',obj));return
        if type(obj) is str:put(b'S',obj.encode('utf8'));return
        approved=approved_functions.get(id(obj)) if type(obj) is types.FunctionType else None
        if approved is not None:put(b'W',approved.encode());return
        known=known_native_attention_override(obj)
        if known is not None:put(b'A',known.encode());return
        if isinstance(obj,(torch.dtype,torch.device)):
            put(b'D',str(obj).encode());return
        if isinstance(obj,torch.Tensor):
            if obj.layout!=torch.strided or obj.is_nested:raise UnsupportedPreparedState('Unsupported tensor layout')
            if lightweight:
                put(b'T',str((tuple(obj.shape),str(obj.dtype),str(obj.device))).encode())
                return
            value=obj.detach().to('cpu').contiguous()
            put(b'T',str((tuple(value.shape),str(value.dtype))).encode())
            put(b'V',value.reshape(-1).view(torch.uint8).numpy().tobytes());return
        if isinstance(obj,(dict,list,tuple)) or type(obj) in _COND_TYPES or type(obj) is PackedLayout:
            marker=id(obj)
            if marker in seen:raise UnsupportedPreparedState('Cyclic prepared state')
            seen.add(marker)
            try:
                if type(obj) in _COND_TYPES:
                    put(b'C',type(obj).__name__.encode());visit(obj.cond,path=path+('cond',))
                elif type(obj) is PackedLayout:
                    put(b'P');visit(vars(obj),path=path+('layout',))
                elif isinstance(obj,dict):
                    if any(type(k) not in (str,int) and k is not None for k in obj):raise UnsupportedPreparedState('Unsupported option key')
                    put(b'M',str(len(obj)).encode())
                    for k in sorted(obj,key=lambda v:(type(v).__name__,str(v))):
                        visit(k,path=path+('key',));visit(obj[k],path=path+(k,),generated_uuid=(len(path)==3 and path[0]=='conditions' and k=='uuid'))
                else:
                    put(b'L' if isinstance(obj,list) else b'Q',str(len(obj)).encode())
                    for i,item in enumerate(obj):visit(item,path=path+(i,))
            finally:seen.remove(marker)
            return
        if type(obj) is types.FunctionType:
            closure=[]
            for name,cell in zip(obj.__code__.co_freevars,obj.__closure__ or ()):
                try:value_type=type(cell.cell_contents).__module__+'.'+type(cell.cell_contents).__qualname__
                except ValueError:value_type='empty-cell'
                closure.append([name,value_type])
            known_keys={'conditions','options','model_options','transformer_options','wrappers','callbacks','to_load_options',
                        'optimized_attention_override','diffusion_model','h3_sla_state','positive','negative','model_conds'}
            safe_path=[item if isinstance(item,int) or item in known_keys else '<key>' for item in path]
            details={'path':safe_path,'module':obj.__module__,'qualname':obj.__qualname__,
                     'file':Path(obj.__code__.co_filename).name,'bytecode_sha256':hashlib.sha256(obj.__code__.co_code).hexdigest(),
                     'closure_types':closure}
            raise UnsupportedPreparedState('Unverified function '+str(details))
        raise UnsupportedPreparedState('Unknown prepared state: '+type(obj).__module__+'.'+type(obj).__qualname__)
    visit(conditions,path=('conditions',));visit(options,path=('options',))
    return digest.hexdigest()
