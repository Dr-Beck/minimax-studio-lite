"""Check the selected Python and GPU without loading any model weights."""
import json
from pathlib import Path
import subprocess
import threading

from .cuda_check import BEGIN, RESULT, check, emit, failure, failure_from_output, select_attention
from .storage import StudioError

# Embedded Python's ._pth ignores PYTHONPATH. Explicitly use this Studio's
# diagnostics, alongside the same Comfy directory as the engine bootstrap.
PROBE = r'''
import sys
sys.path[:0] = [sys.argv[1], sys.argv[2]]
from studio.computer_check import probe
probe(sys.argv[3]=='verify')
'''
GPU = 'Видеокарта NVIDIA и драйвер'


def gpu_check(report):
    return dict(name=GPU, ok=report['code']=='ok',
                reason=' '.join(filter(None, (report.get('message'), report.get('action')))))


def probe(verify=False):
    import importlib
    import sys
    if Path(sys.prefix).name.startswith('cu128-'):
        from .cuda_runtime import configure_process
        configure_process()
    checks, gpu, report = [], [], None
    # Sage is optional. Test it in a separate process so a failing native
    # import or kernel can fall back to PyTorch without killing this check.
    modules = ('torch','triton','numpy','transformers','yaml')
    for name in modules + (('torchvision','torchaudio') if verify else ()):
        print('STUDIO_IMPORT='+name, flush=True)
        try:
            importlib.import_module(name)
            checks.append(dict(name=name, ok=True))
        except Exception as exc:
            checks.append(dict(name=name, ok=False, reason=type(exc).__name__))
        if name == 'torch' and checks[-1]['ok']:
            torch = sys.modules['torch']
            report = check(torch, computer=True)
            if report['code'] == 'ok':
                # A driver can enumerate a card and still crash on the first
                # context. Flush the versions before that native call too.
                emit(BEGIN, report)
                try:
                    for i in range(torch.cuda.device_count()):
                        p = torch.cuda.get_device_properties(i)
                        free, total = torch.cuda.mem_get_info(i)
                        gpu.append(dict(name=p.name, total_bytes=total, free_bytes=free, compute=[p.major,p.minor]))
                    if not gpu:
                        raise RuntimeError('cudaGetDeviceCount')
                    if verify and (torch.ones(1, device='cuda')+1).item() != 2:
                        raise RuntimeError('CUDA calculation failed')
                except Exception as exc:
                    report = failure(report, str(exc))
                emit(RESULT, report)
            checks.append(gpu_check(report))
            if report['code'] != 'ok':
                # Some extensions try to initialise CUDA during import too.
                break
        elif name == 'torch':
            break
    emit('STUDIO_CHECK=', dict(checks=checks, gpu=gpu, cuda=report, ready=all(x['ok'] for x in checks)))


def _text(value):
    return value.decode('utf8', errors='replace') if isinstance(value, bytes) else value or ''


def probe_result(stdout, stderr, returncode):
    text = _text(stdout)+'\n'+_text(stderr)
    lines = text.splitlines()
    line = next((s for s in reversed(lines) if s.startswith('STUDIO_CHECK=')), None)
    if line and returncode == 0:
        data = json.loads(line.split('=',1)[1])
        data['status'] = 'ready' if data['ready'] else 'error'
        data['message'] = ('Библиотеки и видеокарта доступны. Можно запустить MiniMax.'
                           if data['ready'] else 'Проверка не пройдена. Подробности ниже.')
        return data
    report = failure_from_output(text, returncode)
    if report:
        return dict(status='error', ready=False, message=report['message'], cuda=report,
                    checks=[gpu_check(report)], gpu=[])
    module = next((s.partition('=')[2] for s in reversed(lines) if s.startswith('STUDIO_IMPORT=')), '')
    where = ' при загрузке '+module if module in ('torch','triton','sageattention','numpy','transformers','yaml','torchvision','torchaudio') else ''
    reason = 'Истекло время проверки' if returncode is None else f'Проверка прервалась (код 0x{returncode & 0xffffffff:08X})'
    return dict(status='error', ready=False, checks=[], gpu=[], message=reason+where+'. Повторите проверку.')


class ComputerCheck:
    def __init__(self, service):
        self.service = service
        self.lock = threading.Lock()
        self.state = {'status':'idle'}

    def status(self):
        with self.lock:
            return dict(self.state)

    def start(self):
        with self.lock:
            if self.state['status'] == 'checking':
                return dict(self.state)
            self.state = {'status':'checking','message':'Проверяем Python, библиотеки и доступность видеокарты. Модели не загружаются.'}
        threading.Thread(target=self._run, daemon=True, name='studio-computer-check').start()
        return self.status()

    def _run(self, python_override=None):
        root = Path(self.service.store.root)
        try:
            settings = self.service.settings.get()
            python = Path(python_override).resolve() if python_override else (root/settings['python_path']).resolve()
            comfy = (root/settings['comfy_path']).resolve()
            if not python.is_file():
                raise StudioError('Не найден Python выбранного движка. Проверьте папку MiniMax.')
            from .gpu_policy import resolve, environment
            from .engine import local_environment
            plan = resolve(settings)
            env = environment(local_environment(root), plan)
            try:
                result = subprocess.run([str(python), '-B', '-s', '-c', PROBE, str(root), str(comfy),
                                         'verify' if python_override else 'check'],
                                        cwd=root/'engine' if (root/'engine').is_dir() else root,
                                        env=env, capture_output=True, timeout=90,
                                        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                data = probe_result(result.stdout, result.stderr, result.returncode)
                if (data.get('cuda') or {}).get('code') == 'ok':
                    mode = select_attention(root, python, env, data['cuda'], data.get('gpu', []))
                    data['attention'] = mode
                    data['checks'].append(dict(name='Attention · '+mode, ok=mode!='failed',
                                               reason='Не удалось выполнить операцию на видеокарте.' if mode=='failed' else ''))
                    if mode=='failed':
                        data.update(ready=False, status='error', message='Не удалось проверить вычисления на видеокарте.')
            except subprocess.TimeoutExpired as exc:
                data = probe_result(exc.stdout, exc.stderr, None)
        except Exception as exc:
            data = dict(status='error', ready=False, message=str(exc) if isinstance(exc, StudioError)
                        else 'Проверка не завершилась. Повторите её.')
        with self.lock:
            self.state = data
        # Even after a native crash retain the diagnosis, without dumping
        # environment variables, installation paths or the device UUID.
        try:
            folder = root/'runtime/logs'
            folder.mkdir(parents=True, exist_ok=True)
            (folder/'computer-check.log').write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf8')
        except OSError:
            pass
        return data
