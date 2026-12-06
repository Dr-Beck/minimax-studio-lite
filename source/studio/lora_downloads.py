"""Public HF adapter plans pinned to a commit, SHA256 and size; no login or tokens."""
import copy
import hashlib
import json
import re
import shutil
import threading
import time
import urllib.request
from urllib.parse import urlsplit,unquote,quote,parse_qs
import uuid

from .storage import StudioError
from .user_loras import MAX_BYTES,filename_valid,foreign_model,install,user_folder
from .model_downloads import TrustedRedirect,download_parallel,STREAM_COUNTS

PUBLIC_ADAPTERS = ({'title':'Realism People · fal',
    'repo':'fal/MiniMax-H3-Realism-People-LoRA',
    'filename':'h3-realism-people-t2v-i2v-r2v.safetensors',
    'url':'https://huggingface.co/fal/MiniMax-H3-Realism-People-LoRA/resolve/main/h3-realism-people-t2v-i2v-r2v.safetensors',
    'description':'Реалистичные люди и портреты; включается только по вашему выбору.',
    'trigger_words':'r34l1sm', 'default_strength':0.6,
    'license':'minimax-h3-community-license'},)


def parse_url(url):
    if not isinstance(url,str) or len(url)>2048:raise StudioError('Укажите ссылку Hugging Face на файл .safetensors.')
    p=urlsplit(url);parts=unquote(p.path).split('/')[1:]
    if (p.scheme!='https' or p.netloc!='huggingface.co' or p.fragment
            or (p.query and parse_qs(p.query,keep_blank_values=True)!={'download':['true']})
            or len(parts)<5 or parts[2] not in ('blob','resolve')
            or any(part in ('','.','..') or '\\' in part or ':' in part or '%' in part or any(ord(c)<32 for c in part) for part in parts)
            or any(not re.fullmatch(r'[A-Za-z0-9._-]+',part) for part in parts[:2]+[parts[3]])):
        raise StudioError('Поддерживаются публичные HTTPS-ссылки huggingface.co/.../blob/ или resolve/, без авторизации и токенов.')
    filename_valid(parts[-1])
    return '/'.join(parts[:2]),parts[3],'/'.join(parts[4:])


def public_metadata(url,opener=None):
    repo,revision,file=parse_url(url)
    client=opener or urllib.request.build_opener(urllib.request.ProxyHandler({}),TrustedRedirect)
    api='https://huggingface.co/api/models/'+repo+'/revision/'+quote(revision,safe='')+'?blobs=true'
    try:
        with client.open(urllib.request.Request(api,headers={'Accept':'application/json'}),timeout=15) as response:
            raw=response.read(8*1024**2+1)
        if len(raw)>8*1024**2:raise StudioError('Список файлов Hugging Face слишком большой.')
        value=json.loads(raw)
    except (OSError,ValueError) as exc:
        raise StudioError('Не удалось получить публичные сведения Hugging Face. Приватные и gated-модели без авторизации не поддерживаются.') from exc
    if not isinstance(value,dict) or value.get('private') is not False or value.get('gated') not in (False,None):
        raise StudioError('Нужен публичный репозиторий без ограниченного доступа (gated).')
    commit=value.get('sha','')
    if not isinstance(commit,str) or not re.fullmatch(r'[a-f0-9]{40}',commit):raise StudioError('HF не сообщил точную ревизию файла.')
    siblings=value.get('siblings',[])
    sibling=next((s for s in siblings if isinstance(s,dict) and s.get('rfilename')==file),None) if isinstance(siblings,list) else None
    lfs=(sibling or {}).get('lfs') or {}
    sha=lfs.get('sha256');size=(sibling or {}).get('size',lfs.get('size'))
    if not isinstance(sha,str) or not re.fullmatch(r'[a-f0-9]{64}',sha) or type(size) is not int or not 0<size<=MAX_BYTES:
        raise StudioError('HF должен сообщить SHA-256 и размер файла не больше 4 ГиБ.')
    card=value.get('cardData') or {}
    if not isinstance(card,dict):card={}
    base=card.get('base_model','');license=card.get('license','')
    if isinstance(base,list):base=', '.join(x for x in base if isinstance(x,str))
    if not isinstance(base,str):base=''
    if not isinstance(license,str):license=''
    from .lora_library import plain
    base=plain(base[:500],500);license=plain(license[:500],500)
    if foreign_model(base):raise StudioError('В карточке HF указана другая базовая модель (Wan/SD/Flux), а не MiniMax H3.')
    source='https://huggingface.co/'+repo+'/resolve/'+commit+'/'+quote(file,safe='/')
    return {'filename':file.rsplit('/',1)[-1],'bytes':size,'sha256':sha,'source_url':source,
            'base_model':base,'license':license,'repo':repo,'revision':commit,'compatibility':'unknown'}


class LoraDownloads:
    def __init__(self,service):
        self.service=service;self.lock=threading.RLock();self.cancel=threading.Event()
        self.state={'status':'idle','message':''};self.plans={}

    def status(self):
        with self.lock:return copy.deepcopy(self.state)

    def is_set(self):
        return self.cancel.is_set() or self.service.closing.is_set()

    def plan(self,url):
        result=public_metadata(url)
        with self.lock:
            self.plans={key:value for key,value in self.plans.items() if time.monotonic()-value[0]<3600}
            if len(self.plans)>=64:raise StudioError('Слишком много планов скачивания. Дождитесь истечения старых планов.')
            result['plan_id']=uuid.uuid4().hex;self.plans[result['plan_id']]=(time.monotonic(),copy.deepcopy(result))
        return result

    def start(self,plan_id,threads=16):
        from .h3_terms import require
        require(self.service.store.root)
        if type(threads) is not int or threads not in STREAM_COUNTS:raise StudioError('Выберите 1, 4, 8 или 16 потоков.')
        if not isinstance(plan_id,str):raise StudioError('Сначала проверьте ссылку и получите план скачивания.')
        with self.lock:
            if self.state['status'] in ('downloading','verifying','cancelling'):raise StudioError('Уже скачивается LoRA. Дождитесь завершения или отмените.',409)
            saved=self.plans.get(plan_id)
            if not saved or time.monotonic()-saved[0]>3600:raise StudioError('План скачивания истёк. Проверьте ссылку заново.',409)
            plan=copy.deepcopy(saved[1]);folder=user_folder(self.service.store.root)
            if (folder/plan['filename']).exists():raise StudioError('LoRA с таким именем уже установлена; файл не будет заменён.',409)
            if self.service.closing.is_set():raise StudioError('Studio завершает работу.',409)
            self.cancel.clear()
            self.state={'status':'downloading','filename':plan['filename'],'bytes_downloaded':0,'bytes_total':plan['bytes'],
                        'progress':0,'threads':threads,'message':'Скачиваем публичную LoRA с Hugging Face.'}
            threading.Thread(target=self.worker,args=(plan,threads),name='studio-lora-download',daemon=True).start()
            return self.status()

    def stop(self):
        with self.lock:
            if self.state['status'] in ('downloading','verifying','cancelling'):
                self.cancel.set();self.state.update(status='cancelling',bytes_per_second=0,message='Останавливаем скачивание LoRA…')
            return self.status()

    def worker(self,plan,threads):
        root=self.service.store.root.resolve();stage=root/'runtime/lora-downloads'/plan['sha256']
        completed=False
        try:
            if not stage.resolve().is_relative_to(root):raise StudioError('Временная папка скачивания выходит за пределы Studio.')
            for parent in (stage,*stage.parents):
                if parent==root:break
                if parent.is_symlink() or getattr(parent,'is_junction',lambda:False)():raise StudioError('Временная папка скачивания содержит ссылку.')
            stage.mkdir(parents=True,exist_ok=True)
            from .download_files import space_needed
            needed = plan['bytes'] + space_needed(stage/plan['filename'], plan['bytes'])
            if shutil.disk_usage(stage).free<needed+64*1024**2:raise StudioError('Недостаточно места: нужен файл LoRA и временная проверенная копия.')
            target=stage/plan['filename']
            started=time.monotonic(); initial=[None]
            def progress(done,total):
                if initial[0] is None: initial[0]=done
                elapsed=time.monotonic()-started
                with self.lock:self.state.update(bytes_downloaded=done,bytes_total=total,progress=done/total if total else 0,bytes_per_second=max(0,done-initial[0])/elapsed if elapsed>.1 and done<total and not self.is_set() else 0,stage='verifying' if done==total else 'downloading')
            def report_stage(value):
                with self.lock:self.state.update(stage=value,bytes_per_second=0,message='Ждём соединения' if value=='waiting_connection' else 'Скачиваем LoRA')
            if target.exists():
                digest=hashlib.sha256()
                with target.open('rb') as prior:
                    for block in iter(lambda: prior.read(8*1024*1024), b''):
                        if self.is_set(): raise StudioError('Скачивание отменено.')
                        digest.update(block)
                if target.stat().st_size != plan['bytes'] or digest.hexdigest() != plan['sha256']:
                    target.unlink()
            if not target.exists():
                download_parallel(('loras',plan['filename'],plan['bytes'],plan['sha256']),target,self,progress,threads=threads,url=plan['source_url'],status=report_stage)
            with self.lock:
                if self.is_set():raise StudioError('Скачивание отменено.')
                self.state.update(status='verifying',message='Проверяем пары весов и сохраняем LoRA.')
            with target.open('rb') as stream:
                result=install(root,stream,plan['bytes'],plan['filename'],cancelled=self.is_set)
            from .lora_library import record_source
            message='LoRA добавлена в библиотеку. Выберите её отдельно для генерации.'
            try:record_source(self.service,result['name'],plan)
            except (OSError,StudioError,ValueError):message+=' Не удалось сохранить описание источника; сам файл установлен.'
            completed=True
            with self.lock:self.state.update(status='completed',progress=1,bytes_per_second=0,message=message,name=result['name'])
        except Exception as error:
            with self.lock:self.state.update(status='cancelled' if self.is_set() else 'error',bytes_per_second=0,message=str(error)[:800])
        finally:
            if not completed and 'target' in locals():
                target.unlink(missing_ok=True)
            retained = stage.exists() and any(stage.glob('*.studio-download.part'))
            if (completed or not retained) and stage.exists() and stage.resolve().is_relative_to(root/'runtime/lora-downloads'):
                try:shutil.rmtree(stage)
                except OSError:
                    with self.lock:
                        self.state['cleanup_warning']='Временные файлы остались в '+str(stage)
                        self.state['message']+=' Временные файлы пока не удалось убрать.'
