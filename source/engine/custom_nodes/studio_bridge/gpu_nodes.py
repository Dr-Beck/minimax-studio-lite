"""Explicit H3 component placement using the native Comfy loaders."""
import os
import json

import torch
import comfy.sd
import comfy.utils
import folder_paths
from studio.encoder_lifetime import TransientH3Encoder, retention_budget


def transient_encoder(path, device):
    def load():
        from contextlib import nullcontext
        with torch.cuda.device(device) if device.type == 'cuda' else nullcontext():
            return comfy.sd.load_clip(
                ckpt_paths=[path], embedding_directory=folder_paths.get_folder_paths('embeddings'),
                clip_type=comfy.sd.CLIPType.MINIMAX,
                model_options={'load_device': device, 'offload_device': torch.device('cpu'),
                               'initial_device': torch.device('cpu')})

    def cleanup():
        import comfy.model_management as mm
        mm.soft_empty_cache(force=True)
        print('STUDIO_H3 text_encoder released for memory pressure or explicit cleanup', flush=True)

    def retain(clip, model):
        import comfy.model_management as mm
        from studio.memory_preflight import available_ram
        if model is None:
            return {'retained': False, 'reason': 'sampling_budget_unknown'}
        # The graph barrier supplies the actual sampling model. Its already
        # resident weights are credited once, never another process's memory.
        pending = 0
        if model is not None and model.load_device == device:
            pending = max(0, model.model_size() - model.loaded_size())
        decision = retention_budget(mm.get_free_memory(device), pending,
                                    mm.minimum_inference_memory(), available_ram())
        decision.update(model=path, device=str(device))
        print('STUDIO_H3 encoder_cache ' + json.dumps(decision), flush=True)
        return decision

    return TransientH3Encoder(load, cleanup, retain=retain)


def policy():
    return json.loads(os.environ.get('STUDIO_GPU_POLICY', 'null'))


def device_for(uuid, policy_sha256):
    plan = policy()
    if not plan or plan['policy_sha256'] != policy_sha256 or uuid not in plan['visible_uuids']:
        raise ValueError('GPU placement does not match this Studio renderer')
    return torch.device('cuda', plan['visible_uuids'].index(uuid))


def identity():
    plan = policy()
    if not plan:
        return None
    actual = []
    for i in range(torch.cuda.device_count()):
        properties = torch.cuda.get_device_properties(i)
        uuid = str(properties.uuid)
        if not uuid.startswith('GPU-'):
            uuid = 'GPU-' + uuid
        actual.append({'uuid': uuid, 'ordinal': i, 'name': properties.name,
                       'memory_total_bytes': properties.total_memory, 'compute': [properties.major, properties.minor]})
    if [g['uuid'].lower() for g in actual] != [u.lower() for u in plan['visible_uuids']]:
        raise ValueError('CUDA devices differ from the requested UUIDs')
    return {**plan, 'visible_uuids': [g['uuid'] for g in actual], 'actual_devices': actual,
            'instance_id': os.environ.get('STUDIO_ENGINE_INSTANCE'), 'torch_version': torch.__version__,
            'cuda_version': torch.version.cuda, 'capabilities': {'split_encoder': True, 'secondary_video_vae': True}}


class StudioCLIPLoader:
    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {'clip_name': (folder_paths.get_filename_list('text_encoders'),),
                             'gpu_uuid': ('STRING',), 'policy_sha256': ('STRING',)}}
    RETURN_TYPES = ('CLIP',)
    FUNCTION = 'load'
    CATEGORY = 'MiniMax Studio'

    def load(self, clip_name, gpu_uuid, policy_sha256):
        device = device_for(gpu_uuid, policy_sha256)
        path = folder_paths.get_full_path_or_raise('text_encoders', clip_name)
        return (transient_encoder(path, device),)


class StudioVAELoader:
    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {'vae_name': (folder_paths.get_filename_list('vae'),),
                             'gpu_uuid': ('STRING',), 'policy_sha256': ('STRING',)}}
    RETURN_TYPES = ('VAE',)
    FUNCTION = 'load'
    CATEGORY = 'MiniMax Studio'

    def load(self, vae_name, gpu_uuid, policy_sha256):
        device = device_for(gpu_uuid, policy_sha256)
        path = folder_paths.get_full_path_or_raise('vae', vae_name)
        sd, metadata = comfy.utils.load_torch_file(path, return_metadata=True)
        with torch.cuda.device(device):
            vae = comfy.sd.VAE(sd=sd, metadata=metadata, device=device)
        vae.throw_exception_if_invalid()
        print(f'STUDIO_GPU video_vae UUID={gpu_uuid} load_device={vae.device}', flush=True)
        return (vae,)


class StudioH3CLIPLoader:
    """Keep H3 vision inference on the selected GPU, including Low VRAM.

    Comfy's generic CLIPLoader silently picks CPU in LOW_VRAM. H3's 32B
    multimodal encoder then spends minutes processing reference images there.
    Only placement is explicit here: native ModelPatcher still controls partial
    loading and CPU offload according to the available memory.
    """
    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {'clip_name': (folder_paths.get_filename_list('text_encoders'),)},
                'optional': {'device': (['default', 'cpu'],)}}

    RETURN_TYPES = ('CLIP',)
    FUNCTION = 'load'
    CATEGORY = 'MiniMax Studio'

    def load(self, clip_name, device='default'):
        import comfy.model_management
        device = torch.device('cpu') if device == 'cpu' else comfy.model_management.get_torch_device()
        path = folder_paths.get_full_path_or_raise('text_encoders', clip_name)
        return (transient_encoder(path, device),)


NODE_CLASS_MAPPINGS = {'StudioCLIPLoader': StudioCLIPLoader, 'StudioVAELoader': StudioVAELoader,
                       'StudioH3CLIPLoader': StudioH3CLIPLoader}
