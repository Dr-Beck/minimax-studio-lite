"""CPU-only GPU identity, placement and per-hardware model settings."""
import copy
import hashlib
import json
import os
import re

from .storage import StudioError

UUID = re.compile(r'^GPU-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$', re.I)
PROFILE_FIELDS = ('h3_ref2va_model', 'h3_fl2va_model', 'h3_video_vae', 'text_encoder',
                  'h3_memory_mode', 'h3_encoder_device', 'h3_extra_lora', 'h3_extra_lora_strength')


def cards():
    from .gpu_telemetry import snapshot
    return snapshot().get('gpus', [])


def validate(value, devices=None):
    if value is None:
        return None
    fields = {'version', 'mode', 'primary_uuid', 'secondary_uuid', 'video_vae_role'}
    if not isinstance(value, dict) or set(value) - fields:
        raise StudioError('Некорректный выбор видеокарт.')
    result = {'version': 1, 'secondary_uuid': None, 'video_vae_role': 'primary', **value}
    if type(result['version']) is not int or result['version'] != 1 or result.get('mode') not in ('single', 'split'):
        raise StudioError('Выберите одну видеокарту или две карты для H3.')
    for key in ('primary_uuid', 'secondary_uuid'):
        item = result.get(key)
        if item is not None and (not isinstance(item, str) or not UUID.fullmatch(item)):
            raise StudioError('Выберите видеокарту из списка Studio.')
    if not result.get('primary_uuid') or result['video_vae_role'] not in ('primary', 'secondary'):
        raise StudioError('Не выбрана основная видеокарта.')
    if result['mode'] == 'single':
        if result['secondary_uuid'] is not None or result['video_vae_role'] != 'primary':
            raise StudioError('Для одной карты все GPU-компоненты должны использовать её.')
    elif not result['secondary_uuid'] or result['secondary_uuid'] == result['primary_uuid']:
        raise StudioError('Для двухкарточного режима выберите две разные видеокарты.')
    found = {g.get('uuid') for g in (cards() if devices is None else devices)}
    if any(result[k] not in found for k in ('primary_uuid', 'secondary_uuid') if result[k]):
        raise StudioError('Выбранная видеокарта недоступна. Выберите доступную карту; генерация на другой карте автоматически не запускается.', 409)
    return result


def resolve(settings, devices=None):
    devices = cards() if devices is None else devices
    config = validate(settings.get('gpu_execution'), devices)
    if config is None:
        visible = os.environ.get('CUDA_VISIBLE_DEVICES', '').split(',')[0].strip()
        primary = next((g for g in devices if visible and visible in (g.get('uuid'), g.get('index'))), None)
        primary = primary or max((g for g in devices if g.get('uuid')),
                                 key=lambda g: (g.get('memory_total_mb') or 0, -int(g.get('index') or 0)), default=None)
        if primary is None:
            return None  # Legacy runtime may work even without the NVIDIA sensor.
        config = {'version': 1, 'mode': 'single', 'primary_uuid': primary['uuid'], 'secondary_uuid': None, 'video_vae_role': 'primary'}
    visible = [config['primary_uuid']] + ([config['secondary_uuid']] if config['mode'] == 'split' else [])
    roles = {'dit': 0, 'text_encoder': 1 if config['mode'] == 'split' else 0,
             'video_vae': 1 if config['video_vae_role'] == 'secondary' else 0, 'audio_vae': 0, 'postprocess': 0}
    if settings.get('h3_encoder_device') == 'cpu':
        if config['mode'] == 'split':
            raise StudioError('В режиме двух карт текстовый энкодер использует вторую GPU. Выберите GPU-энкодер вместо CPU.')
        roles['text_encoder'] = 'cpu'
    digest = hashlib.sha256(json.dumps({'config': config, 'roles': roles}, sort_keys=True).encode()).hexdigest()
    return {**config, 'visible_uuids': visible, 'roles': roles, 'policy_sha256': digest,
            'devices': [copy.deepcopy(next(g for g in devices if g.get('uuid') == u)) for u in visible]}


def environment(env, plan):
    output = dict(env)
    if plan:
        output['CUDA_DEVICE_ORDER'] = 'PCI_BUS_ID'
        output['CUDA_VISIBLE_DEVICES'] = ','.join(plan['visible_uuids'])
        output['STUDIO_GPU_POLICY'] = json.dumps(plan, ensure_ascii=True)
    else:
        output.pop('STUDIO_GPU_POLICY', None)
    return output


def key(config):
    return config['mode'] + ':' + ','.join([config['primary_uuid']] + ([config['secondary_uuid']] if config['mode'] == 'split' else []))


def prepare_profiles(root, current, patch):
    """GPU selection changes placement only; the user's recipe stays unchanged."""
    result = copy.deepcopy(current)
    profiles = copy.deepcopy(current.get('gpu_profiles') or {})
    if 'gpu_execution' in patch:
        try:old = resolve(current)
        except StudioError:old = current.get('gpu_execution')
        new = resolve(current | {'gpu_execution': patch['gpu_execution'], 'h3_encoder_device': 'default'})
        if old:
            profiles[key(old)] = {f: current[f] for f in PROFILE_FIELDS}
        result['gpu_execution'] = validate(patch['gpu_execution'])
    result.update({f: patch[f] for f in PROFILE_FIELDS if f in patch})
    if result.get('gpu_execution'):
        profiles[key(result['gpu_execution'])] = {f: result[f] for f in PROFILE_FIELDS}
    result['gpu_profiles'] = profiles
    return result


def route_loaders(graph, plan):
    """Stock loaders remain valid on an isolated single GPU."""
    if not plan or plan['mode'] != 'split':
        return
    clip = graph['2']
    clip['class_type'] = 'StudioCLIPLoader'
    clip['inputs'] = {'clip_name': clip['inputs']['clip_name'], 'gpu_uuid': plan['secondary_uuid'], 'policy_sha256': plan['policy_sha256']}
    if plan['video_vae_role'] == 'secondary':
        graph['3']['class_type'] = 'StudioVAELoader'
        graph['3']['inputs'].update(gpu_uuid=plan['secondary_uuid'], policy_sha256=plan['policy_sha256'])
