"""Explicit barriers for the optional Deno pipeline; no external helper packs."""
import inspect
import json
import comfy.model_management as mm
import comfy.patcher_extension as patches
import torch

class StudioDenoUnloadEncoder:
    @classmethod
    def INPUT_TYPES(cls): return {'required': {'conditioning': ('CONDITIONING',), 'clip': ('CLIP',)}}
    RETURN_TYPES = ('CONDITIONING',)
    FUNCTION = 'run'
    CATEGORY = 'Studio/Deno'
    def run(self, conditioning, clip):
        release = getattr(clip, 'release_encoder', None)
        if callable(release):
            release()
            return (conditioning,)
        patcher = getattr(clip, 'patcher', None)
        if patcher is None: raise ValueError('Text encoder does not expose a managed patcher')
        method = mm.unload_model_and_clones
        kwargs = {'all_devices': True} if 'all_devices' in inspect.signature(method).parameters else {}
        method(patcher, **kwargs)
        mm.soft_empty_cache(force=True)
        return (conditioning,)

class StudioDenoUnloadLatent:
    @classmethod
    def INPUT_TYPES(cls): return {'required': {'latent': ('LATENT',)}}
    RETURN_TYPES = ('LATENT',)
    FUNCTION = 'run'
    CATEGORY = 'Studio/Deno'
    def run(self, latent):
        mm.unload_all_models()
        mm.soft_empty_cache(force=True)
        return (latent,)


class StudioEncoderMemoryBarrier(StudioDenoUnloadEncoder):
    """Retain ordinary H3 conditioning weights if the measured budget fits."""
    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {'conditioning': ('CONDITIONING',), 'clip': ('CLIP',)},
                'optional': {'model': ('MODEL',)}}

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        return float('nan')  # A previous prompt's free-memory reading is stale.

    def run(self, conditioning, clip, model=None):
        finish = getattr(clip, 'finish_conditioning', None)
        if callable(finish):
            finish(model)
            return (conditioning,)
        return super().run(conditioning, clip)

def _resident_sampling(executor, model, noise_shape, conds, model_options=None, force_full_load=False, force_offload=False):
    # This is scoped to one cloned model's sampling preparation. The process-wide
    # memory policy and unrelated models are never changed.
    device = model.load_device
    if device.type != 'cuda' or torch.cuda.get_device_properties(device).total_memory < 45 * 1024**3:
        raise ValueError('Полная загрузка модели требует основную CUDA-карту от 48 ГБ. Используйте автоматический выбор видеопамяти.')
    # A received WrapperExecutor is callable to advance the wrapper chain.
    # execute() starts its current wrapper again and would recurse indefinitely.
    return executor(model, noise_shape, conds, model_options=model_options,
                    force_full_load=True, force_offload=force_offload)

class StudioDenoResidentModel:
    @classmethod
    def INPUT_TYPES(cls): return {'required': {'model': ('MODEL',)}}
    RETURN_TYPES = ('MODEL',)
    FUNCTION = 'run'
    CATEGORY = 'Studio/Deno'
    def run(self, model):
        cloned = model.clone()
        cloned.add_wrapper_with_key(patches.WrappersMP.PREPARE_SAMPLING, 'studio_deno_resident', _resident_sampling)
        return (cloned,)


def _memory_budget(model):
    """Free/reusable allocator memory plus this model's already resident weights.

    Other models, GPUs and host RAM never count towards the budget. Unknown
    telemetry deliberately disables acceleration instead of guessing.
    """
    device = model.load_device
    if device.type != 'cuda':
        return 0, 0
    try:
        total = int(torch.cuda.get_device_properties(device).total_memory)
        available = int(mm.get_free_memory(device))
        if model.current_loaded_device() == device:
            available += int(model.loaded_size())
        return total, min(total, max(0, available))
    except Exception:
        return 0, 0


def _can_accelerate(model):
    total, available = _memory_budget(model)
    # The measured recipe peaked at 36.5 GiB. Require another 3.5 GiB of room;
    # this is a conservative eligibility bound, not an OOM guarantee.
    return total >= 45 * 1024**3 and available >= 40 * 1024**3


def _auto_resident_sampling(executor, model, noise_shape, conds, model_options=None,
                            force_full_load=False, force_offload=False):
    fast = not force_offload and _can_accelerate(model)
    print('STUDIO_DENO_MEMORY sampling_full_load=' + str(fast), flush=True)
    _notify_memory({'mode': 'accelerated' if fast else 'economical', 'phase': 'sampling'})
    try:
        return executor(model, noise_shape, conds, model_options=model_options,
                        force_full_load=fast, force_offload=force_offload)
    except torch.cuda.OutOfMemoryError:
        if not fast:
            raise
        # PREPARE_SAMPLING has not sampled a frame yet. Retry only model loading,
        # with native offloading; never resubmit a prompt or retry CUDA errors.
        mm.unload_model_and_clones(model)
        mm.soft_empty_cache(force=True)
        _notify_memory({'mode': 'economical', 'phase': 'sampling', 'reason': 'full_load_oom'})
        return executor(model, noise_shape, conds, model_options=model_options,
                        force_full_load=False, force_offload=force_offload)


def _notify_memory(decision):
    try:
        from comfy_execution.utils import get_executing_context
        from server import PromptServer
        context = get_executing_context()
        if context:
            PromptServer.instance.send_sync('studio_deno_memory',
                {**decision, 'prompt_id': context.prompt_id, 'node': context.node_id},
                PromptServer.instance.client_id)
    except Exception:
        pass  # Optional telemetry cannot block generation.


class StudioDenoAutoMemory:
    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {'model': ('MODEL',), 'conditioning': ('CONDITIONING',),
                             'width': ('INT', {'min': 64}), 'height': ('INT', {'min': 64}),
                             'frames': ('INT', {'min': 1})}}
    # A Combo output must advertise its options; STRING cannot connect to the
    # native H3MemoryOptimization Combo input during Comfy graph validation.
    RETURN_TYPES = ('MODEL', 'INT', ['Standard', 'Lower VRAM (slower)'])
    RETURN_NAMES = ('model', 'chunk_rows', 'attention_memory')
    FUNCTION = 'run'
    CATEGORY = 'Studio/Deno'

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        # VRAM is external state. Never reuse a cached decision on another job.
        return float('nan')

    def run(self, model, conditioning, width, height, frames):
        # conditioning is a dependency on the encoder-unload barrier.
        in_measured_range = 1_500_000 < width * height <= 1152 * 2048 and frames <= 243
        total, available = _memory_budget(model)
        fast = in_measured_range and total >= 45 * 1024**3 and available >= 40 * 1024**3
        decision = {
            'policy': 'auto-v1', 'mode': 'accelerated' if fast else 'economical',
            'total_bytes': total, 'available_budget_bytes': available,
            'width': width, 'height': height, 'frames': frames,
            'within_measured_range': in_measured_range}
        if fast:
            try:
                cloned = model.clone()
                cloned.add_wrapper_with_key(patches.WrappersMP.PREPARE_SAMPLING,
                                           'studio_deno_auto_resident', _auto_resident_sampling)
                model = cloned
            except Exception:
                fast = False
                decision.update(mode='economical', reason='optional_wrapper_unavailable')
        print('STUDIO_DENO_MEMORY ' + json.dumps(decision), flush=True)
        _notify_memory(decision)
        return (model, 8192 if fast else 2048, 'Standard' if fast else 'Lower VRAM (slower)')

NODE_CLASS_MAPPINGS = {'StudioDenoUnloadEncoder': StudioDenoUnloadEncoder, 'StudioDenoUnloadLatent': StudioDenoUnloadLatent,
                       'StudioUnloadTextEncoder':StudioEncoderMemoryBarrier,
                       'StudioDenoResidentModel': StudioDenoResidentModel, 'StudioDenoAutoMemory': StudioDenoAutoMemory}
