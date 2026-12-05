"""Model-specific defaults transcribed from the supplied C-MMH3-33 workflow.

These are the outer Settings inputs, which override the subgraph's old widgets.
Explicit scene step counts and attention overrides remain user-controlled.
"""
from pathlib import PurePosixPath

MODEL = 'dasiwa_minimax_h3_ref2va_v4_pruned_turbo_int8.safetensors'
TITLE = 'dasiwa_minimax_h3_ref2va_v4_pruned_turbo'


def author_profile(name, title=''):
    filename = PurePosixPath(str(name).replace('\\', '/')).name.casefold()
    if filename != MODEL or str(title).casefold() not in ('', TITLE):
        return None
    return {
        'id': 'dasiwa-ref2va-v4-turbo-cmmh3-33',
        'author_preset': 'DaSiWa v4 Turbo · C-MMH3-33',
        'accelerated_steps': 4, 'steps': 4,
        'lora': None, 'lora_strength': 0.0,
        'sampler': 'euler', 'scheduler': 'simple', 'denoise': 1.0,
        'shift_video': 10.0, 'shift_audio': 3.0,
        'attention': 'comfy_kitchen', 'fp16_accumulation': True,
        # In the supplied graph BasicScheduler receives the model BEFORE
        # MiniMaxH3SigmaShift; the guider receives the shifted clone.
        'scheduler_model': 'pre_shift',
        'encoder': 'qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors',
        'video_vae': 'minimax_h3_video_vae_int8_convrot.safetensors',
        'audio_vae': 'minimax_h3_audio_vae_fp32.safetensors',
    }


def configure_graph(graph, profile, *, scheduler=True):
    """Match author sampling settings without its editor or disabled post stages."""
    if not profile.get('author_preset'):
        return
    source = graph['6']['inputs']['model']
    graph['776'] = {'class_type': 'StudioH3TorchSettings', 'inputs': {
        'model': source, 'enable_fp16_accumulation': profile['fp16_accumulation']}}
    graph['6']['inputs']['model'] = ['776', 0]
    if profile['attention'] == 'comfy_kitchen':
        graph['7'] = {'class_type': 'ModelAttentionBackend', 'inputs': {
            'model': ['6', 0], 'attention': 'comfy kitchen attention'}}
    else:
        graph['7']['inputs']['enabled'] = profile['attention'] == 'sla'
    if scheduler and profile['scheduler_model'] == 'pre_shift':
        graph['13']['inputs']['model'] = ['776', 0]
