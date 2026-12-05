"""Explicit verified runtime/model downloads; all writes stay inside Studio."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import threading
import time
import urllib.request
import urllib.error
from urllib.parse import urlsplit, quote
import zipfile

from .storage import StudioError, atomic_json, read_json, uid
from .writer_runtime import STANDARD_RELEASE, runtime_directory, installed, variant_info
from .writer_catalog import PRESETS

RELEASE = STANDARD_RELEASE
RUNTIME = {
    'cpu': [('llama-b12177-bin-win-cpu-x64.zip',24745639,'2d53212b57ccfc50128ec2e704c8ae44fb12df5206a731eef7be63f7669ebc74')],
    'cuda': [('llama-b12177-bin-win-cuda-12.4-x64.zip',288720825,'f1a0ea8c2dc8caa592e4f7d279eecf0d750cec187267cb60b7f2f28ec01ad194'),
             ('cudart-llama-bin-win-cuda-12.4-x64.zip',391443627,'8c79a9b226de4b3cacfd1f83d24f962d0773be79f1e7b75c6af4ded7e32ae1d6')]
}


class Trusted(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        p = urlsplit(newurl)
        hosts = ('huggingface.co','hf.co','github.com','githubusercontent.com')
        if p.scheme != 'https' or not p.hostname or not any(p.hostname==h or p.hostname.endswith('.'+h) for h in hosts):
            raise StudioError('Неизвестный адрес скачивания.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url, target, size, sha, cancel, progress):
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    def digest(p):
        h=hashlib.sha256()
        with p.open('rb') as f:
            for data in iter(lambda:f.read(8*1024**2),b''):
                if cancel.is_set():
                    raise StudioError('Скачивание остановлено. Его можно продолжить.')
                h.update(data)
        return h.hexdigest()
    if target.exists():
        if target.stat().st_size != size or digest(target) != sha:
            raise StudioError('Существующий файл отличается от источника: '+target.name)
        return
    part = Path(str(target)+'.part')
    offset = part.stat().st_size if part.exists() else 0
    if offset > size:
        part.rename(part.with_name(part.name+'.invalid-'+uid()))
        offset=0
    client=urllib.request.build_opener(urllib.request.ProxyHandler({}),Trusted)
    if offset < size:
        request=urllib.request.Request(url,headers={'Accept-Encoding':'identity',**({'Range':f'bytes={offset}-'} if offset else {})})
        with client.open(request,timeout=30) as response:
            if offset and response.status != 206:
                offset=0
            if offset and not response.headers.get('Content-Range','').startswith(f'bytes {offset}-'):
                raise StudioError('Неверная позиция продолжения скачивания.')
            with part.open('ab' if offset else 'wb') as f:
                while True:
                    if cancel.is_set():
                        raise StudioError('Скачивание остановлено. Его можно продолжить.')
                    data=response.read(4*1024**2)
                    if not data:break
                    offset+=len(data)
                    if offset>size:raise StudioError('Источник вернул неверный размер файла.')
                    f.write(data);progress(offset,size)
    if part.stat().st_size != size or digest(part)!=sha:
        part.rename(part.with_name(part.name+'.invalid-'+uid()))
        raise StudioError('SHA-256 не совпал. Файл не подключён; повторите скачивание: '+target.name)
    if cancel.is_set():raise StudioError('Скачивание остановлено.')
    if target.exists():raise StudioError('Файл появился во время скачивания; он сохранён.')
    part.rename(target)


def download_model(url, target, size, sha, cancel, progress, status=None):
    """Use parallel ranges for GGUF; retain old sequential partial downloads."""
    from .model_downloads import download_parallel, RangeUnsupported
    target = Path(target)
    if target.exists():
        return download(url, target, size, sha, cancel, progress)
    old_part = Path(str(target) + '.part')
    new_part = Path(str(target) + '.studio-download.part')
    target.parent.mkdir(parents=True, exist_ok=True)
    if old_part.exists() and not new_part.exists():
        old_part.rename(new_part)
    item = ('writer', target.name, size, sha)
    try:
        return download_parallel(item, target, cancel, progress, threads=16, url=url, status=status)
    except RangeUnsupported:
        if cancel.is_set():
            raise
        return download_parallel(item, target, cancel, progress, threads=1, url=url, status=status)


def install_runtime(root, kind, cancel, progress, variant='standard'):
    if kind not in RUNTIME:raise StudioError('Неизвестный вариант движка.')
    variant_info(variant)
    if variant == 'prism':
        from .prism_runtime import install
        return install(root, kind, cancel, progress)
    root=Path(root)
    target=runtime_directory(root,kind,variant)
    if installed(root,kind,variant):return
    if variant!='standard':
        raise StudioError('В этой копии нет сборки с патчами MTP. Установите полный комплект обновления Studio с этой сборкой или выберите официальный движок.')
    staging=root/'runtime/tmp'/('writer-runtime-'+kind)
    staging.mkdir(parents=True,exist_ok=True)
    for name,size,sha in RUNTIME[kind]:
        package=root/'runtime/writer-downloads'/name
        download(f'https://github.com/ggml-org/llama.cpp/releases/download/{RELEASE}/{name}',package,size,sha,cancel,progress)
        with zipfile.ZipFile(package) as z:
            for item in z.infolist():
                path=Path(item.filename)
                if item.is_dir():continue
                if path.is_absolute() or '..' in path.parts or item.external_attr>>16 & 0o170000 == 0o120000:
                    raise StudioError('Небезопасный путь в архиве движка.')
                if path.name=='llama-server.exe' or path.suffix.lower()=='.dll' or 'license' in path.name.lower():
                    if cancel.is_set():raise StudioError('Скачивание остановлено.')
                    with z.open(item) as source, (staging/path.name).open('wb') as dest:
                        shutil.copyfileobj(source,dest)
    if not (staging/'llama-server.exe').is_file():raise StudioError('В архиве нет llama-server.')
    atomic_json(staging/'BUILD.json',{'release':RELEASE,'kind':kind,'packages':[{'file':n,'sha256':sha} for n,_,sha in RUNTIME[kind]]})
    license_file=root/'integrations/llama.cpp/LICENSE'
    if not license_file.is_file():raise StudioError('В программе нет лицензии встроенного движка. Обновите Studio.')
    shutil.copy2(license_file,staging/'LICENSE-llama.cpp')
    if target.exists():
        raise StudioError('Неполный движок уже существует. Сохраните его отдельно перед повторной установкой.')
    target.parent.mkdir(parents=True,exist_ok=True)
    staging.rename(target)


class HuggingFaceMetadataRedirect(urllib.request.HTTPRedirectHandler):
    """Follow only public HF metadata redirects; never forward credentials."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        p = urlsplit(newurl)
        if (p.scheme != 'https' or p.netloc != 'huggingface.co'
                or not p.path.startswith('/api/models/') or p.fragment):
            raise StudioError('Источник перенаправил запрос на неизвестный сервер.')
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected:
            for name, _ in redirected.header_items():
                if name.lower() in ('authorization', 'cookie', 'proxy-authorization'):
                    redirected.remove_header(name)
        return redirected


def public_repository_metadata(repo):
    request = urllib.request.Request('https://huggingface.co/api/models/' + repo + '?blobs=true')
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), HuggingFaceMetadataRedirect)
        with opener.open(request, timeout=30) as response:
            data = response.read(8 * 1024 * 1024 + 1)
        if len(data) > 8 * 1024 * 1024:
            raise StudioError('Ответ Hugging Face слишком большой.')
        return json.loads(data)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise StudioError('Не удалось получить сведения Hugging Face. Проверьте адрес и интернет.') from exc


def repository(repo):
    if not isinstance(repo,str):raise StudioError('Укажите репозиторий Hugging Face.')
    if repo.startswith('https://huggingface.co/'):
        repo=urlsplit(repo).path.strip('/').split('/tree/')[0].split('/resolve/')[0]
    if not re.fullmatch(r'[\w.-]+/[\w.-]+',repo):
        raise StudioError('Укажите Hugging Face репозиторий вида автор/модель.')
    info=public_repository_metadata(repo)
    if info.get('private') or info.get('gated'):
        raise StudioError('Этот репозиторий требует вход или разрешение. Выберите открытый Hugging Face репозиторий либо локальный GGUF.')
    revision=info.get('sha','')
    if not re.fullmatch(r'[a-f0-9]{40}',revision):raise StudioError('Источник не вернул закреплённую ревизию.')
    files=[]
    for item in info.get('siblings',[]):
        name=item.get('rfilename','');lfs=item.get('lfs') or {}
        if name.endswith('.gguf') and '/' not in name and re.fullmatch(r'[\w.+-]+\.gguf',name) and re.fullmatch(r'[a-f0-9]{64}',lfs.get('sha256','')):
            files.append({'name':name,'bytes':lfs['size'],'sha256':lfs['sha256']})
    if not files:raise StudioError('Нет доступных GGUF с размером и SHA-256.')
    return {'repo':repo,'revision':revision,'files':files}


class WriterDownloads:
    def __init__(self,root):
        self.root=Path(root);self.lock=threading.Lock();self.cancel=threading.Event();self.state={'status':'idle'};self.thread=None
    def status(self):
        with self.lock:return dict(self.state)
    def update(self,**values):
        with self.lock:self.state.update(values)
    def stop(self):
        self.cancel.set()
        if self.thread and self.thread.is_alive():self.update(status='cancelling',bytes_per_second=0)
        return self.status()
    def start(self,plan):
        with self.lock:
            if self.thread and self.thread.is_alive():raise StudioError('Скачивание уже идёт.',409)
            self.cancel.clear();self.state={'status':'downloading','message':'Скачивание…','bytes':0,'total_bytes':0}
            if plan.get('vision_bundle'):
                self.state.update(vision_model_id=plan['model']['id'],total_bytes=plan.get('download_bytes',0),message='Подготавливаем компоненты…')
            self.thread=threading.Thread(target=self.run,args=(plan,),daemon=True,name='studio-writer-download')
            self.thread.start()
        return self.status()
    def run(self,plan):
        try:
            if plan.get('vision_bundle'):
                from .writer_vision import install, plan as vision_plan
                offered=vision_plan(self.root,plan['model'],plan['kind'])
                if not offered or not offered['offer']:raise StudioError('Подходящие компоненты уже подключены или не определены.')
                if shutil.disk_usage(self.root).free < offered['offer']['download_bytes']+512*1024**2:
                    raise StudioError('Недостаточно места для скачивания.')
                started=time.monotonic(); initial=[None]
                def update_progress(done,total):
                    if initial[0] is None: initial[0]=done
                    elapsed=time.monotonic()-started
                    self.update(bytes=done,total_bytes=total,bytes_per_second=max(0,done-initial[0])/elapsed if elapsed>.1 and done<total and not self.cancel.is_set() else 0,stage='verifying' if done==total else 'downloading')
                install(self.root,plan['model'],plan['kind'],self.cancel,update_progress,
                        lambda message:self.update(message=message,filename=message.removeprefix('Скачиваем '),threads=16))
            elif plan.get('runtime'):
                install_runtime(self.root,plan['runtime'],self.cancel,lambda n,t:self.update(bytes=n,total_bytes=t),plan.get('variant','standard'))
            else:
                target=self.root/'models/writer'/plan['repo'].replace('/','--')
                needed=sum(f['bytes'] for f in plan['files'] if not (target/f['name']).is_file())
                if needed and shutil.disk_usage(self.root).free<needed+512*1024**2:
                    raise StudioError('Недостаточно места для скачивания.')
                for item in plan['files']:
                    self.update(message='Скачиваем '+item['name'], filename=item['name'], threads=16)
                    started=time.monotonic(); initial=[None]
                    def progress(done,total):
                        if initial[0] is None: initial[0]=done
                        elapsed=time.monotonic()-started
                        self.update(bytes=done,total_bytes=total,bytes_per_second=max(0,done-initial[0])/elapsed if elapsed>.1 and done<total and not self.cancel.is_set() else 0,stage='verifying' if done==total else 'downloading')
                    def stage(value):
                        self.update(stage=value,bytes_per_second=0,message=('Ждём соединения: ' if value=='waiting_connection' else 'Скачиваем: ')+item['name'])
                    download_model('https://huggingface.co/'+plan['repo']+'/resolve/'+plan['revision']+'/'+quote(item['name']),target/item['name'],item['bytes'],item['sha256'],self.cancel,progress,stage)
                    manifest=read_json(target/'download-manifest.json',{'repo':plan['repo'],'files':{}})
                    manifest['files'][item['name']]={**item,'revision':plan['revision']}
                    atomic_json(target/'download-manifest.json',manifest)
                # Bind only the explicitly selected pair, after both files are present.
                manifest=read_json(target/'download-manifest.json',{'repo':plan['repo'],'files':{}})
                selected=plan['files']
                models=[f['name'] for f in selected if not re.search(r'mmproj|projector',f['name'],re.I)]
                projectors=[f['name'] for f in selected if re.search(r'mmproj|projector',f['name'],re.I)]
                if len(models)==1 and len(projectors)<=1:
                    manifest.setdefault('projectors',{})[models[0]]=projectors[0] if projectors else ''
                    atomic_json(target/'download-manifest.json',manifest)
            self.update(status='completed',message='Готово',bytes_per_second=0)
        except Exception as exc:
            self.update(status='cancelled' if self.cancel.is_set() else 'error',bytes_per_second=0,message=str(exc) if isinstance(exc,StudioError) else 'Скачивание не завершено. Можно повторить.')
