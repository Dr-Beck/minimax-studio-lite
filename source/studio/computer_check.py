"""Check the selected Python and GPU without loading any model weights."""
import json
from pathlib import Path
import subprocess
import threading
from .engine import local_environment
from .storage import StudioError

PROBE = r'''
import importlib, json, sys
from pathlib import Path
checks=[]
for name in ('torch','triton','sageattention','numpy','transformers','yaml'):
    try:
        mod=importlib.import_module(name)
        checks.append({'name':name,'ok':True,'path':str(getattr(mod,'__file__',''))})
    except Exception as exc:
        checks.append({'name':name,'ok':False,'reason':str(exc)[:1200]})
gpu=[]
try:
    import torch
    if not torch.cuda.is_available():
        checks.append({'name':'Видеокарта NVIDIA и драйвер','ok':False,'reason':'PyTorch не видит CUDA. Проверьте NVIDIA-драйвер.'})
    else:
        for i in range(torch.cuda.device_count()):
            p=torch.cuda.get_device_properties(i)
            free,total=torch.cuda.mem_get_info(i)
            gpu.append({'name':p.name,'total_bytes':total,'free_bytes':free,'compute':[p.major,p.minor]})
        checks.append({'name':'Видеокарта NVIDIA и драйвер','ok':True})
except Exception as exc:
    checks.append({'name':'Видеокарта NVIDIA и драйвер','ok':False,'reason':str(exc)[:1200]})
print('STUDIO_CHECK='+json.dumps({'checks':checks,'gpu':gpu,'python':sys.executable,'ready':all(x['ok'] for x in checks)},ensure_ascii=True))
'''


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

    def _run(self):
        try:
            root = self.service.store.root
            settings = self.service.settings.get()
            python = (root/settings['python_path']).resolve()
            if not python.is_file():
                raise StudioError('В комплекте не найден Python. Распакуйте полный комплект целиком или выберите установленный MiniMax.')
            from .gpu_policy import resolve, environment
            plan = resolve(settings)
            result = subprocess.run([str(python), '-B', '-s', '-c', PROBE], cwd=root,
                                    env=environment(local_environment(root), plan), capture_output=True, timeout=90,
                                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            line = next((line for line in result.stdout.decode('utf-8', errors='replace').splitlines() if line.startswith('STUDIO_CHECK=')), None)
            if not line:
                raise StudioError('Окружение не запустилось. Распакуйте полный архив заново; при ошибке DLL проверьте драйвер NVIDIA. Подробности: runtime/logs/computer-check.log.')
            data = json.loads(line.split('=',1)[1])
            data.update(status='ready' if data['ready'] else 'error',
                        message='Библиотеки и видеокарта доступны. Можно запустить MiniMax; модели проверяются при генерации.' if data['ready'] else 'Есть проблема с окружением. Ниже указано, что нужно исправить.')
            with self.lock:
                self.state = data
            folder=root/'runtime/logs';folder.mkdir(parents=True,exist_ok=True)
            (folder/'computer-check.log').write_text(result.stdout.decode('utf-8',errors='replace')+'\n'+result.stderr.decode('utf-8',errors='replace'),encoding='utf-8')
        except Exception as exc:
            with self.lock:
                self.state={'status':'error','message':str(exc) if isinstance(exc, StudioError) else 'Проверка не завершилась. Повторите её; если она снова зависнет, распакуйте полный комплект заново.'}
