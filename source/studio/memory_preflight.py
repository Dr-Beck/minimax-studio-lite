"""Conservative host-memory floor before loading H3, using actual free VRAM."""
import ctypes, os, time
from .storage import StudioError

class InsufficientRAM(StudioError):
    """Only host-memory pressure permits one idle-cache recovery attempt."""

def available_ram():
    if os.name!='nt':return None
    class Memory(ctypes.Structure):
        _fields_=[('length',ctypes.c_ulong),('load',ctypes.c_ulong)]+[(n,ctypes.c_ulonglong) for n in ('total','available','page_total','page_available','virtual_total','virtual_available','extended')]
    value=Memory();value.length=ctypes.sizeof(value)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(value)):return None
    return value.available

def check(root, settings, profile, device, owned_gpu_bytes=0, owned_cpu_bytes=0, *, estimation_only=False, dynamic_vram=False):
    from .model_paths import resolve_model
    weights=0
    for key,category in (('model','diffusion_models'),('encoder','text_encoders'),('video_vae','vae'),('audio_vae','vae')):
        name=profile.get(key)
        found=resolve_model(root/settings['comfy_path'],category,name,studio_root=root) if name else None
        if found:weights+=found[1].stat().st_size
    device=device or {}
    gpu_measured=all(type(device.get(key)) in (int,float) for key in ('memory_total_mb','memory_used_mb'))
    estimation_only=estimation_only or not gpu_measured
    free_mb=max(0,(device.get('memory_total_mb') or 0)-(device.get('memory_used_mb') or 0))
    gpu_budget=max(0,free_mb*1024**2+owned_gpu_bytes-2*1024**3)
    # Dynamic weights are file-backed: disk size minus VRAM is not a minimum
    # physical RAM requirement. Keep the existing emergency headroom check.
    minimum=max(512*1024**2,0 if dynamic_vram else weights-gpu_budget-owned_cpu_bytes)
    required=minimum+2*1024**3
    available=available_ram()
    blocking_minimum=512*1024**2 if estimation_only else minimum
    if available is not None and available<blocking_minimum:
        raise InsufficientRAM(f'Недостаточно ОЗУ компьютера: свободно {available/1024**3:.2f} ГиБ, нужно минимум {blocking_minimum/1024**3:.2f} ГиБ (не хватает {(blocking_minimum-available)/1024**2:.0f} МиБ). Это не видеопамять GPU. Закройте другие модели или выберите компактную модель H3. Генерация не запущена.',409)
    warnings=[]
    if not gpu_measured:
        warnings.append('Свободную видеопамять измерить не удалось. Оценка ОЗУ предварительная; чужая память не учитывается как свободная.')
    if available is None:
        warnings.append('Свободную ОЗУ измерить не удалось. Запас памяти для генерации не подтверждён.')
    elif available<required:
        warnings.append(f'Небольшой запас ОЗУ: свободно {available/1024**3:.2f} ГиБ, оценка с резервом {required/1024**3:.2f} ГиБ. Генерация может потребовать больше памяти.')
    return {'available_ram_bytes':available,'required_ram_bytes':int(required),'minimum_ram_bytes':int(blocking_minimum),'free_vram_mb':free_mb,'estimation_only':estimation_only,'dynamic_vram':dynamic_vram,'warnings':warnings}

def for_render(engine, config):
    from .h3_models import primary_device, memory_mode
    settings=engine.settings.get();device=primary_device(settings)
    # Credit only this verified idle renderer's allocations, never another LLM.
    identity=engine.idle_identity()
    warnings=[]
    telemetry=True
    try:
        memory=engine.call('/studio/memory',timeout=3)
        gpu=memory.get('gpu_by_uuid',{}).get((device or {}).get('uuid'),0)
        cpu=memory.get('cpu_loaded_bytes',0)
        if any(type(value) not in (int,float) or not 0<=value<float('inf') for value in (gpu,cpu)):
            raise ValueError('Invalid memory counters')
    except (StudioError,OSError,ValueError,TypeError,AttributeError):
        gpu=cpu=0;telemetry=False
        warnings.append('Диагностика памяти движка недоступна. Используется оценка без зачёта памяти загруженных моделей.')
    if telemetry and not identity.get('dynamic_vram') and settings.get('h3_memory_mode','auto')=='auto' and identity.get('memory_mode')=='normal' and device:
        budget=dict(device)
        budget['memory_used_mb']=max(0,(device.get('memory_used_mb') or 0)-gpu/1024**2)
        if memory_mode(settings,budget)=='lowvram':
            # A separate model may have loaded after the renderer started.
            # Restart only our verified idle process after freeing its cache.
            released=engine.unload_models()
            if released.get('status')!='unloaded':
                raise StudioError('Studio ещё освобождает память. Дождитесь завершения выгрузки.',409)
            engine.restart()
            deadline=time.monotonic()+90
            while time.monotonic()<deadline:
                state=engine.status(True)
                if state['status']=='ready':break
                if state['status']!='starting':raise StudioError(state.get('message','Не удалось включить Low VRAM.'),409)
                time.sleep(.25)
            else:raise StudioError('Движок ещё запускается в Low VRAM. Дождитесь готовности.',409)
            identity=engine.idle_identity()
            if identity.get('memory_mode')!='lowvram' or identity.get('vram_state')!='LOW_VRAM':
                raise StudioError('Движок не подтвердил Low VRAM. Генерация не запущена.',409)
            device=primary_device(settings);gpu=cpu=0
    profile=config['render_spec']['generation_profile']
    options={'dynamic_vram':True} if identity.get('dynamic_vram') else {}
    try:
        result=(check(engine.store.root,settings,profile,device,gpu,cpu,**options) if telemetry else
                check(engine.store.root,settings,profile,device,estimation_only=True,**options))
        result.setdefault('warnings',[]).extend(warnings)
        return result
    except InsufficientRAM:
        before=available_ram()
        # unload_models rechecks ownership before the atomic cache-release route.
        # The worker drops cached frames/latents and model references first.
        released=engine.unload_models()
        if released.get('status')!='unloaded':
            raise StudioError('Studio ещё освобождает память. Дождитесь завершения выгрузки.',409)
        engine.idle_identity()
        device=primary_device(settings)
        result=check(engine.store.root,settings,profile,device,**options)
        result['cache_recovery']={'available_ram_before_bytes':before,'status':'unloaded'}
        return result
