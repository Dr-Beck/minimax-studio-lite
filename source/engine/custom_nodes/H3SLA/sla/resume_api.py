"""Explicit H3SLA state export/import for supported Euler recovery."""
import hashlib,json
from pathlib import Path
from .resume_state import snapshot_sla_state, restore_sla_state


def package_digest():
    root=Path(__file__).resolve().parents[1]
    h=hashlib.sha256()
    for path in sorted(root.rglob('*.py')):
        h.update(path.relative_to(root).as_posix().encode());h.update(b'\0');h.update(path.read_bytes())
    return h.hexdigest()


def _state_from_closure(fn):
    cells=dict(zip(fn.__code__.co_freevars,fn.__closure__ or ()))
    if 'state' not in cells:raise ValueError('H3SLA closure has no state')
    return cells['state'].cell_contents


def attach(patcher,state,settings):
    patcher._experimental_sla_resume={'state':state,'settings':settings,'version':package_digest()}


def _verified(patcher):
    envelope=getattr(patcher,'_experimental_sla_resume',None)
    if not isinstance(envelope,dict) or envelope.get('version')!=package_digest():
        raise ValueError('H3SLA version is missing or changed')
    from . import patch as sla_patch
    import types
    wrappers=patcher.wrappers.get('diffusion_model',{}).get('h3_sla_state',[])
    override=patcher.model_options['transformer_options'].get('optimized_attention_override')
    def exact_factory_closure(fn,factory,name):
        codes=[value for value in factory.__code__.co_consts if isinstance(value,types.CodeType) and value.co_name==name]
        return type(fn) is types.FunctionType and fn.__globals__ is vars(sla_patch) and len(codes)==1 and fn.__code__ is codes[0]
    if (len(wrappers)!=1 or override is None or
        not exact_factory_closure(wrappers[0],sla_patch._make_wrapper,'wrapper') or
        not exact_factory_closure(override,sla_patch._make_override,'override') or
        _state_from_closure(wrappers[0]) is not envelope['state'] or _state_from_closure(override) is not envelope['state']):
        raise ValueError('H3SLA wrapper and attention do not share the expected state')
    return envelope



def approved_functions(patcher):
    envelope=_verified(patcher)
    wrapper=patcher.wrappers['diffusion_model']['h3_sla_state'][0]
    override=patcher.model_options['transformer_options']['optimized_attention_override']
    policy=hashlib.sha256(json.dumps(envelope['settings'],sort_keys=True,separators=(',',':')).encode()).hexdigest()
    prefix=envelope['version']+':'+policy
    return {id(wrapper):'h3-sla-wrapper:'+prefix,id(override):'h3-sla-override:'+prefix}

def export_state(patcher):
    envelope=_verified(patcher)
    encoded,tensors=snapshot_sla_state(envelope['state'])
    return {'version':envelope['version'],'settings':envelope['settings'],'state':encoded},tensors


def import_state(patcher,metadata,tensors,device,initial_fp16_flags):
    envelope=_verified(patcher)
    if metadata.get('version')!=envelope['version'] or metadata.get('settings')!=envelope['settings']:
        raise ValueError('H3SLA source version or settings differ')
    value=json.loads(metadata['state']); saved=value.get('fp16_saved')
    if saved is not None and list(initial_fp16_flags)!=saved:
        raise ValueError('H3SLA FP16 flags differ from the original process')
    restore_sla_state(envelope['state'],metadata['state'],tensors,device)
