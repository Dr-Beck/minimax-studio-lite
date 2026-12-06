"""Check the engine's own CUDA runtime before Comfy asks for its first device.

Never load torch in the Studio server, select a different GPU, install drivers
or initialise an allocator here. Only a failed count and the explicit computer
check need a driver query. Keep all diagnostics independent of user paths.
"""
import csv
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import warnings

BEGIN = 'STUDIO_CUDA_BEGIN='
RESULT = 'STUDIO_CUDA='


def emit(prefix, data):
    print(prefix + json.dumps(data, ensure_ascii=True), flush=True)


def hardware():
    """Ask only for public model names and driver version, never UUID or serial."""
    paths = [Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/nvidia-smi.exe',
             Path(os.environ.get('ProgramFiles', r'C:\Program Files')) / 'NVIDIA Corporation/NVSMI/nvidia-smi.exe']
    binary = next((str(p) for p in paths if p.is_file()), None) or shutil.which('nvidia-smi')
    info = dict(driver='', gpu=[])
    if not binary:
        return info
    try:
        result = subprocess.run([binary, '--query-gpu=name,driver_version', '--format=csv,noheader,nounits'],
                                capture_output=True, timeout=4, check=True,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        for row in csv.reader(result.stdout.decode('utf8', 'replace').splitlines()):
            if len(row) != 2:
                continue
            name, version = (v.strip() for v in row)
            if re.fullmatch(r'\d{2,4}(?:\.\d+){1,3}', version):
                info['driver'] = version
            if re.fullmatch(r'[\w ()+./-]{1,100}', name) and not name.startswith('GPU-'):
                info['gpu'].append(name)
    except (OSError, subprocess.SubprocessError, csv.Error):
        pass
    return info


def versions(torch):
    return dict(torch=str(getattr(torch, '__version__', '')), cuda=str(getattr(torch.version, 'cuda', None) or ''))


def _error(text, returncode):
    # Keep only recognised CUDA diagnostics. PyTorch warnings also contain
    # build paths, and a native traceback can contain private project names.
    match = re.search(r'\b(?:error|error code)\s*[:=]?\s*(\d{1,4})\b', text, re.I)
    number = int(match[1]) if match else None
    if number is None and 'cudaErrorNotSupported' in text:
        number = 801
    labels = {35:'cudaErrorInsufficientDriver', 100:'cudaErrorNoDevice', 801:'cudaErrorNotSupported',
              802:'cudaErrorSystemNotReady', 803:'cudaErrorSystemDriverMismatch', 804:'cudaErrorCompatNotSupportedOnDevice'}
    summary = [f'CUDA error {number} {labels.get(number, "")}'.strip()] if number is not None else []
    for phrase in ('cudaGetDeviceCount', 'driver on your system is too old', 'no NVIDIA driver',
                   'no CUDA-capable device', 'operation not supported', 'CUDA initialization error',
                   'CUDA unknown error', 'not compiled with CUDA', '_lazy_init',
                   'no kernel image is available', 'CUDA calculation failed'):
        if phrase.lower() in text.lower():
            summary.append(phrase)
    if 'access violation' in text.lower() or (int(returncode or 0) & 0xffffffff) == 0xc0000005:
        summary.append('Windows 0xC0000005')
    return number, ' · '.join(summary) or 'CUDA initialization'


def failure(info, text='', returncode=None):
    info = dict(info)
    if 'driver' not in info:
        info.update(hardware())
    number, error = _error(text, returncode)
    driver, cuda = info.get('driver',''), info.get('cuda','')
    # NVIDIA's CUDA 13.x minor compatibility floor is driver branch R580.
    # Do not infer an outdated driver from error 801 or an access violation.
    old = cuda.startswith('13.') and bool(re.fullmatch(r'\d+(?:\.\d+)*',driver)) and int(driver.split('.')[0]) < 580
    if old or number == 35 or 'driver on your system is too old' in text.lower():
        code = 'driver_old'
        ru = ('Установленный драйвер не поддерживает CUDA 13.' if old else
              'Установленный драйвер рассчитан на более раннюю версию CUDA.')
        en = ('The installed driver does not support CUDA 13.' if old else
              'The installed driver supports an earlier version of CUDA.')
    elif number == 803:
        code = 'driver_mismatch'
        ru, en = 'Версии компонентов драйвера NVIDIA не совпадают.', 'The NVIDIA driver components have mismatched versions.'
    elif not info.get('gpu') or number == 100:
        code = 'gpu_unavailable'
        ru, en = 'Не удалось подключить видеокарту через CUDA.', 'CUDA could not access the GPU.'
    else:
        code = 'cuda_init'
        ru, en = 'Windows видит видеокарту, но CUDA не запустилась.', 'The GPU is detected, but CUDA could not start.'
    if cuda.startswith('13.') and code in ('driver_old','cuda_init'):
        action = 'Для проверки подходит совместимый движок Studio с CUDA 12.8. Скачанные модели сохранятся.'
        action_en = 'Studio can try its compatible CUDA 12.8 engine. Your downloaded models are kept.'
    elif code=='gpu_unavailable':
        action = 'Проверьте, включена ли видеокарта NVIDIA в Windows и в режиме питания ноутбука. Повторите проверку.'
        action_en = 'Check that Windows and the laptop power mode allow the NVIDIA GPU, then check again.'
    else:
        action = 'Перезагрузите Windows и повторите проверку. Скачанные модели сохранятся.'
        action_en = 'Restart Windows and check again. Your downloaded models are kept.'
    common = ' · '.join(filter(None, [', '.join(info.get('gpu', [])), 'NVIDIA '+driver if driver else '',
                                     'PyTorch '+info['torch'] if info.get('torch') else '',
                                     'CUDA '+cuda if cuda else '', error]))
    return dict(info, code=code, title=ru, title_en=en, message=ru+' '+common, message_en=en+' '+common,
                action=action, action_en=action_en, error=error, cuda_error=number)


def failure_from_output(text, returncode=None):
    """Recover a native crash even if Python could not flush a final result."""
    if isinstance(text, bytes):
        text = text.decode('utf8', 'replace')
    info, pending = {}, False
    for line in text.splitlines():
        if not line.startswith((BEGIN, RESULT)):
            continue
        try:
            value = json.loads(line.split('=',1)[1])
        except ValueError:
            continue
        if not isinstance(value, dict):
            continue
        pending = line.startswith(BEGIN)
        if not pending and value.get('code') not in ('ok', None) and value.get('message'):
            return value
        info = {k:value[k] for k in ('torch','cuda','driver','gpu') if k in value}
    fault = re.search(r'cudaGetDeviceCount|cudaError\w+|CUDA initialization|no NVIDIA driver|'
                      r'no CUDA-capable device|driver on your system is too old|torch[\\/]cuda[\\/].*?_lazy_init', text, re.I)
    crash = (int(returncode or 0) & 0xffffffff) == 0xc0000005 or 'access violation' in text.lower()
    if pending or (fault and (not info or returncode or crash)):
        return failure(info, text, returncode)
    return None


def check(torch, *, computer=False):
    info = versions(torch)
    if computer:
        info.update(hardware())
    emit(BEGIN, info)
    if not info['cuda']:
        result = dict(info, code='torch_cpu', message='Выбранный PyTorch собран без CUDA.',
                      message_en='The selected PyTorch build has no CUDA support.',
                      action='Проверьте выбор движка и его Python с поддержкой NVIDIA.',
                      action_en='Check your engine selection and its CUDA-enabled Python.')
        result.update(title=result['message'], title_en=result['message_en'])
        emit(RESULT, result)
        return result
    error = ''
    # Same runtime check as torch.cuda.is_available(), including when an
    # inherited PYTORCH_NVML_BASED_CUDA_CHECK would only test the sensor.
    try:
        with warnings.catch_warnings(record=True) as notices:
            warnings.simplefilter('always', UserWarning)
            count = getattr(torch._C, '_cuda_getDeviceCount', torch.cuda.is_available)()
    except Exception as exc:
        count, error = 0, str(exc)
    for notice in notices:
        if 'cuda' in str(notice.message).lower():
            error += ' '+str(notice.message)
        else:
            warnings.showwarning(notice.message, notice.category, notice.filename, notice.lineno)
    if count:
        result = dict(info, code='ok', message='', message_en='', action='', action_en='', device_count=int(count))
    else:
        result = failure(info, error or 'cudaGetDeviceCount')
    emit(RESULT, result)
    return result


def _before_devices(torch):
    if not getattr(getattr(torch, 'version', None), 'cuda', None):
        return
    if check(torch)['code'] != 'ok':
        # Comfy would next call current_device() and may crash inside _lazy_init.
        raise SystemExit(1)


def watch_torch(args):
    """Run once at Comfy's first ordinary torch import, after cuda_malloc.

    Leave custom importers in charge. Remove the observer before executing
    torch, restore its real loader, and leave all subsequent imports alone.
    """
    if sys.platform != 'win32' or any(a.split('=')[0] in ('--cpu','--directml') for a in args):
        return
    _on_import('torch', _before_devices)
    mode = os.environ.get('STUDIO_ATTENTION')
    if mode == 'fp16':
        _on_import('sageattention', _use_fp16)
    elif mode == 'sdpa':
        # A broken binary can crash even during an optional Sage import. Make
        # it unavailable in this engine process so Comfy uses its SDPA path.
        sys.modules.setdefault('sageattention', None)
    if mode:
        print('STUDIO_ATTENTION='+mode, flush=True)


def _use_fp16(sage):
    sage.sageattn = partial(sage.sageattn_qk_int8_pv_fp16_cuda, pv_accum_dtype='fp32')


def _on_import(name, callback):
    if name in sys.modules:
        callback(sys.modules[name])
        return
    from importlib.machinery import PathFinder, SourceFileLoader

    class Watch:
        def find_spec(self, fullname, path=None, target=None):
            if fullname != name:
                return None
            spec = PathFinder.find_spec(fullname, path, target)
            if spec and isinstance(spec.loader, SourceFileLoader):
                self.original = spec.loader
                spec.loader = self
            return spec

        def create_module(self, spec):
            return self.original.create_module(spec)

        def exec_module(self, module):
            # Comfy's cuda_malloc probes find_spec("torch") to choose the
            # allocator. Only the subsequent real import consumes this hook.
            sys.meta_path.remove(self)
            module.__loader__ = module.__spec__.loader = self.original
            self.original.exec_module(module)
            callback(module)

    if PathFinder in sys.meta_path:
        sys.meta_path.insert(sys.meta_path.index(PathFinder), Watch())


def attention_probe(mode):
    """Child only. A bad native attention kernel can terminate the process."""
    if os.name == 'nt':
        import ctypes
        ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002)
    if Path(sys.prefix).name.startswith('cu128-'):
        from .cuda_runtime import configure_process
        configure_process()
    import torch
    major, minor = torch.cuda.get_device_capability(0)
    if mode == 'native' and (major, minor) == (8, 9) and torch.version.cuda == '12.8':
        # This wheel lacks native sm_89 FP8 kernels. Do not launch one.
        return False
    if mode != 'sdpa':
        import sageattention as sage
        if mode == 'fp16':
            _use_fp16(sage)
    with torch.inference_mode():
        for dtype in ([torch.float16, torch.bfloat16] if major >= 8 else [torch.float16]):
            q,k,v = (torch.randn((1,4,128,128), device='cuda', dtype=dtype) for _ in range(3))
            if mode == 'sdpa':
                out = torch.nn.functional.scaled_dot_product_attention(q,k,v)
            else:
                out = sage.sageattn(q,k,v, tensor_layout='HND', is_causal=False)
            torch.cuda.synchronize()
            if out.shape != q.shape or not torch.isfinite(out).all().item():
                return False
    return True


def _attention_path(root, python, env):
    # Device selection can change within one session. Never persist GPU UUIDs.
    identity = str(Path(python).resolve()).casefold()+'|'+env.get('CUDA_VISIBLE_DEVICES','')
    key = hashlib.sha256(identity.encode()).hexdigest()[:24]
    return Path(root)/'runtime/compat'/('attention-'+key+'.json')


def _read_attention(path):
    try:
        value = json.loads(path.read_text(encoding='utf8'))
        return value if isinstance(value,dict) else {}
    except (OSError, ValueError):
        return {}


def attention_cached(root, python, environment):
    return _read_attention(_attention_path(root, python, environment)).get('mode') in ('native','fp16','sdpa')


def _try_attention(root, python, env, mode):
    script = ("import sys; sys.path.insert(0,sys.argv[1]); "
              "from studio.cuda_check import attention_probe; "
              "print('STUDIO_ATTENTION_OK' if attention_probe(sys.argv[2]) else 'unavailable')")
    try:
        result = subprocess.run([str(python),'-B','-s','-c',script,str(root),mode], cwd=root, env=env,
                                capture_output=True, timeout=90,
                                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        return result.returncode == 0 and b'STUDIO_ATTENTION_OK' in result.stdout.splitlines()
    except (OSError, subprocess.SubprocessError):
        return False


def select_attention(root, python, env, report, devices):
    from .storage import atomic_json
    path = _attention_path(root, python, env)
    signature = dict(schema=1, driver=report.get('driver',''), torch=report.get('torch',''),
                     cuda=report.get('cuda',''), gpu=[[d.get('name'),d.get('compute')] for d in devices])
    cached = _read_attention(path)
    modes = ['native','fp16','sdpa']
    if signature['cuda']=='12.8' and devices and tuple(devices[0].get('compute') or ())==(8,9):
        modes.remove('native')
    if cached.get('signature')==signature and cached.get('mode') in modes:
        return cached['mode']
    for mode in modes:
        if _try_attention(root, python, env, mode):
            atomic_json(path, dict(signature=signature, mode=mode))
            return mode
    return 'failed'


def configure_attention(root, python, arguments, environment):
    environment.pop('STUDIO_ATTENTION', None)
    if '--use-sage-attention' not in arguments:
        return
    path = _attention_path(root, python, environment)
    mode = _read_attention(path).get('mode')
    if mode not in ('native','fp16','sdpa'):
        if not Path(python).parent.name.startswith('cu128-'):
            return
        mode = 'fp16'
    environment['STUDIO_ATTENTION'] = mode
    if mode == 'sdpa':
        arguments[arguments.index('--use-sage-attention')] = '--use-pytorch-cross-attention'
