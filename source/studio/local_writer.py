"""A single owned, lazy llama.cpp writer. External servers are never unloaded."""
import atexit
import copy
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import secrets
import subprocess
import threading
import time

from .storage import StudioError, atomic_json, read_json
from .gguf_catalog import inventory
from .writer_downloads import WriterDownloads, PRESETS, repository
from .writer_catalog import CATALOG_VERSION
from .writer_runtime import catalog as runtime_catalog, installed as runtime_installed, runtime_directory, variant_info



class ContextMemoryError(StudioError):
    """The owned engine confirmed an allocation failure during loading/probe."""


class WriterStartError(StudioError):
    """A runtime failed to start, rather than invalid user input."""


def _start_error(details):
    if 'invalid ggml type' in str(details).lower():
        return 'Движок не читает формат весов этой GGUF. Выберите совместимую GGUF или подключите локальный сервер, поддерживающий этот формат.'
    return 'Модель не загрузилась. Подробности в runtime/logs/local-writer.log'


def _out_of_memory(text):
    text = str(text).lower()
    return any(x in text for x in ('out of memory', 'cuda_error_out_of_memory',
        'cuda error 2', 'failed to allocate cuda', 'failed to allocate memory',
        'cannot allocate memory', 'not enough memory', 'insufficient memory',
        'failed to allocate buffer', 'failed to allocate compute buffers', 'std::bad_alloc'))

def _q4_incompatible(text):
    """Only describe a cache incompatibility when the engine reports one."""
    lines = str(text).lower().splitlines()
    return any(('error' in line or 'fail' in line or 'not supported' in line or 'unsupported' in line)
               and any(part in line for part in ('flash attention', 'flash_attn', 'quantized v cache', 'cache type'))
               for line in lines)


def _actual_context(props):
    if not isinstance(props, dict): return None
    value = (props.get('default_generation_settings') or {}).get('n_ctx')
    return value if type(value) is int and value > 0 else None


def _search_context(attempt, maximum, cached=None):
    """Use a 10240-token grid based at 32768, plus the exact model limit."""
    if cached:
        try: return attempt(cached), cached
        except ContextMemoryError: pass
    if not maximum:
        try: return attempt(0), 0
        except ContextMemoryError: maximum = None
    if maximum:
        try: return attempt(maximum), maximum
        except ContextMemoryError: pass
        upper = maximum
    else:
        upper = None
    # The first reduction from 64K is 32K; below it use the requested 10K steps.
    candidates = [32768, 22528, 12288, 2048, 1024]
    lower = None
    last = None
    for candidate in candidates:
        if upper is not None and candidate >= upper: continue
        try:
            actual = attempt(candidate); lower = candidate; last = (actual, candidate); break
        except ContextMemoryError: upper = candidate
    if lower is None:
        raise WriterStartError('Не удалось загрузить модель даже с минимальным контекстом: недостаточно памяти.', 409)
    if upper is None:
        # Unknown model limit: grow geometrically, then refine on the same grid.
        while True:
            candidate = 32768 + max(1, (lower - 32768) // 10240 * 2 + 1) * 10240
            try:
                actual = attempt(candidate); last = (actual, candidate)
                if actual < candidate: return actual, candidate
                lower = candidate
            except ContextMemoryError:
                upper = candidate; break
    grid = [1024, 2048, 12288, 22528] + list(range(32768, upper, 10240))
    grid = [n for n in grid if lower < n < upper]
    while grid:
        mid = len(grid)//2; candidate = grid[mid]
        try:
            actual = attempt(candidate); lower = candidate; last = (actual, candidate); grid = grid[mid+1:]
        except ContextMemoryError:
            upper = candidate; grid = grid[:mid]
    # The last trial may have failed; restore the best owned process.
    if last and lower != candidate:
        return attempt(lower), lower
    return last

class LocalWriter:
    def __init__(self, settings):
        self.settings=settings;self.root=settings.store.root
        self.lock=threading.RLock();self.requests=ThreadPoolExecutor(max_workers=1,thread_name_prefix='studio-writer');self.process=None
        self.state={'status':'offline','message':'Модель выгружена','busy':False}
        self.signature=None;self.base_url=None;self.api_key=None;self.cache={};self.models=[];self.last_used=0
        self.downloads=WriterDownloads(self.root);self.closed=threading.Event()
        self.setup_lock=threading.Lock();self.setup=None
        self.loading_cancel=threading.Event();self.idle_thread=None
        self.progress=None;self.progress_context=threading.local()
        self.pending_path=self.root/'data/private/writer-pending.json';self.pending_thread=None
        self.automatic_paused_by_agent=False
        self.context_reprobe=False
        atexit.register(self.close)

    def scan(self, extra=None):
        roots=[self.root/'models/writer',Path.home()/'.lmstudio/models']
        config=read_json(self.root/'data/private/writer-library.json',{})
        roots += [Path(p) for p in config.get('roots',[])]
        if extra:
            if not isinstance(extra,str) or len(extra)>2048 or '\x00' in extra:raise StudioError('Укажите путь к папке моделей.')
            path=Path(extra.strip().strip('"')).expanduser().resolve()
            if path.is_file() and path.suffix.lower()=='.gguf':path=path.parent
            if not path.is_dir():raise StudioError('Папка моделей не найдена.')
            if str(path) not in config.get('roots',[]):
                config.setdefault('roots',[]).append(str(path))
                atomic_json(self.root/'data/private/writer-library.json',config)
            roots.append(path)
        from .gpu_telemetry import snapshot
        cards=snapshot()['gpus']
        configured=self.settings.get().get('builtin_devices','auto')
        available=any(g.get('uuid') and (g.get('memory_total_mb') or 0)-(g.get('memory_used_mb') or 0)>2048 for g in cards)
        kind='cpu' if configured=='cpu' or configured=='auto' and not available else 'cuda'
        models=inventory(roots,self.cache,portable_root=self.root)
        from .writer_vision import plan as vision_plan
        for model in models:
            known=vision_plan(self.root,model,kind)
            if known:
                model['projector']=known['projector']
                model['vision']=bool(known['projector'])
                model['projector_offer']=known['offer']
        with self.lock:self.models=models
        return {'models':copy.deepcopy(models),'presets':PRESETS,'catalog_version':CATALOG_VERSION,
                'saved_repositories':self.saved_repositories(),'gpus':cards,
                'runtime':{kind:runtime_installed(self.root,kind) for kind in ('cpu','cuda')},
                'runtime_variants':runtime_catalog(self.root)}

    def saved_repositories(self):
        data=read_json(self.root/'data/private/writer-repositories.json',{})
        return data.get('repositories', [])

    def save_repository(self, repo):
        plan=repository(repo)  # Validate public metadata before saving; never download weights.
        with self.lock:
            repos=self.saved_repositories()
            if not any(r.casefold()==plan['repo'].casefold() for r in repos):
                repos.append(plan['repo'])
                atomic_json(self.root/'data/private/writer-repositories.json',{'repositories':repos})
        return {'repositories':repos, 'repo':plan['repo']}

    def remove_repository(self, repo):
        with self.lock:
            repos=[r for r in self.saved_repositories() if r != repo]
            atomic_json(self.root/'data/private/writer-repositories.json',{'repositories':repos})
        return {'repositories':repos}

    def model(self, id):
        with self.lock:found=next((m for m in self.models if m['id']==id),None)
        if found and found.get('projector_offer'):
            download=self.downloads.status()
            if download.get('status')=='completed' and download.get('vision_model_id')==id:
                self.scan()
                with self.lock:found=next((m for m in self.models if m['id']==id),None)
        stat=Path(found['path']).stat() if found and Path(found['path']).is_file() else None
        if found is None or stat is None or found.get('mtime_ns') != stat.st_mtime_ns or found['bytes'] != stat.st_size:
            self.scan()
            with self.lock:found=next((m for m in self.models if m['id']==id),None)
        if found is None or not Path(found['path']).is_file():raise StudioError('Выбранная модель больше не доступна. Обновите список.',409)
        return copy.deepcopy(found)

    def update(self,**kwargs):
        with self.lock:self.state.update(kwargs)

    def status(self):
        with self.lock:
            if self.process and self.process.poll() is not None:
                self.process=None;self.signature=None
                if self.state['status'] not in ('error','offline'):
                    self.state.update(status='error',message='Движок завершился. Подробности в runtime/logs/local-writer.log',busy=False)
            result=copy.deepcopy(self.state)
            result['automatic_paused_by_agent']=self.automatic_paused_by_agent
            result['pending_selection']=read_json(self.pending_path, None)
            if self.progress is not None:result['progress']=self.progress.snapshot()
            return result

    @contextmanager
    def track(self, job_id):
        previous=getattr(self.progress_context,'job_id',None)
        self.progress_context.job_id=job_id
        try:yield
        finally:self.progress_context.job_id=previous

    def command(self, settings, model, vision=False):
        from .gpu_telemetry import snapshot
        cards=snapshot()['gpus'];selected=settings['builtin_devices']
        if selected=='auto':
            usable=[g for g in cards if g.get('uuid') and (g.get('memory_total_mb') or 0)-(g.get('memory_used_mb') or 0)>2048]
            selected=[max(usable,key=lambda g:(g.get('memory_total_mb') or 0)-(g.get('memory_used_mb') or 0))['uuid']] if usable else 'cpu'
        chosen=[]
        if selected!='cpu':
            chosen=[next((g for g in cards if g.get('uuid')==id),None) for id in selected]
            if any(g is None for g in chosen):raise StudioError('Выбранная видеокарта недоступна. Выберите другую.')
        kind='cuda' if chosen else 'cpu'
        variant=settings.get('builtin_runtime','standard')
        if variant == 'auto':variant='standard'  # Direct command inspection; ensure() resolves auto first.
        kv_cache=settings.get('builtin_kv_cache','q8_0')
        binary=runtime_directory(self.root,kind,variant)/'llama-server.exe'
        if not runtime_installed(self.root,kind,variant):raise WriterStartError('Установите выбранный движок сценариста: '+variant_info(variant)['label']+'.',409)
        if vision and not model['projector']:raise StudioError('Эта модель без vision-энкодера. Выберите модель с картинками или скачайте её энкодер.')
        context = (model.get('context_max') or 0) if settings.get('builtin_context_auto', False) else settings['builtin_context']
        if context>model.get('context_max',0)>0:raise StudioError('Контекст больше максимума этой модели.')
        with socket.socket() as s:
            s.bind(('127.0.0.1',0));port=s.getsockname()[1]
        args=[str(binary),'--model',model['path'],'--alias','studio-writer','--host','127.0.0.1','--port',str(port),
              '--ctx-size',str(context),'--parallel','1','--jinja','--no-webui',
              '--batch-size','512','--ubatch-size','128','--flash-attn','on' if kv_cache in ('q4_0','q8_0') else 'auto',
              '--cache-type-k',kv_cache,'--cache-type-v',kv_cache,
              '--gpu-layers','auto' if chosen else '0','--split-mode','layer' if len(chosen)>1 else 'none']
        env=os.environ.copy()
        # Only our child's environment is changed. No existing CUDA process is touched.
        for key in tuple(env):
            if key.startswith(('LLAMA_', 'GGML_')):env.pop(key)
        env['CUDA_DEVICE_ORDER']='PCI_BUS_ID'
        env['CUDA_VISIBLE_DEVICES']=','.join(g['uuid'] for g in chosen) if chosen else ''
        if chosen:
            # CUDA_VISIBLE_DEVICES orders the selected cards as CUDA0..N;
            # pass an explicit device list too so llama.cpp cannot fall back
            # to physical GPU 0 after a driver/runtime change.
            args+=['--device',','.join(f'CUDA{i}' for i in range(len(chosen))),'--main-gpu','0']
        if len(chosen)>1:
            args+=['--tensor-split',','.join(str(max(512,(g.get('memory_total_mb') or 0)-(g.get('memory_used_mb') or 0)-1024)) for g in chosen)]
        if vision:args+=['--mmproj',model['projector'],'--mmproj-device','CUDA0' if chosen else 'none','--video-fps','2',
                         '--video-timestamp-interval','1000','--video-ffmpeg-dir',str(self.root/'runtime/bin')]
        if model['mtp']:
            args+=['--spec-type','draft-mtp','--spec-draft-n-max','2','--spec-draft-device','CUDA0' if chosen else 'none',
                   '--cache-type-k-draft',kv_cache,'--cache-type-v-draft',kv_cache]
        return args,env,port,chosen

    def actual_devices(self, pid):
        """Return the GPUs the llama-server PID is actually using, or None if unknown."""
        executable = shutil.which('nvidia-smi') or r'C:\Windows\System32\nvidia-smi.exe'
        try:
            result = subprocess.run(
                [executable, '--query-compute-apps=pid,used_memory,gpu_uuid', '--format=csv,noheader,nounits'],
                capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=10,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except (OSError, subprocess.SubprocessError, AssertionError):
            return None
        if result.returncode:
            return None
        rows = []
        for line in result.stdout.splitlines():
            parts = [part.strip() for part in line.split(',')]
            if len(parts) < 3 or not parts[0].isdigit() or int(parts[0]) != int(pid):
                continue
            rows.append({'uuid': parts[2], 'used_mb': parts[1]})
        return rows

    def stop_process(self, reason=''):
        with self.lock:
            process=self.process
            if process and process.poll() is None:
                process.kill()
                try:process.wait(timeout=10)
                except subprocess.TimeoutExpired:raise StudioError('Не удалось завершить собственный сценарист.',500)
            self.process=None;self.signature=None;self.base_url=None;self.api_key=None
            self.state.update(status='offline',message='Модель выгружена',busy=False,pid=None,mtp=False,base_url=None,model_id=None,name=None,gpus=[],actual_gpus=[],requested_gpus=[],device_verified=None,auto_selected=False,vision=False,video=False,runtime_variant=None,runtime_release=None,runtime_label=None,runtime_fallback_reason=None,kv_cache=None,context=None,last_stop_reason=reason or None)
        (self.root/'runtime/local-writer-process.json').unlink(missing_ok=True)

    def ensure(self,settings,model,vision,cancelled=None):
        from .director_context import current, writer_authorized
        if getattr(self, 'external_only', False) and not (current.get() or writer_authorized.get()):
            raise StudioError('В агентском режиме встроенные LLM не запускаются. Готовый текст передаёт внешний агент.',409,code='external_author_required')
        if settings.get('builtin_runtime', 'auto') != 'auto':
            self.update(runtime_fallback_reason=None)
            return self._ensure_profile(settings, model, vision, cancelled)
        # Resolve an automatic GPU exactly once: both engines receive the same device.
        from .gpu_telemetry import snapshot
        cards=snapshot().get('gpus', [])
        selected=settings['builtin_devices']
        if selected == 'auto':
            usable=[g for g in cards if g.get('uuid') and (g.get('memory_total_mb') or 0)-(g.get('memory_used_mb') or 0)>2048]
            selected=[max(usable,key=lambda g:(g.get('memory_total_mb') or 0)-(g.get('memory_used_mb') or 0))['uuid']] if usable else 'cpu'
        if selected != 'cpu' and any(not any(g.get('uuid') == item for g in cards) for item in selected):
            raise StudioError('Выбранная видеокарта недоступна. Выберите другую.')
        if vision and not model['projector']:
            raise StudioError('Эта модель без vision-энкодера. Выберите модель с картинками или скачайте её энкодер.')
        if not settings.get('builtin_context_auto',False) and settings['builtin_context']>model.get('context_max',0)>0:
            raise StudioError('Контекст больше максимума этой модели.')
        signature=('auto',model['id'],model.get('mtime_ns'),json.dumps(selected),settings['builtin_context'],settings.get('builtin_context_auto',False),vision,model['mtp'],settings.get('builtin_kv_cache','q8_0'),settings.get('_context_ceiling'))
        if self.process and self.process.poll() is None and self.signature == signature and self.state.get('status') == 'ready' and not self.context_reprobe:
            return
        from .gguf_catalog import prism_tensor_types
        formats = prism_tensor_types(model['path'])
        # The Windows CUDA 12 package uses the bundled CUDA 12 writer.
        # Do not start a CUDA 13 process just to observe it fail.
        compatible = ((self.root/'MiniMaxRuntime/studio-cu128-base.json').is_file() or
                      str(settings.get('python_path','')).replace(chr(92),'/').startswith('runtime/compat/cu128-'))
        variants=('prism',) if formats.intersection({142,143}) else (
            ('standard',) if selected == 'cpu' or compatible else ('cuda_mtp','standard'))
        failures=[]
        for variant in variants:
            if self.closed.is_set() or (cancelled and cancelled()):raise StudioError('Задание отменено.',409)
            trial={**settings,'builtin_devices':selected,'builtin_runtime':variant}
            try:
                self._ensure_profile(trial,model,vision,cancelled)
                self.signature=signature
                self.update(runtime_fallback_reason=failures[0] if failures else None,auto_selected=settings['builtin_devices']=='auto')
                return
            except (WriterStartError, ContextMemoryError, OSError, subprocess.SubprocessError) as exc:
                if self.closed.is_set() or (cancelled and cancelled()):raise StudioError('Задание отменено.',409) from exc
                failures.append(str(exc))
                if variant != variants[-1]:
                    self.update(status='loading',message='CUDA MTP не запустился: '+str(exc)+' Переходим на официальный llama.cpp.',runtime_fallback_reason=str(exc))
        raise WriterStartError('Не удалось запустить сценариста: ' + ' → '.join(failures),409)

    def _ensure_profile(self,settings,model,vision,cancelled=None):
        from .director_context import current, writer_authorized
        if getattr(self, 'external_only', False) and not (current.get() or writer_authorized.get()):
            raise StudioError('В агентском режиме встроенные LLM не запускаются. Готовый текст передаёт внешний агент.',
                              409, code='external_author_required')
        auto = settings.get('builtin_context_auto', False)
        signature = (model['id'], model.get('mtime_ns'), json.dumps(settings['builtin_devices']),
                     settings['builtin_context'], auto, vision, model['mtp'],
                     settings.get('builtin_runtime','standard'), settings.get('builtin_kv_cache','q8_0'), settings.get('_context_ceiling'))
        if self.process and self.process.poll() is None and self.signature == signature and self.state.get('status') == 'ready' and not self.context_reprobe:
            return
        if not auto:
            self.context_reprobe = False
            self.update(context_fallback_reason=None, context_attempt=settings['builtin_context'])
            self._ensure_once(settings, model, vision, cancelled)
            self.signature = signature
            return
        # Fix the actual auto-selected device for all attempts and cache identity.
        _, _, _, cards = self.command(settings, model, vision)
        trial_settings = dict(settings)
        if settings['builtin_devices'] == 'auto':
            trial_settings['builtin_devices'] = [c['uuid'] for c in cards] if cards else 'cpu'
        profile = (model['id'], model.get('mtime_ns'), model.get('context_max'),
                   trial_settings['builtin_devices'], vision, model['mtp'],
                   settings.get('builtin_runtime','standard'), settings.get('builtin_kv_cache','q8_0'))
        key = hashlib.sha256(json.dumps(profile, sort_keys=True).encode()).hexdigest()
        cache_path = self.root/'data/private/writer-context-cache.json'
        cache = read_json(cache_path, {})
        if not isinstance(cache, dict): cache = {}
        cached = None if self.context_reprobe else cache.get(key)
        self.context_reprobe = False
        model_max = model.get('context_max')
        if type(model_max) is not int or model_max <= 0: model_max = None
        maximum = model_max
        ceiling = settings.get('_context_ceiling')
        if type(ceiling) is int and ceiling > 0:
            maximum = min(maximum, ceiling) if maximum else ceiling
            if type(cached) is int and cached > maximum: cached = None
        self.update(context_mode='auto',context_model_max=model_max,context_requested=settings['builtin_context'],context_fallback_reason=(f'Недостаточно памяти при полном запросе; повторяем с окном до {ceiling}.' if ceiling else None))
        def attempt(size):
            self.update(context_attempt=size, message=f'Подбор контекста: {size or "максимум модели"}')
            try:
                self._ensure_once({**trial_settings,'builtin_context':size,'builtin_context_auto':False}, model, vision, cancelled, probe=True)
            except ContextMemoryError:
                self.update(context_fallback_reason=f'Недостаточно памяти при контексте {size or "максимум модели"}; подбирается меньшее окно.')
                raise
            return self.state['context']
        actual, selected = _search_context(attempt, maximum, cached)
        cache[key] = selected or actual
        atomic_json(cache_path, cache)
        self.signature = signature
        if model_max and actual < model_max and not self.state.get('context_fallback_reason'):
            self.update(context_fallback_reason='Используется ранее подтверждённое рабочее окно; при необходимости повторите подбор после освобождения памяти.')
        self.update(context_mode='auto',context_model_max=model_max,context_requested=settings['builtin_context'],
                    context_attempt=selected,auto_selected=settings['builtin_devices']=='auto')

    def _ensure_once(self,settings,model,vision,cancelled=None,probe=False):
        variant=settings.get('builtin_runtime','standard')
        if variant == 'auto':variant='standard'
        signature=(model['id'],model.get('mtime_ns'),json.dumps(settings['builtin_devices']),settings['builtin_context'],vision,model['mtp'],variant,settings.get('builtin_kv_cache','q8_0'))
        if self.process and self.process.poll() is None and self.signature==signature and self.state['status']=='ready':
            self.update(status='ready',message='Готова',busy=False,last_stop_reason=None)
            return
        with self.lock:
            self.stop_process('Перезапуск сценариста для выбранной модели или карты')
            self.update(status='loading',busy=True,model_id=model['id'],name=model['name'])
        if self.closed.is_set() or (cancelled and cancelled()):raise StudioError('Задание отменено.',409)
        args,env,port,cards=self.command(settings,model,vision)
        self.update(runtime_variant=variant,runtime_release=variant_info(variant)['release'],runtime_label=variant_info(variant)['label'],
                    kv_cache=settings.get('builtin_kv_cache','q8_0'),context=None,
                    context_mode='auto' if probe else 'manual',context_requested=settings['builtin_context'],
                    context_model_max=model.get('context_max') or None,
                    requested_gpus=[g['name'] for g in cards],auto_selected=settings['builtin_devices']=='auto',
                    actual_gpus=[],device_verified=None)
        binary=Path(args[0])
        # Fail visibly if the pinned engine is too old for native MTP.
        help_result=subprocess.run([str(binary),'--help'],cwd=binary.parent,env=env,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=20,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if help_result.returncode or (model['mtp'] and 'draft-mtp' not in help_result.stdout):
            raise WriterStartError('Движок не подтвердил поддержку MTP. Обновите встроенный движок.')
        if settings.get('builtin_kv_cache','q8_0') == 'q4_0' and 'q4_0' not in help_result.stdout.lower():
            raise WriterStartError('Выбранный движок не подтвердил поддержку KV-кеша Q4_0. Обновите движок или выберите Q8_0.', 409)
        if self.closed.is_set() or (cancelled and cancelled()):raise StudioError('Задание отменено.',409)
        api_key=secrets.token_urlsafe(32)
        env['LLAMA_API_KEY']=api_key
        log_path=self.root/'runtime/logs/local-writer.log';log_path.parent.mkdir(parents=True,exist_ok=True)
        self.update(status='loading',message='Загружается '+model['name'],busy=True,model_id=model['id'],name=model['name'],mtp=model['mtp'],vision=vision,gpus=[g['name'] for g in cards])
        log_offset=log_path.stat().st_size if log_path.exists() else 0
        with self.lock:
            if self.closed.is_set() or (cancelled and cancelled()):raise StudioError('Задание отменено.',409)
            with log_path.open('ab') as log:
                process=subprocess.Popen(args,cwd=binary.parent,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            self.process=process;self.signature=signature;self.base_url=f'http://127.0.0.1:{port}/v1';self.api_key=api_key;self.state['pid']=process.pid
        atomic_json(self.root/'runtime/local-writer-process.json',{'pid':process.pid,'binary':str(binary),'port':port,'model':model['id'],'devices':[g['uuid'] for g in cards],'args':args,'release':variant_info(variant)['release'],'variant':variant})
        from .llm import request_json
        deadline=time.monotonic()+300
        try:
            while time.monotonic()<deadline:
                if self.closed.is_set() or (cancelled and cancelled()):raise StudioError('Задание отменено.',409)
                if process.poll() is not None:
                    with log_path.open('rb') as log:
                        log.seek(log_offset); details=log.read().decode('utf-8',errors='replace')
                    if _out_of_memory(details): raise ContextMemoryError('Недостаточно памяти для выбранного контекста.',409)
                    if settings.get('builtin_kv_cache','q8_0') == 'q4_0' and _q4_incompatible(details):
                        raise WriterStartError('Модель или устройство не поддерживает выбранный KV-кеш Q4_0 с Flash Attention. Выберите Q8_0 или F16. Подробности в runtime/logs/local-writer.log', 409)
                    raise WriterStartError(_start_error(details))
                got_props = False
                try:
                    props=request_json(f'http://127.0.0.1:{port}/props',headers={'Authorization':'Bearer '+api_key},timeout=1)
                    got_props = True
                    if props.get('modalities',{}).get('vision') is not True and vision:
                        raise WriterStartError('Движок не подтвердил работу vision-энкодера.')
                    context = _actual_context(props)
                    if context is None:
                        raise StudioError('Движок не сообщил фактический контекст в /props.', 502)
                    self.update(context=context)
                    if probe:
                        try:
                            result=request_json(self.base_url+'/chat/completions',{'model':'studio-writer','messages':[{'role':'user','content':'Reply OK.'}],'max_tokens':1,'temperature':0},headers={'Authorization':'Bearer '+api_key},timeout=120)
                            if not isinstance(result,dict) or not result.get('choices'):
                                raise StudioError('Движок не вернул ответ проверочного запроса.',502)
                        except Exception as exc:
                            with log_path.open('rb') as log:
                                log.seek(log_offset); details=log.read().decode('utf-8',errors='replace')
                            if _out_of_memory(str(exc)+' '+details): raise ContextMemoryError('Недостаточно памяти при проверке контекста.',409) from exc
                            raise
                    actual = None
                    if cards:
                        for _ in range(20):
                            actual = self.actual_devices(process.pid)
                            if actual: break
                            if process.poll() is not None: break
                            time.sleep(.25)
                        if actual:
                            allowed = {g['uuid'] for g in cards}
                            seen = {row['uuid'] for row in actual}
                            if seen - allowed:
                                names = ', '.join(row['uuid'] for row in actual)
                                self.stop_process('Сценарист загрузился не на выбранной видеокарте')
                                raise StudioError('Сценарист загрузился на ' + names + ', а выбрана ' + ', '.join(g['name'] for g in cards) + '. Загрузка остановлена; выберите карту заново.')
                            actual_names = []
                            for row in actual:
                                card = next((g for g in cards if g['uuid'] == row['uuid']), None)
                                actual_names.append(card['name'] if card else row['uuid'])
                            self.update(actual_gpus=actual_names, device_verified=True)
                        else:
                            self.update(actual_gpus=[], device_verified=False)
                    else:
                        self.update(actual_gpus=[], device_verified=True)
                    self.update(status='ready',message='Готова',busy=False,base_url=self.base_url,last_stop_reason=None,last_context=context,video=props.get('modalities',{}).get('video') is True)
                    self.last_used=time.monotonic()
                    return
                except StudioError as exc:
                    if got_props or isinstance(exc, ContextMemoryError) or self.process is None:raise
                time.sleep(.2)
            raise WriterStartError('Не дождались загрузки модели за 300 секунд.')
        except Exception:
            self.stop_process('Ошибка загрузки сценариста');raise

    def ensure_video(self,settings,cancelled=None):
        self.requests.submit(copy_context().run, self.ensure,settings,self.model(settings['builtin_model']),True,cancelled).result()
        if not self.state.get('video'):
            raise StudioError('Выбранный движок не поддерживает нативный просмотр видео.',409)

    def generate(self,system,user,images=None,cancelled=None,videos=None):
        from .llm import current_writer_settings
        settings=current_writer_settings(self.settings)
        job_id=getattr(self.progress_context,'job_id',None)
        return self.requests.submit(copy_context().run,self._generate,settings,system,user,images,cancelled,videos,job_id).result()

    def _generate(self,settings,system,user,images,cancelled,videos,job_id):
        model=None;failure=None;delegated=False
        from .writer_progress import WriterProgress
        with self.lock:self.progress=WriterProgress(job_id)
        try:
            if self.closed.is_set() or (cancelled and cancelled()):raise StudioError('Задание отменено.',409)
            model=self.model(settings['builtin_model'])
            with self.lock:self.progress.mtp=model.get('mtp',False)
            vision=bool(images or videos) or bool(self.process and self.state.get('model_id')==model['id'] and self.state.get('vision'))
            self.ensure(settings,model,vision,cancelled)
            if self.closed.is_set() or (cancelled and cancelled()):raise StudioError('Задание отменено.',409)
            from .writer_images import api_content
            from .llm import request_json, LOCAL_WRITER_TIMEOUT
            thinking=settings['builtin_reasoning'] and model['reasoning'] and not settings.get('_length_no_thinking')
            from .writer_reasoning import effort, chat_options, builtin_budget
            level=effort(settings, builtin=True) if thinking else 'none'
            from .writer_schema import response_format, native_system, serialize_native_reply
            body={'model':'studio-writer','messages':[{'role':'system','content':native_system(system,user)},
                  {'role':'user','content':api_content(user,images,'chat',self.root) if images else user}],
                  **chat_options(level, model.get('reasoning_effort', False)),'reasoning_format':'deepseek',
                  'temperature':1.0 if thinking else .7,'top_p':.95 if thinking else .8,'top_k':20,'min_p':0,
                  'presence_penalty':0 if thinking else 1.5,
                  **builtin_budget({**settings, 'builtin_context': self.state.get('context') or settings['builtin_context']}, thinking, user),
                  'response_format':response_format(user), 'stream':True, 'stream_options':{'include_usage':True}}
            thinking_budget = body['thinking_budget_tokens']
            if self.state.get('runtime_variant') in ('prism','cuda_mtp') and not thinking:
                body.pop('thinking_budget_tokens', None)
                body.pop('reasoning_budget_message', None)
            if settings.get('_length_resample'):
                body['seed'] = secrets.randbelow(2**31)
            if videos:
                if not self.state.get('video'):
                    raise StudioError('Этот встроенный движок не подтвердил нативный просмотр видео. Автоматический фильм недоступен.',409)
                from .writer_video import content
                body['messages'][1]['content']=content(user, videos, self.root, images=images)
            self.update(busy=True,message='Пишет сценарий')
            with self.lock:self.progress.phase='processing'
            outcome={}
            base_url=self.base_url;headers={'Authorization':'Bearer '+self.api_key} if self.api_key else {}
            request_log = self.root/'runtime/logs/local-writer.log'
            request_log_offset = request_log.stat().st_size if request_log.exists() else 0
            def send():
                try:outcome['result']=request_json(base_url+'/chat/completions',body,headers,timeout=LOCAL_WRITER_TIMEOUT)
                except Exception as exc:outcome['error']=exc
            worker=threading.Thread(target=send,daemon=True);worker.start()
            deadline=time.monotonic()+LOCAL_WRITER_TIMEOUT+2
            next_sample=time.monotonic()+.5
            while worker.is_alive():
                if self.closed.is_set() or (cancelled and cancelled()):
                    self.stop_process('Задание отменено');raise StudioError('Задание отменено. Локальная модель выгружена.',409)
                if time.monotonic()>deadline:
                    self.stop_process('Таймаут ответа сценариста');raise StudioError('Сценарист не завершил ответ вовремя.',504)
                if time.monotonic()>=next_sample:
                    # Read-only sampling of our own server. A missing metric must
                    # never retry or fail the actual generation request.
                    try:
                        slots=request_json(base_url.removesuffix('/v1')+'/slots',headers=headers,timeout=.4)
                        with self.lock:self.progress.observe(slots)
                    except Exception:
                        with self.lock:self.progress.unavailable()
                    next_sample=time.monotonic()+1
                worker.join(.1)
            if 'error' in outcome:
                error = outcome['error']
                current = self.state.get('context')
                error_text = str(error)
                try:
                    with request_log.open('rb') as log:
                        log.seek(request_log_offset); error_text += ' ' + log.read().decode('utf-8',errors='replace')
                except OSError:
                    pass
                limit = min(current, settings.get('_context_ceiling') or current) if type(current) is int else 0
                if settings.get('builtin_context_auto') and _out_of_memory(error_text) and limit > 1024:
                    # No candidate was returned: retry only an explicit OOM, on
                    # the same model/GPU/MTP, with a strictly smaller context.
                    smaller = max(1024, 32768 + ((limit - 1 - 32768) // 10240) * 10240)
                    self.stop_process('Недостаточно памяти при первом запросе')
                    self.update(context_fallback_reason=f'Недостаточно памяти при запросе с окном {current}; пробуем {smaller}.')
                    delegated=True
                    return self._generate({**settings, '_context_ceiling':smaller}, system, user, images, cancelled, videos, job_id)
                raise error
            result=outcome['result'];choices=result.get('choices',[])
            from .llm import writer_usage
            writer_usage(result.get('usage'))
            reason = choices[0].get('finish_reason') if choices else None
            self.update(last_reply={'reasoning_used':bool(choices and choices[0].get('message',{}).get('reasoning_content')),
                                   'usage':result.get('usage',{}), 'finish_reason':reason,
                                   'thinking_budget_tokens':thinking_budget, 'max_tokens':body['max_tokens']})
            if reason != 'stop':
                with self.lock:self.progress.finish(result, error=True)
                if reason in ('length', 'studio_cycle'):
                    usage = result.get('usage') or {}
                    from .writer_reasoning import length_recovery
                    from .llm import writer_attempt_diagnostic
                    message = choices[0].get('message', {}) if choices else {}
                    attempts = settings.get('_length_attempt', 0)
                    diagnostic, recovery = length_recovery(message, usage,
                        self.state.get('context') or settings['builtin_context'], body['max_tokens'], thinking, attempts,
                        cycle=reason == 'studio_cycle')
                    diagnostic['recovery'] = ('disable_thinking' if recovery and recovery.get('disable_thinking') else
                                              'resample' if recovery else 'none')
                    writer_attempt_diagnostic(diagnostic, message.get('content') if isinstance(message, dict) else None)
                    if self.closed.is_set() or (cancelled and cancelled()):
                        raise StudioError('Задание отменено.', 409)
                    if recovery and not self.closed.is_set() and not (cancelled and cancelled()):
                        retry = {**settings, '_length_attempt': attempts + 1}
                        if recovery.get('disable_thinking'):
                            retry['_length_no_thinking'] = True
                        if recovery.get('resample'):
                            retry['_length_resample'] = True
                        self.update(message='Ответ не завершён: повторяем тот же запрос с восстановлением формата.')
                        delegated=True
                        return self._generate(retry, system, user, images, cancelled, videos, job_id)
                    prompt_tokens = usage.get('prompt_tokens')
                    prompt_info = f"Вход: {prompt_tokens} токенов; " if prompt_tokens is not None else "Число входных токенов сервер не сообщил; "
                    reason_text = 'Обнаружен длинный точный цикл в ответе.' if reason == 'studio_cycle' else 'Движок достиг предела ответа или контекста.'
                    raise StudioError(f"{reason_text} {prompt_info}контекст модели: {self.state.get('context') or settings['builtin_context']} токенов на вход и ответ вместе. Для одного запроса: получено {usage.get('completion_tokens','неизвестно')} токенов ответа, бюджет размышлений {thinking_budget}, общий предел ответа — доступное окно. Каждый вызов получает свой бюджет; дубли его не делят. Незавершённый сценарий не применён.",502)
                raise StudioError('Ответ модели не завершён (причина: '+str(reason or 'нет результата')+'). Сценарий не применён.',502)
            with self.lock:self.progress.finish(result)
            self.update(status='ready',busy=False,message='Готова');self.last_used=time.monotonic()
            return serialize_native_reply(user,choices[0]['message'].get('content',''))
        except Exception as exc:
            if delegated:
                raise
            failure=exc
            with self.lock:
                if self.progress is not None:self.progress.finish(error=True)
            if (settings['builtin_keep_loaded'] and not self.single_gpu_writer(settings)
                    and (not self.process or self.process.poll() is not None)):
                self.stop_process('Ошибка ответа сценариста')
            raise
        finally:
            if not delegated and (not settings['builtin_keep_loaded'] or self.single_gpu_writer(settings)):
                self.stop_process('Модель выгружена после работы для освобождения видеокарты' if self.single_gpu_writer(settings) else 'Модель не сохранена в памяти')
            if failure and not delegated:
                alive=settings['builtin_keep_loaded'] and self.process and self.process.poll() is None
                self.update(status='ready' if alive else 'error',message='Ошибка ответа: '+str(failure) if alive else str(failure),busy=False)

    def unload(self):
        self.automatic_paused_by_agent=True
        self.loading_cancel.set()
        self.pending_path.unlink(missing_ok=True)
        self.stop_process('Выгружено пользователем')
        return self.status()

    def single_gpu_writer(self, settings):
        from .gpu_telemetry import snapshot
        cards = snapshot().get('gpus', [])
        return len(cards) == 1 and settings.get('builtin_devices') != 'cpu'

    def unload_unless_kept(self):
        if not self.settings.get()['builtin_keep_loaded'] or self.single_gpu_writer(self.settings.get()):
            return self.unload()
        return self.status()

    def select(self,payload,service):
        # The same lock protects enqueueing jobs and changing writer providers.
        with service.store.lock:
            return self._select_locked(payload,service)

    def _select_locked(self,payload,service):
        model=self.model(payload.get('model',''))
        patch={'provider':'builtin','builtin_model':model['id']}
        for key in ('builtin_runtime','builtin_kv_cache','builtin_reasoning','builtin_reasoning_effort','builtin_reasoning_budget','builtin_prompt_reasoning_budget','builtin_keep_loaded','builtin_context','builtin_context_auto','builtin_devices'):
            if key in payload:patch[key]=payload[key]
        from .gguf_catalog import validate_settings
        from .settings import writer_context_patch
        patch = writer_context_patch(patch)
        validate_settings(self.settings.get() | patch)
        self.automatic_paused_by_agent=False  # New explicit UI selection.
        self.settings.update(patch)
        self.pending_path.unlink(missing_ok=True)
        self.requests.submit(self.stop_process,'Выбрана другая модель')
        return self.status()

    def pending_can_start(self, service, settings):
        return not (getattr(service,'agent_mode',False) or self.automatic_paused_by_agent)

    def resume_pending(self, service):
        if getattr(service, 'agent_mode', False):
            return
        with self.lock:
            if not self.pending_path.exists():return
            self.pending_thread=self.requests.submit(self._pending_worker,service)

    def _pending_worker(self,service):
        pending=read_json(self.pending_path,None)
        if not pending or self.closed.is_set() or not self.pending_can_start(service,self.settings.get()):return
        settings=self.settings.get() | pending['patch']
        model=self.model(pending['model'])
        self.pending_path.unlink(missing_ok=True)
        self._load(settings,model)

    def _load(self,settings,model):
        self.loading_cancel=threading.Event()
        if self.closed.is_set() or self.automatic_paused_by_agent:return
        self.update(status='loading',message='Загружается '+model['name'],busy=True,model_id=model['id'],name=model['name'])
        try:self.ensure(settings,model,model['vision'],self.loading_cancel.is_set)
        except Exception as exc:
            self.update(status='error',message=str(exc),busy=False)
            raise

    def load(self, service):
        if getattr(service, 'agent_mode', False):
            raise StudioError('Внешний агент сам пишет сценарий и промпты; встроенная LLM отключена.', 409, code='external_author_required')
        with service.store.lock:
            settings=self.settings.get()
            if settings['provider']!='builtin':self.settings.update({'provider':'builtin'})
            self.automatic_paused_by_agent=False  # Explicit load, not a queue side effect.
            self.context_reprobe = True
            model=self.model(settings['builtin_model'])
            self.pending_thread=self.requests.submit(self._load,settings,model)
            return self.status()

    def apply_options(self,payload,service):
        with service.store.lock:
            return self.settings.update(payload)

    def close(self):
        self.closed.set();self.loading_cancel.set();self.downloads.stop();self.stop_process('Studio закрывается')
        self.requests.shutdown(wait=False,cancel_futures=True)


def route(handler,path,method):
    if not path.startswith('/api/local-writer/'):
        return False
    service=handler.service;writer=service.settings.local_writer
    action=path.removeprefix('/api/local-writer/')
    if action.startswith('setup-'):
        from .writer_setup import WriterSetup
        with writer.setup_lock:
            if writer.setup is None: writer.setup=WriterSetup(writer,service)
            setup=writer.setup
        if method=='GET' and action=='setup-status': result=setup.status()
        elif method=='POST':
            payload=handler.json_body()
            if action=='setup-plan': result=setup.plan(payload.get('choice'))
            elif action=='setup-start': result=setup.start(payload.get('choice'))
            elif action=='setup-cancel': result=setup.stop()
            else: raise StudioError('Не найдено.',404)
        else: raise StudioError('Не найдено.',404)
        handler.send_json(result);return True
    if method=='GET':
        result={'status':writer.status(),'downloads':writer.downloads.status(),'settings':{k:v for k,v in service.settings.get().items() if k.startswith('builtin_') or k in ('provider','base_url','model','codex_model','local_reasoning_effort')}} if action=='status' else writer.scan() if action=='models' else None
    else:
        payload=handler.json_body()
        if action=='scan':result=writer.scan(payload.get('path'))
        elif action=='browse':
            from .native_picker import choose_model
            result={'path':choose_model()}
        elif action=='select':result=writer.select(payload,service)
        elif action=='load':result=writer.load(service)
        elif action=='options':
            allowed={'builtin_runtime','builtin_kv_cache','builtin_reasoning','builtin_reasoning_effort','builtin_reasoning_budget','builtin_prompt_reasoning_budget','builtin_keep_loaded','builtin_devices','builtin_context','builtin_context_auto'}
            if set(payload)-allowed:raise StudioError('Неизвестная настройка сценариста.')
            result=writer.apply_options(payload,service)
        elif action=='unload':result=writer.unload()
        elif action=='download-cancel':result=writer.downloads.stop()
        elif action=='vision-download':
            model=writer.model(payload.get('model',''))
            from .writer_vision import plan as vision_plan
            from .gpu_telemetry import snapshot
            configured=service.settings.get().get('builtin_devices','auto')
            available=any(g.get('uuid') and (g.get('memory_total_mb') or 0)-(g.get('memory_used_mb') or 0)>2048 for g in snapshot()['gpus'])
            kind='cpu' if configured=='cpu' or configured=='auto' and not available else 'cuda'
            checked=vision_plan(writer.root,model,kind)
            if not checked or not checked['offer']:raise StudioError('Совместимые компоненты уже подключены или не определены.')
            result=writer.downloads.start({'vision_bundle':True,'model':model,'kind':kind,'download_bytes':checked['offer']['download_bytes']})
        elif action=='repository':result=repository(payload.get('repo',''))
        elif action=='repository-save':result=writer.save_repository(payload.get('repo',''))
        elif action=='repository-remove':result=writer.remove_repository(payload.get('repo',''))
        elif action=='download':
            plan=repository(payload.get('repo',''))
            selected=payload.get('files',[])
            if not isinstance(selected,list) or not 1<=len(selected)<=2 or any(not isinstance(x,str) for x in selected) or len(set(selected))!=len(selected):raise StudioError('Выберите модель и при необходимости её vision-энкодер.')
            files=[f for f in plan['files'] if f['name'] in selected]
            if len(files)!=len(selected):raise StudioError('Выбранный файл не найден.')
            result=writer.downloads.start({**plan,'files':files})
        elif action=='runtime':
            variant=payload.get('variant',service.settings.get().get('builtin_runtime','standard'))
            if variant == 'auto':variant='standard'
            variant_info(variant)
            result=writer.downloads.start({'runtime':payload.get('kind','cpu'),'variant':variant})
        else:result=None
    if result is None:raise StudioError('Не найдено.',404)
    handler.send_json(result);return True
