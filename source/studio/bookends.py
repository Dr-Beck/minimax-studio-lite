"""Prepare an independent outro from an explicitly accepted, completed intro."""
import hashlib
import shutil
from .storage import StudioError, atomic_json, contained, uid


def next_project(service, project_id, payload):
    with service.store.lock:
        p=service.checked(project_id,payload)
        if p['revision']!=payload.get('revision'):
            raise StudioError('Проект изменился. Обновите страницу.',409)
        if p.get('active_job_id') or any(j['project_id']==project_id and j['status'] in ('queued','running','cancelling') for j in service.jobs.values()):
            raise StudioError('Дождитесь завершения задания.',409)
        if p.get('trashed_at'):
            raise StudioError('Сначала восстановите проект.',409)
        index=payload.get('scene_index',0)
        if type(index) is not int or not 0<=index<len(p['scenes']):
            raise StudioError('Сцена не найдена.',404)
        scene=p['scenes'][index]
        take=next((t for t in scene['takes'] if t['id']==payload.get('take_id')),None)
        if not take or take.get('status')!='completed' or take.get('stale') or scene.get('accepted_take_id')!=take['id'] or take.get('config',{}).get('generation_mode')!='intro':
            raise StudioError('Сначала примите готовое начало видео.',409)
        previous=p.get('bookend_followup',{}).get(take['id'])
        if previous:return service.store.get(previous)
        source=contained(service.store.project_dir(project_id),f'takes/{take["id"]}/composite.mp4')
        if not source.is_file():raise StudioError('Полный ролик с началом не найден.',409)
        from .media_inputs import probe
        meta=probe(source);video=next(s for s in meta['streams'] if s['codec_type']=='video')
        new=service.store.create({'title':p['title']+' — конец','idea':'Добавить конец к готовому ролику. Опишите отдельный сценарий конца.',
            'scene_count':1,'scene_duration':p['scene_duration'],'aspect_ratio':p['aspect_ratio'],'resolution_mp':p.get('resolution_mp',.6)})
        folder=service.store.project_dir(new['id'])/'assets';folder.mkdir(exist_ok=True);asset_id=uid();target=folder/(asset_id+'.mp4')
        shutil.copyfile(source,target)
        with target.open('rb') as handle:sha=hashlib.file_digest(handle,'sha256').hexdigest()
        asset={'id':asset_id,'filename':target.name,'name':'Ролик с принятым началом.mp4','kind':'video','width':int(video['width']),'height':int(video['height']),
            'duration':float(meta['format']['duration']),'has_audio':any(s['codec_type']=='audio' for s in meta['streams']),
            'sha256':sha,'size':target.stat().st_size,'url':f'/media/{new["id"]}/assets/{target.name}'}
        atomic_json(folder/(asset_id+'.json'),asset)
        new['scenes'][0].update(generation_mode='outro',generation={'extra_lora':'','extra_lora_strength':1},media={'source_video':asset})
        new['notes']=f'Начало принято в проекте {project_id}, дубль {take["id"]}. Сценарий конца независимый.'
        service.store.validate_project(new);service.store.save(new,'bookend_outro')
        p.setdefault('bookend_followup',{})[take['id']]=new['id'];service.store.save(p,'bookend_followup')
        return new
