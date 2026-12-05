"""Deno 7+1 sampling profile with the user's selected H3 text encoder."""
from pathlib import Path
from .storage import StudioError

PIPELINE = 'deno_7_1'
ASSETS = (
    ('diffusion_models', 'Minimax-h3_Singularity_ref2va_Pruned_v1.3_int8.safetensors', 20967647456, '412a7b126595a958964193f3b42513d7cf2df4196ef04223a0f05e3622949cce'),
    ('text_encoders', 'qwen3vl_32b_minimax_h3_int8_convrot.safetensors', 27141342152, 'bc2ced0fbea64757fa9acddccfc0b3f4819d1dcf1da6c124d690d368be283923'),
    ('loras', 'minimax_h3_dmd_ref2va_8step_turbo_pruned.safetensors', 2285989092, '693f41129785f31a820d32100b698cdcc42182c27c291f37f47d1ca5f38f5c20'),
    ('latent_upscale_models', 'minimax_h3_latent_upscaler_3d_bf16.safetensors', 690592992, '4f57821f5837f32f7142b67d815606dbd7550f194e5c769f7d6c3f83b146a5e6'),
)

def selected(scene):
    return scene.get('generation', {}).get('pipeline', 'standard') == PIPELINE

def validate(scene):
    options = scene.get('generation', {})
    if options.get('pipeline', 'standard') not in ('standard', PIPELINE):
        raise StudioError('Выберите обычный профиль или «Два прохода 7+1».')
    if options.get('deno_memory', 'auto') not in ('auto', 'author', 'large'):
        raise StudioError('Неизвестная политика видеопамяти для метода «Два прохода 7+1».')
    if not selected(scene):
        return
    if scene.get('generation_mode', 'standard') != 'standard':
        raise StudioError('Для ключевых кадров и составного интро/аутро выберите обычный профиль. 7+1 поддерживает обычные сцены и их продолжение.')
    if scene.get('steps') not in (None, 8) or options.get('lora_enabled') is False or options.get('lora') not in (None, '', ASSETS[2][1]) or options.get('lora_strength', 1) != 1:
        raise StudioError('«Два прохода 7+1» использует фиксированные 8 шагов и ускоритель DMD с силой 1. Дополнительная LoRA эффекта настраивается отдельно.')

def profile(scene):
    from .render_spec import FILMMAKER_PROFILE
    return {**FILMMAKER_PROFILE, 'id': 'deno-7plus1-sol-v1', 'pipeline': PIPELINE,
            'model': ASSETS[0][1], 'encoder': ASSETS[1][1], 'lora': ASSETS[2][1],
            'video_vae': 'minimax_h3_video_vae_fp16.safetensors', 'steps': 8, 'shift_audio': 3.,
            'latent_upscaler': ASSETS[3][1], 'deno_memory': 'auto',
            'attention': 'sol-attn', 'sol_tau': 1.3, 'split_step': 7}

def required_assets(settings):
    from .model_downloads import CATALOG
    from .render_spec import FILMMAKER_PROFILE
    encoder = settings.get('text_encoder') or FILMMAKER_PROFILE['encoder']
    known = next((row for row in (*CATALOG, *ASSETS) if row[0] == 'text_encoders'
                  and row[1] == Path(encoder.replace('\\', '/')).name), None)
    encoder_row = ('text_encoders', encoder, known[2] if known else None, known[3] if known else None)
    return tuple(row for row in ASSETS if row[0] != 'text_encoders') + (encoder_row,) + tuple(row for row in CATALOG if row[0] == 'vae')


def availability(root, settings):
    from .model_paths import resolve_model
    root = Path(root);comfy = root / settings['comfy_path']
    missing = []
    details = []
    for category, name, size, _ in required_assets(settings):
        found = resolve_model(comfy, category, name, studio_root=root)
        if not found or (size is not None and found[1].stat().st_size != size):
            missing.append(name)
            details.append({'name': name, 'category': category, 'path': 'engine/models/' + category + '/' + name,
                            'reason': 'Размер файла не совпадает' if found else 'Файл не найден'})
    for name in ('H3-Optimizations', 'H3-Latent-Upscaler'):
        if not (root/'engine/custom_nodes'/name/'__init__.py').is_file():
            missing.append(name)
    return {'id': PIPELINE, 'title': 'Два прохода 7+1', 'available': not missing, 'missing': missing, 'missing_files': details,
            'modes': ['standard'], 'steps': 8, 'memory_modes': ['auto'],
            'note': '7 шагов в половинном размере и 1 финальный шаг. Используется выбранный энкодер H3, включая 4-битный. FaceRefine — отдельная доработка.'}


def require_assets(root, settings):
    state = availability(root, settings)
    if state['missing']:
        paths = {row['name']: row['path'] for row in state['missing_files']}
        raise StudioError('Для «Два прохода 7+1» не хватает комплекта:\n' +
                          '\n'.join(paths.get(name, 'engine/custom_nodes/' + name) for name in state['missing']) +
                          '\nОткройте «Модели» → «Два прохода 7+1» или положите файлы в указанные папки.')

def configure_graph(graph, spec):
    """Keep native input loaders/RefMods and output publication, replace sampling only."""
    p = spec['generation_profile'];w, h = spec['width'], spec['height']
    low_w, low_h = w // 2, h // 2
    if w % 64 or h % 64:
        raise StudioError('«Два прохода 7+1» требует размеры, кратные 64; пересоздайте описание генерации.')
    def add(key, kind, **inputs): graph[key] = {'class_type': kind, 'inputs': inputs}
    graph['8']['inputs'].update(width=low_w, height=low_h)
    graph.pop('7', None)
    add('195', 'StudioDenoUnloadEncoder', conditioning=['9', 0], clip=['2', 0])
    add('191', 'ModelAttentionBackend', model=['6', 0], attention='comfy kitchen attention')
    graph['10']['inputs'].update(model=['191', 0], conditioning=['195', 0])
    graph['13']['inputs']['model'] = ['6', 0]
    add('194', 'SplitSigmas', sigmas=['13', 0], step=7)
    graph['14']['inputs']['sigmas'] = ['194', 0]
    add('196', 'LTXVSeparateAVLatent', av_latent=['14', 1])
    add('197', 'MinimaxH3LatentUpscaler3D', latent=['196', 0], model_name=p['latent_upscaler'],
        mode='scale by multiplier', **{'mode.scale': 2.}, align=32, enable_chunking=True, device='cuda', precision='bf16')
    add('198', 'LTXVConcatAVLatent', video_latent=['197', 0], audio_latent=['196', 1])
    automatic = p['deno_memory'] == 'auto'
    large = p['deno_memory'] == 'large'
    optimized_model = ['6', 0]
    if automatic:
        add('205', 'StudioDenoAutoMemory', model=optimized_model, conditioning=['195', 0],
            width=w, height=h, frames=spec['timing']['sampled_frames'])
        optimized_model = ['205', 0]
        graph['191']['inputs']['model'] = optimized_model
    elif large:
        add('205', 'StudioDenoResidentModel', model=optimized_model)
        optimized_model = ['205', 0]
        graph['191']['inputs']['model'] = optimized_model
    add('201', 'H3MemoryOptimization', model=optimized_model, fused_qkv='auto', mlp_memory='auto',
        chunk_rows=['205', 1] if automatic else 8192 if large else 2048, preserve_precision=True, precision_mode='Preserve native',
        qkv_streaming_mode='Forced', embedding_memory_mode='Auto',
        kitchen_v_memory_mode=['205', 2] if automatic else 'Standard' if large else 'Lower VRAM (slower)')
    add('209', 'BlockSparseAttention', model=['201', 0], selection='sol-attn', **{'selection.tau': 1.3},
        start_percent=.2, end_percent=1., dense_blocks='', min_tokens=12288, extra_tokens=256, sink_conditioning='exact_kv_and_rows', verbose=True)
    final_conditioning, final_latent = ['195', 0], ['198', 0]
    if spec['continuation_method'] != 'none':
        # Each pass needs context encoded at its own spatial resolution. Start
        # from reference conditioning, not the low-resolution pass's guides.
        from copy import deepcopy
        graph['210'] = deepcopy(graph['9'])
        graph['210']['inputs'].update(conditioning=['8', 0], latent=['198', 0])
        final_conditioning, final_latent = ['210', 0], ['210', 1]
    add('202', 'BasicGuider', model=['209', 0], conditioning=final_conditioning)
    add('203', 'SamplerCustomAdvanced', noise=['11', 0], guider=['202', 0], sampler=['12', 0], sigmas=['194', 1], latent_image=final_latent)
    add('204', 'StudioDenoUnloadLatent', latent=['203', 1])
    if graph['15']['class_type'] == 'StudioDecodeContinuation':
        graph['15']['inputs']['latent'] = ['204', 0]
    else:
        graph['15']['inputs']['samples'] = ['204', 0]
        graph['16']['inputs']['samples'] = ['204', 0]
    # Keep the full-resolution endpoint, including unmodified sampled audio.
    graph['17']['inputs']['latent'] = ['203', 1]


def economical_fallback(graph):
    """An already-running older renderer may lack only the optional auto node."""
    if graph.get('205', {}).get('class_type') != 'StudioDenoAutoMemory':
        return False
    model = graph.pop('205')['inputs']['model']
    graph['191']['inputs']['model'] = model
    graph['201']['inputs'].update(model=model, chunk_rows=2048, kitchen_v_memory_mode='Lower VRAM (slower)')
    return True

