"""Discover local adapters and keep private, bounded notes outside model bundles."""
from datetime import datetime, timezone
from functools import lru_cache
import os
import hashlib
from pathlib import Path

from .storage import StudioError, atomic_json, read_json
from .user_loras import inspect, user_folder, is_accelerator


def plain(value, limit):
    if not isinstance(value,str) or len(value)>limit or any(ord(c)<32 and c not in '\n\t' for c in value):
        raise StudioError('Некорректный или слишком длинный текст карточки LoRA.')
    return value.strip()


def notes(root):
    path=Path(root)/'data/lora-library.json'
    if path.exists() and path.stat().st_size>4*1024**2:
        raise StudioError('Файл описаний LoRA слишком большой.')
    value=read_json(path,{})
    if not isinstance(value,dict):raise StudioError('Повреждён файл описаний LoRA.')
    return value


@lru_cache(maxsize=512)
def checked(path,size,mtime):
    try:return {**inspect(Path(path)),'selectable':True}
    except (StudioError,OSError,ValueError) as error:
        return {'compatibility':'incompatible','base_model':'','selectable':False,'compatibility_message':str(error)[:500]}


def installed_items(root,settings,*,filtered=False):
    from .model_paths import model_bases, resolve_model
    from .lora_filters import scan_roots
    root=Path(root).resolve();saved=notes(root);items=[];seen=set()
    scans=scan_roots(root,root/settings['comfy_path']) if filtered else [(base,base) for base in model_bases(root/settings['comfy_path'],'loras',studio_root=root)]
    for base,scan in scans:
        if not scan.is_dir():continue
        for directory,dirs,files in os.walk(scan,followlinks=False):
            dirs[:]=[d for d in dirs if not d.startswith('.') and not (Path(directory)/d).is_symlink()
                     and not getattr(Path(directory)/d,'is_junction',lambda:False)()]
            for filename in sorted(files):
                path=Path(directory)/filename
                if not filename.lower().endswith('.safetensors') or path.is_symlink() or not path.resolve().is_relative_to(base.resolve()):continue
                name=path.relative_to(base).as_posix()
                if name.casefold() in seen:continue
                seen.add(name.casefold());stat=path.stat();info=dict(checked(str(path),stat.st_size,stat.st_mtime_ns))
                if filtered:
                    resolved = resolve_model(root/settings['comfy_path'], 'loras', name, studio_root=root)
                    if resolved and resolved[1].resolve() != path.resolve():
                        info.update(selectable=False, shadowed=True, compatibility_message='Одноимённая LoRA из другой папки имеет приоритет. Переименуйте этот файл, чтобы выбирать его отдельно.')
                info['kind']='accelerator' if is_accelerator(name) else 'effect'
                if info['kind']=='accelerator':
                    info.update(selectable=False,compatibility_message='Ускоритель выбирается в параметрах генерации.')
                row=saved.get(name,{})
                if not isinstance(row,dict):row={}
                safe={}
                for key,limit in [('title',160),('description',4000),('trigger_words',2000),('source_url',2048),('base_model',500),('license',500)]:
                    try:safe[key]=plain(row.get(key,''),limit)
                    except StudioError:safe[key]=''
                items.append({'name':name,'title':safe['title'] or path.stem,'bytes':stat.st_size,'path':str(path.resolve()),
                    'created_at':datetime.fromtimestamp(stat.st_ctime,timezone.utc).isoformat(),
                    'description':safe['description'],'trigger_words':safe['trigger_words'],'auto_trigger':row.get('auto_trigger',True) is not False,'source_url':safe['source_url'],
                    **info,'hidden':row.get('hidden') is True,'base_model':info.get('base_model') or safe['base_model'],'license':safe['license']})
    return sorted(items,key=lambda row:row['title'].casefold())


def library(service):
    settings=service.settings.get()
    from .lora_filters import view
    from .lora_downloads import PUBLIC_ADAPTERS
    items=gallery_items(service.store.root,settings,include_hidden=True)
    return {'items':[item for item in items if not item['hidden']],'hidden_items':[item for item in items if item['hidden']], 'filters':view(service),'selected':settings.get('h3_extra_lora',''),
            'strength':settings.get('h3_extra_lora_strength',1.0),'download':manager(service).status(),
            'recommended':[dict(row) for row in PUBLIC_ADAPTERS]}


@lru_cache(maxsize=128)
def file_digest(path,size,mtime):
    with Path(path).open('rb') as handle:
        return hashlib.file_digest(handle,'sha256').hexdigest()


def gallery_items(root,settings,*,include_hidden=False):
    """Show every discovered file with its compatibility result; merge identical copies."""
    from .lora_filters import settings as filter_settings
    config=filter_settings(root)
    candidates = [item for item in installed_items(root,settings,filtered=True)
                  if (include_hidden or not item['hidden']) and not (config['hide_incompatible'] and item['compatibility']=='incompatible')]
    raw_filters = read_json(Path(root) / 'data/lora-filters.json', {})
    if 'include_external' not in raw_filters:
        own = (Path(root) / 'engine/models/loras').resolve()
        explicit = [(Path(root) / folder).resolve() for folder in config['folders']]
        candidates = [item for item in candidates if Path(item['path']).is_relative_to(own)
                      or any(Path(item['path']).is_relative_to(folder) for folder in explicit)
                      or (item['kind'] == 'effect' and item['compatibility'] == 'known_h3')]
    groups={};result=[]
    candidates.sort(key=lambda x:(x['name']!=settings.get('h3_extra_lora'),not x['name'].startswith('studio-user/')))
    for item in candidates:
        key=(Path(item['name']).name.casefold(),item['bytes'],item['hidden'],item.get('shadowed', False))
        existing=groups.get(key)
        if existing:
            path=Path(item['path']);other=Path(existing['path'])
            if file_digest(str(path),path.stat().st_size,path.stat().st_mtime_ns)==file_digest(str(other),other.stat().st_size,other.stat().st_mtime_ns):
                existing['aliases'].append(item['name']);continue
        item['aliases']=[item['name']];item['default_strength']=notes(root).get(item['name'],{}).get('default_strength',1.0)
        groups[key]=item;result.append(item)
    return sorted(result,key=lambda x:x['title'].casefold())


def save_metadata(service,data):
    if not isinstance(data,dict) or set(data)-{'name','title','description','trigger_words','auto_trigger','default_strength','hidden'}:
        raise StudioError('Разрешены имя файла, название, описание и слова активации LoRA.')
    name=data.get('name')
    with service.store.lock:
        item=next((x for x in installed_items(service.store.root,service.settings.get()) if x['name']==name),None)
        if item is None:raise StudioError('LoRA не найдена в библиотеке.',404)
        rows=notes(service.store.root);row=rows.get(name,{})
        if not isinstance(row,dict):row={}
        rows[name]=row
        if 'hidden' in data:
            if type(data['hidden']) is not bool:raise StudioError('Скрытие LoRA должно быть включено или выключено.')
            row['hidden']=data['hidden']
            # One card can represent identical files in several folders.
            group=next((x for x in gallery_items(service.store.root,service.settings.get(),include_hidden=True)
                        if name in x['aliases']),None)
            for alias in (group or {}).get('aliases',[]):
                rows.setdefault(alias,{})['hidden']=data['hidden']
        if 'default_strength' in data:
            from .generation_options import validate_options
            validate_options({'generation':{'extra_lora_strength':data['default_strength']}})
            row['default_strength']=data['default_strength']
        if 'auto_trigger' in data:
            if type(data['auto_trigger']) is not bool:raise StudioError('Автоактивация должна быть включена или выключена.')
            row['auto_trigger']=data['auto_trigger']
        for key,limit in [('title',160),('description',4000),('trigger_words',2000)]:
            if key in data:row[key]=plain(data[key],limit)
        atomic_json(service.store.root/'data/lora-library.json',rows)
    return next(x for x in installed_items(service.store.root,service.settings.get()) if x['name']==name)


def record_source(service,name,plan):
    with service.store.lock:
        rows=notes(service.store.root)
        row=rows.get(name,{})
        if not isinstance(row,dict):row={}
        rows[name]=row
        row.update({key:plan.get(key,'') for key in ('source_url','base_model','license')})
        from .lora_downloads import PUBLIC_ADAPTERS
        for item in PUBLIC_ADAPTERS:
            if plan.get('repo') == item['repo'] and plan.get('filename') == item['filename']:
                for key in ('title','description','trigger_words','default_strength'):
                    row.setdefault(key,item[key])
                break
        atomic_json(service.store.root/'data/lora-library.json',rows)


def open_folder(service,data):
    name=data.get('name')
    if name is None or name=='':
        folder=user_folder(service.store.root);folder.mkdir(parents=True,exist_ok=True)
    else:
        item=next((x for x in installed_items(service.store.root,service.settings.get()) if x['name']==name),None)
        if item is None:raise StudioError('LoRA не найдена в библиотеке.',404)
        folder=Path(item['path']).parent
    from .shell_open import open_path
    return open_path(folder, root=service.store.root)


def manager(service):
    with service.store.lock:
        if not hasattr(service,'lora_downloads'):
            from .lora_downloads import LoraDownloads
            service.lora_downloads=LoraDownloads(service)
        return service.lora_downloads


def route(handler,path,method):
    service=handler.service
    if path=='/lora-library.js' and method=='GET':
        handler.file(service.store.root/'frontend/lora-library.js');return True
    if path=='/api/loras/active' and method=='GET':
        from .lora_activation import public_state
        handler.send_json(public_state(service.store.root,service.settings.get()));return True
    if path=='/api/loras' and method=='GET':handler.send_json(library(service));return True
    if path=='/api/loras/status' and method=='GET':handler.send_json(manager(service).status());return True
    if path=='/api/loras/filters' and method=='POST':
        from .lora_filters import update
        handler.send_json(update(service,handler.json_body()));return True
    actions={'/api/loras/metadata':lambda data:save_metadata(service,data),
             '/api/loras/open-folder':lambda data:open_folder(service,data),
             '/api/loras/download-plan':lambda data:manager(service).plan(data.get('url')),
             '/api/loras/download':lambda data:manager(service).start(data.get('plan_id'),data.get('threads',16)),
             '/api/loras/download-cancel':lambda data:manager(service).stop()}
    if path in actions and method=='POST':
        handler.send_json(actions[path](handler.json_body()));return True
    return False
