"""Studio RefMod library. CPU-only validation; encoding belongs to owned Comfy jobs."""
from __future__ import annotations
import copy
import hashlib
import json
import math
import struct
import uuid
from .storage import StudioError, atomic_json, identifier, uid
from .media_inputs import import_asset, asset_path, run_media, INPUT_OPTIONS

MAX_FILE = 256 * 1024 * 1024
# Studio resource guards, not model or upstream format limits.
MAX_TOKENS = 65536
MAX_PHOTOS = 32
APPEARANCE_TEMPLATE = 'Внешность — по референсам. Сохранять одного и того же персонажа: лицо, причёску, телосложение и характерные видимые особенности. Не придумывать черты, которых не видно. Одежда и действие задаются в сцене.'
DETAILS_TEMPLATE = 'Внешность — по референсам. Сохранять лицо, причёску, телосложение, пропорции и различимые особые приметы: форму ушей, родинки, шрамы или татуировки, только если они действительно видны. Не придумывать скрытые детали. Одежду, окружение и действие брать из описания текущей сцены.'

def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda: f.read(1024 * 1024), b''):
            h.update(b)
    return h.hexdigest()

def inspect_mod(path):
    """Read bounded safetensors headers, never deserialize executable objects."""
    try:
        size = path.stat().st_size
        if not 16 < size <= MAX_FILE:
            raise ValueError()
        with path.open('rb') as f:
            n = struct.unpack('<Q', f.read(8))[0]
            if not 0 < n <= min(size - 8, 4 * 1024 * 1024):
                raise ValueError()
            header = json.loads(f.read(n))
        if not isinstance(header,dict):raise ValueError()
        meta = json.loads(header.get('__metadata__', {}).get('refmod_meta', '{}'))
        if not isinstance(meta,dict):raise ValueError()
        t = header['latent']
        shape = t['shape']
        if meta.get('kind') not in ('image', 'video') or len(shape) != 5 or shape[:2] != [1, 24]:
            raise ValueError()
        if any(type(v) is not int or v <= 0 for v in shape) or shape[3] % 2 or shape[4] % 2:
            raise ValueError()
        if t['dtype'] not in ('F16', 'BF16', 'F32') or (meta['kind']=='image' and shape[2]!=1):
            raise ValueError()
        for key,dim in (('latent_t',shape[2]),('latent_h',shape[3]),('latent_w',shape[4])):
            if key in meta and meta[key]!=dim:raise ValueError()
        tokens = shape[2] * (shape[3] // 2) * (shape[4] // 2)
        if tokens > MAX_TOKENS:
            raise StudioError(f'Мод превышает лимит Studio {MAX_TOKENS} референсных токенов.')
        sizes = {'F16': 2, 'BF16': 2, 'F32': 4, 'U8': 1, 'I64': 8, 'I32': 4, 'BOOL': 1}
        spans = []
        for key, tensor in header.items():
            if key == '__metadata__':
                continue
            lo, hi = tensor['data_offsets']
            dims = tensor['shape']
            if any(type(v) is not int or v < 0 for v in dims):
                raise ValueError()
            if not 0 <= lo <= hi <= size - 8 - n or hi-lo != math.prod(dims) * sizes[tensor['dtype']]:
                raise ValueError()
            spans.append((lo, hi))
        spans.sort()
        if not spans or spans[0][0]!=0 or spans[-1][1]!=size-8-n or any(a[1] != b[0] for a,b in zip(spans, spans[1:])):
            raise ValueError()
        return {'kind': meta['kind'], 'tokens': tokens, 'shape': shape, 'sha256': digest(path), 'bytes': size}
    except (ValueError, KeyError, TypeError, AttributeError, OSError, struct.error):
        raise StudioError('Ожидается целый визуальный RefMod .safetensors, а не LoRA или checkpoint.', 415) from None

def card(store, pid):
    p = store.get(pid)
    if p.get('workspace') != 'refmod':
        raise StudioError('Персонаж не найден.', 404)
    return p

def public_card(service, p):
    from .refmod_management import details
    return {'id': p['id'], 'revision': p['revision'], 'name': p['title'], **p['refmod'],
            **details(service,p),
            'sources': p.get('references', []), 'active_job_id': p.get('active_job_id'),
            'jobs': [j for j in service.jobs.values() if j['project_id'] == p['id']]}

def text(value, limit=1000):
    if not isinstance(value, str) or len(value) > limit:
        raise StudioError('Слишком длинное или некорректное описание.')
    return value.strip()

def dimensions(data):
    w,h = data.get('width',768),data.get('height',1024)
    if any(type(v) is not int or not 320 <= v <= 2048 or v % 32 for v in (w,h)) or not .25 <= w/h <= 4:
        raise StudioError('Размер: 320–2048, кратный 32; пропорции от 1:4 до 4:1.')
    return w,h

def resize(service,pid,data):
    w,h=dimensions(data)
    with service.store.lock:
        p=editable(service,pid,data.get('revision'))
        if p['references']:
            raise StudioError('Размер меняется до добавления источников. Для другого размера создайте новую карточку или уберите назначения фото; оригиналы сохранятся.',409)
        p['refmod'].update(width=w,height=h)
        service.store.save(p,'refmod_resize')
        return public_card(service,p)

def create(service, data):
    w,h = dimensions(data)
    name = text(data.get('name',''),80) or 'Новый персонаж'
    with service.store.lock:
        p = service.store.create({'title':name,'scene_count':1,'scene_duration':5})
        p['workspace']='refmod'
        p['refmod']={'width':w,'height':h,'description':text(data.get('description','')) or APPEARANCE_TEMPLATE,'state':'draft'}
        service.store.save(p,'refmod_create')
        from .character_library import promote
        promote(service.store,p)
    return public_card(service,p)

def editable(service, pid, revision):
    p = service.checked(pid,{'revision':revision})
    if p.get('trashed_at'):
        raise StudioError('Сначала восстановите персонажа из корзины.',409)
    if p.get('workspace')!='refmod' or p['refmod']['state']=='ready':
        raise StudioError('Готовый мод неизменяем. Создайте новую версию.',409)
    return p

def upload(service,pid,fields,files):
    with service.store.lock:
        p=editable(service,pid,int(fields.get('revision',-1)))
        filename,content=files.get('file',('',b''))
        from .input_library import InputAsset
        if not content or not isinstance(content, InputAsset) and len(content)>MAX_FILE:
            raise StudioError('Пустой файл или больше 256 МиБ.',413)
        if len(p['references'])>=MAX_PHOTOS:
            raise StudioError(f'В Studio для одного мода: до {MAX_PHOTOS} фото или одно видео, в пределах {MAX_TOKENS} токенов.')
        meta=p['refmod']; w,h=meta['width'],meta['height']
        asset=import_asset(service.store,p,content,filename,'reference')
        if asset['kind'] not in ('image','video'):
            raise StudioError('Здесь нужны фотографии или видео.')
        if asset['kind']=='video' and p['references'] or any(a['kind']=='video' for a in p['references']):
            raise StudioError('Видео создаёт отдельный мод; не смешивайте его с фотографиями.')
        crop=json.loads(fields.get('crop','null'))
        if asset['kind']=='image':
            if (asset['width'],asset['height'])!=(w,h):
                raise StudioError(f'Все фото должны быть {w}×{h}. Подтвердите обрезку каждого отличающегося фото.',409)
            if 'original_file' in files:
                orig_name,orig_data=files['original_file']
                original=import_asset(service.store,p,orig_data,orig_name,'reference')
                if original['kind']!='image':
                    raise StudioError('Оригинал должен быть фотографией.')
                asset.update(original=original,crop=crop)
        else:
            if not isinstance(crop,dict):
                raise StudioError('Выберите рамку для видео.')
            vals=[crop.get(k) for k in ('x','y','width','height')]
            if any(type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1 for v in vals):
                raise StudioError('Некорректная рамка видео.')
            x,y,cw,ch=vals
            start=float(fields.get('start',0)); frames=int(fields.get('frames',22))
            if cw<=0 or ch<=0 or x+cw>1.00001 or y+ch>1.00001 or not math.isfinite(start) or start<0 or frames not in (22,39,56):
                raise StudioError('Выберите 22, 39 или 56 кадров и допустимый участок.')
            if start+frames/24 > asset.get('duration',0)+.05:
                raise StudioError('Выбранный участок выходит за конец видео.')
            original=copy.deepcopy(asset); out=service.store.project_dir(pid)/'assets'/(uid()+'.mp4')
            fit=crop.get('mode','crop')
            if fit not in ('crop','pad'):raise StudioError('Выберите обрезку или вписывание.')
            if fit=='pad':
                if (x,y,cw,ch)!=(0,0,1,1):raise StudioError('Вписывание использует полный исходный кадр.')
                vf=f'scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=0x808080,setsar=1,fps=24'
            else:
                vf=f'crop=iw*{cw}:ih*{ch}:iw*{x}:ih*{y},scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,fps=24'
            run_media(['ffmpeg.exe','-v','error','-nostdin',*INPUT_OPTIONS,'-ss',str(start),'-i',asset_path(service.store,pid,asset),'-an','-vf',vf,'-frames:v',str(frames),'-c:v','libx264','-pix_fmt','yuv420p','-y',out],root=service.store.root)
            asset=import_asset(service.store,p,out.read_bytes(),out.name,'reference')
            asset.update(original=original,crop=crop,source_start=start,frames=frames)
        p['references'].append(asset)
        service.store.save(p,'refmod_source')
        return public_card(service,p)

def remove(service,pid,data):
    with service.store.lock:
        p=editable(service,pid,data.get('revision'))
        p['references']=[a for a in p['references'] if a['id']!=data.get('asset_id')]
        service.store.save(p,'refmod_remove_source')
        return public_card(service,p)

def import_mod(service,pid,fields,files):
    with service.store.lock:
        p=editable(service,pid,int(fields.get('revision',-1)))
        name,content=files.get('file',('',b''))
        if not name.lower().endswith('.safetensors') or not content or len(content)>MAX_FILE:
            raise StudioError('Выберите RefMod .safetensors до 256 МиБ.')
        folder=service.store.project_dir(pid); temp=folder/(uid()+'.safetensors')
        temp.write_bytes(content); meta=inspect_mod(temp)
        with temp.open('rb') as f:
            n=struct.unpack('<Q',f.read(8))[0]; header=json.loads(f.read(n))
            frame=header.get('enc_0')
            if frame and frame['dtype']=='U8':
                a,b=frame['data_offsets']; f.seek(8+n+a); preview_data=f.read(b-a)
                preview_name='stored-frame.jpg'
            elif 'original_file' in files:
                preview_name,preview_data=files['original_file']
            else:
                raise StudioError('В старом моде нет встроенного превью. Выберите фото-превью вместе с модом; оно нужно для сценариста.')
        asset=import_asset(service.store,p,preview_data,preview_name,'reference')
        if asset['kind']!='image':raise StudioError('Превью должно быть фотографией.')
        preview=folder/'character.png'
        run_media(['ffmpeg.exe','-v','error','-nostdin',*INPUT_OPTIONS,'-i',asset_path(service.store,pid,asset),'-frames:v','1','-vf','scale=512:512:force_original_aspect_ratio=decrease','-update','1','-y',preview],root=service.store.root)
        target=folder/'character.safetensors'
        if target.exists():raise StudioError('Эта версия уже сохранена.',409)
        temp.rename(target)
        p['refmod'].update(meta,state='ready',imported=True,preview_url=f'/api/refmods/{pid}/preview',download_url=f'/api/refmods/{pid}/download')
        p['status']='completed'; service.store.save(p,'refmod_import')
        return public_card(service,p)

def run(service,pid,data):
    from .h3_terms import require
    require(service.store.root)
    with service.store.lock:
        p=editable(service,pid,data.get('revision'))
        if any(j['status'] in ('running','queued','cancelling') for j in service.jobs.values()):
            raise StudioError('Дождитесь окончания текущего задания Studio.',409)
        if not p['references']:
            raise StudioError('Добавьте фотографии или видео.')
        if len(p['references'])>MAX_PHOTOS:
            raise StudioError(f'В Studio разрешено до {MAX_PHOTOS} фото в одной карточке.')
        if any((a['width'],a['height'])!=(p['refmod']['width'],p['refmod']['height']) for a in p['references']):
            raise StudioError('Приведите все источники к выбранному размеру.')
        latent_t=sum(5*math.ceil(a['frames']/17)-3 if a['kind']=='video' else 1 for a in p['references'])
        if latent_t*(p['refmod']['width']//32)*(p['refmod']['height']//32)>MAX_TOKENS:
            raise StudioError(f'Слишком большой мод: сократите набор или создайте карточку меньшего размера (до {MAX_TOKENS} токенов).')
        return service.launch(p,'render',lambda job: worker(service,job),extra={'refmod':True,'prompt_id':str(uuid.uuid4())})

def worker(service,job):
    cancel=service.cancel_events[job['id']]
    if service.engine.status(True)['status']!='ready':
        service.engine.start(cancelled=lambda: cancel.is_set() or service.closing.is_set())
        for _ in range(120):
            if cancel.wait(1) or service.closing.is_set():
                raise StudioError('Создание отменено до отправки.')
            if service.engine.status(True)['status']=='ready':
                break
    info=service.engine.preflight()
    if 'StudioCreateRefMod' not in info:
        raise StudioError('Движок не загрузил RefMods. Закройте его после завершения работ и запустите снова.')
    from .required_vae import ensure_for_refmod
    ensure_for_refmod(service, job)
    from .h3_models import selected_vae
    settings=service.settings.get(); comfy=(service.store.root/settings['comfy_path']).resolve()
    vae=selected_vae(comfy,settings.get('h3_video_vae',''), studio_root=service.store.root)
    graph={'1':{'class_type':'VAELoader','inputs':{'vae_name':vae}},'2':{'class_type':'StudioCreateRefMod','inputs':{'vae':['1',0],'project_id':job['project_id']}}}
    from .gpu_policy import resolve
    if settings.get('gpu_execution'):
        plan=resolve(settings)
        if plan['mode']=='split' and plan['video_vae_role']=='secondary':
            graph['1']['class_type']='StudioVAELoader'
            graph['1']['inputs'].update(gpu_uuid=plan['secondary_uuid'],policy_sha256=plan['policy_sha256'])
    atomic_json(service.store.project_dir(job['project_id'])/'refmod-workflow.json',graph)
    with service.store.lock:
        if cancel.is_set():
            raise StudioError('Отменено до отправки.')
        job.update(submitted=True,client_id=service.client_id,message='Кодирование RefMod через H3 VAE')
        service.persist_job(job)
    try:
        result=service.engine.call('/prompt',{'prompt':graph,'prompt_id':job['prompt_id'],'client_id':service.client_id},timeout=30)
    except StudioError as exc:
        # A lost response is ambiguous: monitor the persisted ID, never resubmit.
        job['message']='Проверяется отправка RefMod: '+str(exc)
        service.persist_job(job)
        return service.monitor_render(job)
    if result.get('error') or result.get('node_errors'):
        job['submitted']=False
        raise StudioError('RefMod workflow отклонён: '+str(result.get('error',result.get('node_errors')))[:800])
    service.monitor_render(job)

def complete(service,job):
    with service.store.lock:
        p=card(service.store,job['project_id']); path=service.store.project_dir(p['id'])/'character.safetensors'
        result=inspect_mod(path)
        preview=service.store.project_dir(p['id'])/'character.png'
        if not preview.is_file():
            raise StudioError('Мод сохранён без превью; проверьте результат задания.')
        p['refmod'].update(result,state='ready',preview_url=f"/api/refmods/{p['id']}/preview",download_url=f"/api/refmods/{p['id']}/download")
        p['status']='completed'
        service.store.save(p,'refmod_ready')
        service.finish(job,'completed','Персонаж сохранён. Его можно выбрать для сцены или скачать для ComfyUI.')

def inherit_cast(project, scenes):
    """Carry the explicit film-wide cast into newly created scene drafts."""
    cast=project.get('refmod_cast', [])
    if cast:
        for scene in scenes:
            scene['refmods']=copy.deepcopy(cast)
            if scene.get('generation_mode', 'standard') != 'standard':
                scene['keyframe_model'] = 'ref2va'


CAST_WRITER_RULES = '''Selected RefMod characters are user-assigned visual references, not optional suggestions.
Keep their names, identities, appearance and specified clothing consistent in every assigned scene.
A film-wide character_cast applies to every scene, including newly appended scenes. Roles describe the story;
write a distinct action for each scene, not the same action repeatedly. Do not replace or rename selected people.
Use the actual input_contract labels to bind each person to a distinct Subject in the H3 prompt.
Clothing or location must not change without an explicit story instruction. Do not invent unseen facial details.
Character identity does not lock reference clothing or background. Explicit clothing, setting and action
in the current scene override those in RefMod reference images; retain the face and body identity.
RefMods remain authoritative identity references in each assigned scene. Continuation is a separate
setting: when enabled, preserve motion and sound from the previous accepted tail while retaining
the original character identity. Describe only the anchors and references in input_contract.'''


def writer_cast(project):
    return [{key:row.get(key,'') for key in ('name','description','role','clothing')}
            for row in project.get('refmod_cast', [])]


def resolve_selection(service, rows):
    if not isinstance(rows,list) or len(rows)>8:
        raise StudioError('До восьми персонажей.')
    chosen=[]; seen=set(); total=0
    for row in rows:
        if not isinstance(row,dict):raise StudioError('Некорректное назначение персонажа.')
        entry=card(service.store,identifier(row.get('id'))); meta=entry['refmod']
        if entry.get('trashed_at'):
            raise StudioError('Сначала восстановите выбранного персонажа из корзины.',409)
        name=text(row.get('name',entry['title']),80)
        if meta['state']!='ready' or not name or name.casefold() in seen:
            raise StudioError('Выберите готовые моды и разные непустые имена.')
        seen.add(name.casefold())
        path=service.store.project_dir(entry['id'])/'character.safetensors'
        actual=inspect_mod(path)
        if actual['sha256']!=meta['sha256']:
            raise StudioError('Файл персонажа изменился. Импортируйте его новой версией.',409)
        total+=actual['tokens']
        chosen.append({'id':entry['id'],'name':name,'role':text(row.get('role','')),'clothing':text(row.get('clothing','')),
                       'description':meta['description'],'kind':actual['kind'],'tokens':actual['tokens'],'sha256':actual['sha256']})
    if total>MAX_TOKENS:
        raise StudioError(f'Суммарно больше {MAX_TOKENS} референсных токенов. Выберите меньшие моды.')
    return chosen


def select(service,pid,index,data):
    with service.store.lock:
        p=service.checked(pid,data)
        if not 0<=index<len(p['scenes']) or p.get('workspace') in ('audio','clip_edit','refmod'):
            raise StudioError('Выберите сцену видеопроекта.')
        scene=p['scenes'][index]
        if p.get('refmod_cast') and 'scope' not in data:
            raise StudioError('Включены общие персонажи фильма. Измените их через «Видео → Персонажи фильма», явно выбрав все сцены или одну.',409)
        scope=data.get('scope','scene')
        if scope not in ('scene','project'):
            raise StudioError('Область персонажей: scene или project.')
        targets=p['scenes'] if scope=='project' else [scene]
        chosen=resolve_selection(service,data.get('characters'))
        for target in targets:
            target['refmods']=copy.deepcopy(chosen)
            if chosen and target.get('generation_mode', 'standard') != 'standard':
                target['keyframe_model'] = 'ref2va'
            target.pop('prompt_binding',None)
            if target.get('prompt'): target['prompt_stale']=True
        if scope=='project' and chosen:
            p['refmod_cast']=copy.deepcopy(chosen)
        else:
            # Returning to per-scene editing preserves other assigned scenes.
            p.pop('refmod_cast',None)
        service.store.save(p,'project_refmods' if scope=='project' else 'scene_refmods')
        return service.project(pid)

def augment_contract(project,index,result):
    chosen=project['scenes'][index].get('refmods',[])
    if not chosen: return result
    scene=project['scenes'][index]
    result['h3_mode']='ref2va'; result['refmods']=copy.deepcopy(chosen)
    for row in result['refmods']:
        field='picture_count' if row['kind']=='image' else 'video_count'
        result[field]+=1
        label=('Picture ' if row['kind']=='image' else 'Video ')+str(result[field])
        row['label']=label
        result['labels'].append({'label':label,'kind':row['kind'],'asset_id':row['id'],'role':'refmod',
            'description':f"Character {row['name']}; appearance: {row['description']}; role: {row['role']}; clothing for this scene: {row['clothing']}. Define a distinct Subject from <{label}> and keep this binding throughout."})
    return result

def configure_graph(store,graph,spec):
    rows=spec['input_contract'].get('refmods',[])
    if not rows:return
    for row in rows:
        path=store.project_dir(identifier(row['id']))/'character.safetensors'
        if digest(path)!=row['sha256']:
            raise StudioError('Изменился файл персонажа. Выберите версию снова.',409)
    graph['8']={'class_type':'StudioRefModCondition','inputs':{'clip':['2',0],'vae':['3',0],'audio_vae':['4',0],
        'prompt':spec['prompt'],'project_id':spec['project_id'],'inputs_json':json.dumps(spec['input_contract'],ensure_ascii=False),
        'width':spec['width'],'height':spec['height'],'length':spec['timing']['sampled_frames']}}
