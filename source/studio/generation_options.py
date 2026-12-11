"""Explicit scene overrides and read-only installed H3 LoRA inventory."""
import math
from pathlib import Path
from .storage import StudioError
from .bundled_models import TAOMATE_3STEP


def motion_full_steps(data):
    enabled = data.get('motion_full_steps', False)
    if type(enabled) is not bool:
        raise StudioError('motion_full_steps должен быть логическим значением.')
    return enabled


def motion_overrides(scene):
    """Render-only options. Use standard sampling and keep additional LoRAs."""
    return {'steps': 20, 'generation': dict(scene.get('generation') or {}, pipeline='standard', lora_enabled=False)}


def profile_key(scene):
    mode = scene.get('generation_mode', 'standard')
    if mode in ('intro','outro') and (scene.get('keyframe_model')=='ref2va' or scene.get('refmods')):
        return 'bookend_ref'
    return 'keyframes_ref' if mode == 'keyframes' and (scene.get('keyframe_model') == 'ref2va' or scene.get('refmods')) else mode


def lora_error(scene, name):
    # Model/LoRA tensors are checked on loading. A filename is neither proof of
    # incompatibility nor a reason to prohibit a user's explicit adapter choice.
    return None

def validate_options(scene):
    steps=scene.get('steps')
    if steps is not None and (type(steps) is not int or not 1<=steps<=10000):
        raise StudioError('Число шагов: от 1 до 10000.')
    options=scene.get('generation',{})
    if not isinstance(options,dict) or set(options)-{'lora','lora_strength','lora_enabled','extra_lora','extra_lora_strength','extra_loras','pipeline','deno_memory','attention'}:
        raise StudioError('Некорректные настройки генерации.')
    if 'attention' in options and options['attention'] not in ('sla', 'sage', 'comfy_kitchen'):
        raise StudioError('Выберите SLA, Sage или Comfy Kitchen.')
    from .deno_profile import validate
    validate(scene)
    if 'lora_enabled' in options and type(options['lora_enabled']) is not bool:
        raise StudioError('Некорректное включение LoRA.')
    name=options.get('lora','')
    if not isinstance(name,str) or (name and (not name.lower().endswith('.safetensors') or ':' in name or '..' in name.replace('\\','/').split('/') or name.startswith(('/', '\\')))):
        raise StudioError('Выберите LoRA из установленных файлов.')
    if name:
        error = lora_error(scene, name)
        if error:
            raise StudioError(error)
    strength=options.get('lora_strength',1.0)
    if 'extra_loras' in options:
        from .user_loras import validate_choices
        for adapter in validate_choices(options['extra_loras']):
            error = lora_error(scene, adapter['name'])
            if error:
                raise StudioError(error)
    if type(strength) not in (int,float) or not math.isfinite(strength) or not 0<=strength<=2:
        raise StudioError('Сила LoRA: от 0 до 2.')
    if 'extra_lora' in options:
        from .h3_models import validate_name
        from .user_loras import is_accelerator
        extra = validate_name(options['extra_lora'])
        if extra and is_accelerator(extra):
            raise StudioError('Выберите LoRA эффекта; ускоритель настраивается отдельно.')
    extra_strength = options.get('extra_lora_strength', 1.0)
    if type(extra_strength) not in (int,float) or not math.isfinite(extra_strength) or not 0<=extra_strength<=2:
        raise StudioError('Сила LoRA: от 0 до 2.')

def scene_profile(scene, model=None, settings=None):
    from .render_spec import FILMMAKER_PROFILE,KEYFRAME_PROFILE,REF_KEYFRAME_PROFILE
    validate_options(scene)
    from .deno_profile import selected, profile as deno_profile
    if selected(scene):
        return deno_profile(scene)
    key = profile_key(scene)
    baseline=REF_KEYFRAME_PROFILE if key=='keyframes_ref' else FILMMAKER_PROFILE if key in ('standard','bookend_ref') else KEYFRAME_PROFILE
    profile=dict(baseline)
    options=scene.get('generation',{})
    if options.get('lora','').lower() == TAOMATE_3STEP.lower():
        profile.update(steps=3, sampler='euler', scheduler='simple')
    if options.get('lora'):profile['lora']=options['lora']
    if 'lora_strength' in options:profile['lora_strength']=options['lora_strength']
    if options.get('lora_enabled') is False:
        profile['lora']=None
        profile['lora_strength']=0.0
        profile.update(steps=20, sampler='euler', scheduler='simple')
    ordinary = {key: profile[key] for key in ('steps', 'lora', 'lora_strength', 'sampler', 'scheduler')}
    from .h3_models import accelerated_steps, turbo_choice
    built_in = accelerated_steps(model or profile['model'])
    if built_in:
        profile.update(lora=None, lora_strength=0.0, steps=built_in, sampler='euler', scheduler='simple', accelerated_steps=built_in)
    from .dasiwa_profile import author_profile
    preset = author_profile(model or profile['model'])
    if preset:
        profile.update(preset)
    manual_turbo = turbo_choice(model or profile['model'], settings)
    if manual_turbo is True:
        steps = built_in or 4
        profile.update(lora=None, lora_strength=0.0, steps=steps, sampler='euler', scheduler='simple', accelerated_steps=steps)
    elif manual_turbo is False:
        profile.update(ordinary)
        profile.pop('accelerated_steps', None)
    if manual_turbo is not None:
        profile['turbo_override'] = manual_turbo
    if options.get('attention'):
        profile['attention'] = options['attention']
    if scene.get('steps') is not None:profile['steps']=scene['steps']
    if model:profile['model']=model
    if scene.get('_replay_profile'):
        profile.update(scene['_replay_profile'])
        if scene.get('steps') is not None:profile['steps']=scene['steps']
        if options.get('attention'):profile['attention']=options['attention']
        for key in ('lora', 'lora_strength'):
            if key in options:profile[key]=options[key]
        if options.get('lora_enabled') is False:
            profile.update(lora=None, lora_strength=0.0)
        profile.pop('extra_lora', None)
        profile.pop('extra_loras', None)
    if profile != baseline:profile["id"] += "-custom"
    return profile

def inventory(root,settings):
    from .model_paths import model_bases
    from .render_spec import FILMMAKER_PROFILE,KEYFRAME_PROFILE,REF_KEYFRAME_PROFILE
    names=set()
    additional=set()
    for base in model_bases(Path(root)/settings['comfy_path'],'loras',studio_root=root):
        if not base.is_dir():continue
        for path in base.rglob('*.safetensors'):
            name=path.relative_to(base).as_posix()
            if path.is_symlink() or not path.resolve().is_relative_to(base.resolve()):
                continue
            from .user_loras import is_accelerator
            if is_accelerator(name):
                # Raw EMA training checkpoints are accelerators, but only the
                # converted ComfyUI files belong in the technical selector.
                if 'comfyui' in path.name.lower() or path.name.lower()==TAOMATE_3STEP.lower():
                    names.add(name)
                continue
            # Effect adapters can have arbitrary names. Inspect their bounded
            # headers rather than requiring a magic filename or local import.
            try:
                from .user_loras import inspect
                inspect(path)
            except (StudioError,OSError,ValueError,TypeError):
                continue
            additional.add(name)
    modes = {'standard': {'generation_mode': 'standard'}, 'keyframes': {'generation_mode': 'keyframes'},
             'keyframes_ref': {'generation_mode': 'keyframes', 'keyframe_model': 'ref2va'},
             'intro': {'generation_mode': 'intro'}, 'outro': {'generation_mode': 'outro'},
             'bookend_ref': {'generation_mode':'intro','keyframe_model':'ref2va'}}
    from .h3_models import effective_model
    comfy = (Path(root)/settings['comfy_path']).resolve()
    profiles = {}
    for key, scene in modes.items():
        mode = 'ref2va' if key in ('standard','keyframes_ref','bookend_ref') else 'fl2va'
        # A configured but unavailable model is reported by render preflight.
        try: model = effective_model(comfy, settings, mode, studio_root=root)
        except StudioError: model = settings.get('h3_'+mode+'_model')
        profiles[key] = scene_profile(scene, model=model, settings=settings)
    return {'pipelines': [{'id':'standard','title':'Обычный профиль Studio','available':True}],
            'loras':sorted(names), 'all_loras':sorted(additional),
            'profiles': profiles,
            'lora_modes': {name: [key for key, scene in modes.items() if not lora_error(scene, name)] for name in sorted(names)}}
