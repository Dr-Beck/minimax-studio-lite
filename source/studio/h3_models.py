"""Installed H3 model choices. Read bounded safetensors headers, never tensors."""
import hashlib
import json
import os
import re
from functools import lru_cache
from pathlib import Path

from .model_paths import model_bases, resolve_model, iter_model_files, safe_model_file
from .storage import StudioError

FIELDS = {'ref2va': 'h3_ref2va_model', 'fl2va': 'h3_fl2va_model'}
MAX_HEADER = 16 * 1024 * 1024
VIDEO_VAES = ('minimax_h3_video_vae_fp16.safetensors', 'minimax_h3_video_vae_int8_convrot.safetensors')


def accelerated_steps(name, title=''):
    """Known distilled weights; quantization alone does not imply acceleration."""
    from .dasiwa_profile import author_profile
    preset = author_profile(name, title)
    if preset:
        return preset['steps']
    identity = (str(name).replace('\\', '/').rsplit('/', 1)[-1] + ' ' + title).casefold()
    # Hybrid is the FL2VA/Ref2VA merge, not distillation. The installed plain
    # Hybrid V2 (Civitai 3314675, SHA256 4cb8e1eaa9c3...) is NOT Turbo V2
    # (3314686, 37c17fd91971...). Only explicit Turbo variants get this profile.
    compact = re.sub(r'[^a-z0-9]', '', identity)
    if 'dasiwa' in compact and re.search(r'hybrid(?:8turbo|turbov[234]|v[234]turbo)', compact):
        return 8
    match = re.search(r'(?:turbo|distill)[\w .-]*?([68])[-_ ]?steps?\b', identity)
    return int(match[1]) if match else None


def turbo_choice(name, settings=None):
    key = str(name).replace('\\', '/').casefold()
    return (settings or {}).get('h3_turbo_models', {}).get(key)


def validate_turbo_models(value):
    if not isinstance(value, dict):
        raise StudioError('Некорректные признаки Turbo-моделей.')
    normalized = {}
    for name, choice in value.items():
        key = validate_name(name).casefold()
        if not key or type(choice) is not bool or key in normalized:
            raise StudioError('Для каждой модели задайте Turbo: включено или выключено; удалите запись для автоподбора.')
        normalized[key] = choice
    return normalized


def default_vae(comfy, studio_root=None):
    """Prefer the edition default, or the one available compatible VAE."""
    lite = False
    if studio_root is not None:
        from .storage import read_json
        try:
            build = read_json(Path(studio_root) / 'BUILD.json', {})
        except (OSError, ValueError, TypeError):
            build = {}
        lite = isinstance(build, dict) and build.get('edition') == 'lite'
    preferred, alternate = (VIDEO_VAES[1], VIDEO_VAES[0]) if lite else VIDEO_VAES
    if resolve_model(comfy, 'vae', preferred, studio_root=studio_root):
        return preferred
    if resolve_model(comfy, 'vae', alternate, studio_root=studio_root):
        return alternate
    return preferred


def selected_vae(comfy, value, studio_root=None, *, allow_missing=False):
    name = validate_name(value)
    if not name:
        return default_vae(comfy, studio_root)
    if Path(name).name not in VIDEO_VAES:
        raise StudioError('Выберите поддерживаемый видео-VAE MiniMax H3: FP16 или INT8 ConvRot.')
    found = resolve_model(comfy, 'vae', name, studio_root=studio_root)
    if not found and allow_missing:
        return name
    if not found or found[0].replace('\\', '/').casefold() != name.casefold():
        raise StudioError('Выбранный видео-VAE не найден: ' + name + '. Откройте «Подключения → Модели» и скачайте недостающие файлы.', 409)
    # The real loader validates tensors; here reject incomplete/incorrect files.
    with found[1].open('rb') as stream:
        length = int.from_bytes(stream.read(8), 'little')
        if not 2 <= length <= MAX_HEADER or length + 8 >= found[1].stat().st_size:
            raise StudioError('Файл видео-VAE повреждён или ещё не скачан.')
        try:
            header = json.loads(stream.read(length))
        except (ValueError, UnicodeError) as exc:
            raise StudioError('Некорректный заголовок видео-VAE.') from exc
    if not isinstance(header, dict) or not all(k in header for k in ('latents_mean', 'latents_std', 'decoder.mask_token', 'quant_conv.weight')):
        raise StudioError('Это не видео-VAE MiniMax H3.')
    return found[0]


def default_model(mode):
    from .render_spec import FILMMAKER_PROFILE, KEYFRAME_PROFILE
    return (FILMMAKER_PROFILE if mode == 'ref2va' else KEYFRAME_PROFILE)['model']


def primary_device(settings=None):
    from .gpu_telemetry import snapshot
    devices = snapshot().get('gpus', [])
    from .gpu_policy import resolve
    plan = resolve(settings or {}, devices)
    return plan['devices'][0] if plan else None


def automatic_model(comfy, mode, device=None, studio_root=None):
    """Choose installed defaults independently of GPU size. Never change a recipe on GPU switch."""
    default = default_model(mode)
    def fallback(reason):
        if not resolve_model(comfy,'diffusion_models',default,studio_root=studio_root):
            # Preserve compact-only installations, but prefer other compatible weights over INT4.
            compact = None
            for base in model_bases(comfy,'diffusion_models',studio_root=studio_root):
                if not base.is_dir():continue
                for path in iter_model_files(base, sort=True):
                    if not path.name.lower().endswith('.safetensors') or not safe_model_file(path, base):continue
                    try:details=inspect(path)
                    except (OSError,ValueError,TypeError):continue
                    if details['mode_known'] and mode in details['modes'] and mode not in details['experimental_modes']:
                        candidate = {'model':path.relative_to(base).as_posix(),'reason':'Найдена установленная совместимая модель H3. Файлы не копируются.'}
                        if 'int4' in (path.name + str(details.get('quantization', ''))).lower():
                            compact = compact or candidate
                            continue
                        return candidate
            if compact:
                return compact
        return {'model':default,'reason':reason}
    return fallback('Модель не зависит от выбранной GPU. Экономия памяти использует выгрузку весов в RAM.')


def effective_model(comfy, settings, mode, studio_root=None):
    chosen = settings.get(FIELDS[mode], '')
    if chosen:
        return selected_model(comfy, chosen, mode, studio_root=studio_root)
    return automatic_model(comfy, mode, primary_device(settings), studio_root=studio_root)['model']


def memory_mode(settings, device=None):
    choice = settings.get('h3_memory_mode', 'auto')
    if choice != 'auto':
        return choice
    device = device if device is not None else primary_device(settings)
    if not device:return 'lowvram'
    total=device.get('memory_total_mb') or 0
    used=device.get('memory_used_mb')
    free=(total-used) if used is not None else 0
    return 'normal' if total>=45*1024 and free>=40*1024 else 'lowvram'


def validate_name(value):
    if not isinstance(value, str) or len(value) > 2048:
        raise StudioError('Выберите модель H3 из списка.')
    name = value.replace('\\', '/')
    if name and (name.startswith('/') or ':' in name or '\x00' in name or
                 any(p in ('', '.', '..') for p in name.split('/')) or
                 not name.lower().endswith('.safetensors')):
        raise StudioError('Выберите модель H3 в формате safetensors. Для GGUF нужен другой загрузчик.')
    return name


@lru_cache(maxsize=256)
def _inspect(path, size, mtime_ns):
    with Path(path).open('rb') as handle:
        length = int.from_bytes(handle.read(8), 'little')
        if not 2 <= length <= MAX_HEADER or length + 8 > size:
            raise ValueError('Некорректный заголовок safetensors')
        raw = handle.read(length)
    header = json.loads(raw)
    if not isinstance(header, dict):
        raise ValueError('Некорректный заголовок safetensors')
    keys = set(header)
    prefixes = ('', 'model.diffusion_model.', 'diffusion_model.')
    if not any(all(prefix + k in keys for k in ('video_patch_proj.weight', 'audio_patch_proj.weight',
                                               'token_refiner.final_norm.weight')) for prefix in prefixes):
        raise ValueError('Это не основная модель MiniMax H3')
    for key, tensor in header.items():
        if key == '__metadata__':
            continue
        offsets = tensor.get('data_offsets') if isinstance(tensor, dict) else None
        if not isinstance(offsets, list) or len(offsets) != 2 or any(type(x) is not int for x in offsets) or not 0 <= offsets[0] <= offsets[1] <= size - 8 - length:
            raise ValueError('Файл модели повреждён или ещё не скачан полностью')
    metadata = header.get('__metadata__', {})
    if not isinstance(metadata, dict):
        metadata = {}
    title = str(metadata.get('modelspec.title', ''))[:300]
    # A hybrid's base_model may name FL2VA while its final title names Ref2VA.
    # Use the final artifact's name/title, never infer compatibility from its base.
    identity = (Path(path).name + ' ' + title).lower()
    modes = [mode for mode in FIELDS if re.search('ref2v|ref2av' if mode == 'ref2va' else 'fl2v|fl2av', identity)]
    # Explicit user-requested trial, not a claim of FL runtime compatibility.
    experimental_modes = []
    from .dasiwa_profile import author_profile
    if (author_profile(path, title) or Path(path).name.casefold() == 'dasiwaminimaxh3_dasiwahybridv2_int8.safetensors'
            or title.casefold() == 'dasiwa_minimax_h3_ref2va_v2_pruned_hybrid'):
        experimental_modes = ['fl2va']
        modes = list(dict.fromkeys([*modes, 'ref2va', 'fl2va']))
    bits = (Path(path).name + ' ' + str(metadata.get('quantization.bits', ''))).lower()
    quant = 'NVFP4' if 'nvfp4' in bits else 'INT4 / INT8' if 'int4' in bits and 'int8' in bits else 'INT4' if 'int4' in bits else 'INT8' if 'int8' in bits else 'BF16' if 'bf16' in bits else 'FP16' if 'fp16' in bits else 'Формат не указан'
    return {'title': title, 'modes': modes or list(FIELDS), 'mode_known': bool(modes), 'experimental_modes': experimental_modes,
            'author_profile': author_profile(path, title),
            'quantization': quant, 'accelerated_steps': accelerated_steps(path, title),
            'header_sha256': hashlib.sha256(raw).hexdigest()}


def inspect(path):
    stat = path.stat()
    return dict(_inspect(str(path), stat.st_size, stat.st_mtime_ns))


def selected_model(comfy, value, mode, studio_root=None):
    name = validate_name(value)
    if not name:
        return None
    found = resolve_model(comfy, 'diffusion_models', name, studio_root=studio_root)
    if not found or found[0].replace('\\', '/').casefold() != name.casefold():
        raise StudioError('Выбранная модель H3 не найдена: ' + name + '. Откройте «Модели H3» и обновите список.')
    try:
        details = inspect(found[1])
    except (OSError, ValueError, TypeError) as exc:
        raise StudioError('Не удалось подключить модель H3: ' + name + '. ' + str(exc)) from exc
    if mode not in details['modes']:
        raise StudioError('Эта модель предназначена для ' + '/'.join(details['modes']).upper() + ', а здесь нужен ' + mode.upper() + '.')
    return found[0]


def inventory(root, settings):
    studio_root = root
    from .discovery import encoders
    comfy = (Path(root) / settings['comfy_path']).resolve()
    models, seen = [], set()
    folders = model_bases(comfy, 'diffusion_models', studio_root=root)
    for base in folders:
        if not base.is_dir():
            continue
        for path in iter_model_files(base):
                filename = path.name
                if not filename.lower().endswith('.safetensors'):
                    continue
                name = path.relative_to(base).as_posix()
                if name.casefold() in seen or not safe_model_file(path, base):
                    continue
                seen.add(name.casefold())
                try:
                    details = inspect(path)
                    models.append({'id': name, 'name': filename, 'bytes': path.stat().st_size,
                                   'folder': str(base), **details})
                except (OSError, ValueError, TypeError):
                    # Unrelated checkpoints and unfinished downloads are not selectable.
                    continue
    device = primary_device(settings)
    vaes = []
    for name in VIDEO_VAES:
        found = resolve_model(comfy, 'vae', name, studio_root=studio_root)
        if found:
            vaes.append({'id': found[0].replace('\\', '/'), 'name': name, 'bytes': found[1].stat().st_size})
    from .generation_options import inventory as lora_inventory
    return {'models': sorted(models, key=lambda x: x['name'].casefold()),
            'loras': lora_inventory(root, settings)['all_loras'],
            'extra_lora': settings.get('h3_extra_lora', ''), 'extra_lora_strength': settings.get('h3_extra_lora_strength', 1.0),
            'video_vaes': vaes, 'video_vae': settings.get('h3_video_vae', ''),
            'automatic_video_vae': default_vae(comfy, studio_root=root),
            'selected': {mode: settings.get(field, '') for mode, field in FIELDS.items()},
            'turbo_models': dict(settings.get('h3_turbo_models', {})),
            'defaults': {mode: default_model(mode) for mode in FIELDS},
            'automatic': {mode: automatic_model(comfy, mode, device, studio_root=root) for mode in FIELDS},
            'device': device, 'memory_mode': settings.get('h3_memory_mode', 'auto'),
            'effective_memory_mode': memory_mode(settings, device),
            'encoder_device': settings.get('h3_encoder_device', 'default'),
            'folders': [str(p) for p in folders if p.is_dir()],
            'encoders': encoders(comfy, studio_root=root), 'text_encoder': settings.get('text_encoder', ''),
            'encoder_folder': str((Path(root) / 'engine/models/text_encoders').resolve()),
            'note': 'Список проверяет формат файлов, а не качество генерации. Новые модели требуют пробы.'}
