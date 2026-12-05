"""Explicit versioned H3SLA sampler state codec.

Version and wrapper identity MUST be verified by the caller. A production
implementation needs an explicit API in H3SLA, not closure introspection.
"""
import json
import re
import torch

_FIELDS={'calls','dense','step','n_steps','last_step_index','summarized','seq','kept','blocks','pinned',
         'backend','dense_backend','failed','fp16_saved','call_idx','prev_lut'}
_COUNTS={'calls','dense','step','n_steps','seq','kept','blocks','pinned','call_idx'}


def snapshot_sla_state(state):
    if set(state)!=_FIELDS:raise ValueError('Unknown H3SLA state schema')
    if state['failed'] is not None:raise ValueError('H3SLA reported a kernel failure; exact resume is not established')
    for key in _COUNTS:
        if type(state[key]) is not int or state[key]<0:raise ValueError('Invalid H3SLA counter: '+key)
    if state['last_step_index'] is not None and (type(state['last_step_index']) is not int or state['last_step_index']<0):
        raise ValueError('Invalid H3SLA step index')
    if type(state['summarized']) is not bool:raise ValueError('Invalid H3SLA summary flag')
    for key in ('backend','dense_backend'):
        value=state[key]
        if value is not None and (type(value) is not str or not re.fullmatch(r'[A-Za-z0-9_.-]{1,100}',value)):
            raise ValueError('Unknown H3SLA backend identity')
    flags=state['fp16_saved']
    if flags is not None and (type(flags) is not tuple or len(flags)!=2 or any(x is not None and type(x) is not bool for x in flags)):
        raise ValueError('Unknown H3SLA precision flags')
    luts=state['prev_lut']
    if type(luts) is not dict or any(type(k) is not int or k<0 or not isinstance(v,torch.Tensor) or v.dtype!=torch.int32 for k,v in luts.items()):
        raise ValueError('Unknown H3SLA LUT state')
    meta={key:state[key] for key in _FIELDS-{'prev_lut'}}
    meta['lut_keys']=sorted(luts)
    tensors={'sla_lut_'+str(k):v.detach().to('cpu').contiguous() for k,v in luts.items()}
    return json.dumps(meta,sort_keys=True,separators=(',',':')),tensors


def restore_sla_state(state, encoded, tensors, device):
    meta=json.loads(encoded)
    if set(meta)!=(_FIELDS-{'prev_lut'})|{'lut_keys'}:raise ValueError('Unknown saved H3SLA state schema')
    flags=meta['fp16_saved']
    if flags is not None:meta['fp16_saved']=tuple(flags)
    keys=meta.pop('lut_keys')
    if type(keys) is not list or any(type(k) is not int or k<0 for k in keys) or len(keys)!=len(set(keys)):
        raise ValueError('Invalid saved H3SLA LUT keys')
    expected={'sla_lut_'+str(k) for k in keys}
    if set(tensors)!=expected:raise ValueError('Saved H3SLA LUT files do not match metadata')
    meta['prev_lut']={k:tensors['sla_lut_'+str(k)].to(device=device).clone() for k in keys}
    snapshot_sla_state(meta) # validate the complete value before touching active state
    state.clear();state.update(meta)
