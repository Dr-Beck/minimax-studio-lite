"""Scoped author sampling flag without an optional third-party node pack."""


def bind_fp16_scope(model, backend, callbacks, enabled):
    if not hasattr(backend, 'allow_fp16_accumulation'):
        raise RuntimeError('This author profile requires PyTorch with FP16 accumulation support.')
    patched = model.clone()
    previous = []

    def enter(_model):
        previous.append(backend.allow_fp16_accumulation)
        backend.allow_fp16_accumulation = bool(enabled)

    def leave(_model):
        if previous:
            backend.allow_fp16_accumulation = previous.pop()

    patched.add_callback(callbacks.ON_PRE_RUN, enter)
    patched.add_callback(callbacks.ON_CLEANUP, leave)
    return patched


class StudioH3TorchSettings:
    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {'model': ('MODEL',), 'enable_fp16_accumulation': ('BOOLEAN', {'default': True})}}

    RETURN_TYPES = ('MODEL',)
    FUNCTION = 'patch'
    CATEGORY = 'MiniMax Studio'

    def patch(self, model, enable_fp16_accumulation):
        import torch
        from comfy.patcher_extension import CallbacksMP
        return (bind_fp16_scope(model, torch.backends.cuda.matmul, CallbacksMP, enable_fp16_accumulation),)


NODE_CLASS_MAPPINGS = {'StudioH3TorchSettings': StudioH3TorchSettings}
