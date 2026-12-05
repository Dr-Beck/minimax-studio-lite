"""Connect eligible native Euler samplers to the registered recovery adapter."""
import copy
import re
from comfy.k_diffusion.sampling import sample_euler
from comfy.samplers import KSAMPLER
from .euler_resume_adapter import euler_adapter


def candidate_sampler(sampler, checkpoint, identity, *, resume=False,
                      h3_verified=False, identity_complete=False,
                      unknown_wrappers=True, after_saved=None, on_checkpoint_error=None, state_io=None,
                      output_path=None,on_published=None,allow_unverified=False,model_metadata_available=True,model_fingerprints=None,versioned_output=False,fallback_paths=(),on_fallback=None,storage_budget=None):
    """Keep all unsupported sampling on its original native implementation.

    Flags are assertions by an integration caller, not evidence. No public
    endpoint or Studio graph should use this until those assertions are proven
    from actual model, files, conditions, graph, hooks and renderer state.
    """
    reasons=[]
    if not isinstance(sampler,KSAMPLER) or sampler.sampler_function is not sample_euler:
        reasons.append('Sampler is not native Euler')
    if getattr(sampler,'extra_options',{}).get('s_churn',0)!=0:
        reasons.append('Euler churn requires additional random state')
    if getattr(sampler,'inpaint_options',{}).get('random',False):
        reasons.append('Random inpaint option has not been validated')
    if not h3_verified:reasons.append('H3 model identity not established')
    if not identity_complete or not isinstance(identity,str) or not re.fullmatch('[a-f0-9]{64}',identity):
        reasons.append('Complete model/graph identity not established')
    if unknown_wrappers:reasons.append('Sampler or model has unverified wrappers')
    if reasons:
        if resume:raise ValueError('; '.join(reasons))
        return sampler,{'enabled':False,'warnings':reasons}
    wrapped=copy.copy(sampler)
    wrapped.sampler_function=euler_adapter(checkpoint,identity,resume=resume,
        after_saved=after_saved,on_checkpoint_error=on_checkpoint_error,state_io=state_io,
        output_path=output_path,on_published=on_published,allow_unverified=allow_unverified,
        model_metadata_available=model_metadata_available,model_fingerprints=model_fingerprints,versioned_output=versioned_output,
        fallback_paths=fallback_paths,on_fallback=on_fallback,storage_budget=storage_budget)
    return wrapped,{'enabled':True,'warnings':[]}
