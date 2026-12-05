"""Shared, reversible crop/trim preparation for H3 reference videos."""
import math
import tempfile
from pathlib import Path
from .storage import StudioError
from .media_inputs import probe, run_media, INPUT_OPTIONS

def reframe(store, project_id, payload):
    """Replace a reference from its retained original; never trim a trim again."""
    from .media_inputs import upload_asset
    from .storage import contained
    with store.lock:
        project = store.media_project(project_id, payload['revision'])
        asset = next((a for a in project['references'] if a['id'] == payload.get('asset_id')), None)
        if not asset or asset['kind'] != 'video':
            raise StudioError('Видеореференс не найден. Обновите проект.', 404)
        original = asset.get('original') or asset
        from .media_inputs import asset_path
        path = asset_path(store, project_id, original)
        revision = project['revision']
        description = payload.get('description')
        if description is None:
            from .clip_edit import reference_roles
            role = reference_roles(project).get(asset['id'], {})
            description = role.get('description', asset.get('description', '')) if isinstance(role, dict) else asset.get('description', '')
            if not isinstance(description, str):
                description = ''
    supplied = payload.get('video_edit', {})
    if not isinstance(supplied, dict):
        raise StudioError('Некорректные настройки видеореференса.')
    previous = asset.get('video_reference') or {}
    edit = dict(supplied)
    if supplied and set(supplied) <= {'strict_motion', 'strict_motion_mp', 'long_motion', 'long_motion_range'}:
        # Toggling motion from the API keeps the selected portion of the original.
        edit.update({key: previous[key] for key in ('start', 'end', 'crop', 'role', 'include_audio')
                     if key in previous})
        edit.setdefault('include_audio', bool(asset.get('has_audio')))
    edit.setdefault('strict_motion', previous.get('strict_motion', False))
    edit.setdefault('strict_motion_mp', previous.get('strict_motion_mp', .3 if previous.get('strict_motion') else .5))
    edit.setdefault('long_motion', previous.get('long_motion', False))
    prior_range=previous.get('long_motion_range')
    if not prior_range and previous.get('long_motion') and 'start' in previous and 'end' in previous:
        prior_range={'start':previous['start'],'end':previous['end']}
    if prior_range:
        edit.setdefault('long_motion_range',prior_range)
    content, metadata = prepare_path(store.root, path, edit)
    metadata['source_name'] = original['name']
    return upload_asset(store, project_id, revision, content, Path(original['name']).stem+'-reference.mp4',
                        'reference', replace_asset_id=asset['id'], description=description,
                        video_prepared=metadata, video_original=original)

def options(value, duration, width, height):
    if not isinstance(value, dict) or set(value)-{'start','end','crop','role','include_audio','strict_motion','strict_motion_mp','long_motion','long_motion_range'}:
        raise StudioError('Некорректные настройки видеореференса.')
    start, end = value.get('start',0), value.get('end',duration)
    if any(type(v) not in (float,int) or not math.isfinite(v) for v in (start,end)) or not 0 <= start < end <= duration+.05:
        raise StudioError('Выберите начало и конец внутри видео.')
    long_motion=value.get('long_motion',False)
    if type(long_motion) is not bool:raise StudioError('long_motion должен быть true/false.')
    if long_motion and end-start < 2:
        raise StudioError('Длинный режим: выберите участок от 2 до 60 секунд.')
    if end-start > (60.01 if long_motion else 15.01):
        raise StudioError('Длинный режим принимает до 60 секунд; обычный — до 15 секунд. Выберите участок без молчаливой обрезки.')
    crop = value.get('crop') or {'x':0,'y':0,'width':1,'height':1}
    if not isinstance(crop,dict) or set(crop)!={'x','y','width','height'}:
        raise StudioError('Некорректная рамка видео.')
    if any(type(v) not in (float,int) or not math.isfinite(v) or not 0<=v<=1 for v in crop.values()):
        raise StudioError('Рамка задаётся долями кадра от 0 до 1.')
    x,y,w,h=(crop[k] for k in ('x','y','width','height'))
    if w<=0 or h<=0 or x+w>1.000001 or y+h>1.000001:
        raise StudioError('Рамка должна находиться внутри кадра.')
    pixels=[int(x*width)//2*2,int(y*height)//2*2,int(w*width)//2*2,int(h*height)//2*2]
    if min(pixels[2:])<2:raise StudioError('Рамка слишком мала: увеличьте её.')
    role=value.get('role','motion')
    if role not in ('motion','identity','camera','style','general'):raise StudioError('Неизвестная роль видео.')
    audio=value.get('include_audio',False)
    if type(audio) is not bool:raise StudioError('include_audio должен быть true/false.')
    strict_motion=value.get('strict_motion',False)
    if type(strict_motion) is not bool:raise StudioError('strict_motion должен быть true/false.')
    mp=value.get('strict_motion_mp',.5)
    if type(mp) not in (float,int) or not math.isfinite(mp) or not .3 <= mp <= 1 or abs(mp*10-round(mp*10))>1e-8:
        raise StudioError('Размер движения: от 0,3 до 1,0 Мп с шагом 0,1.')
    saved_range=value.get('long_motion_range')
    if saved_range is not None:
        if not isinstance(saved_range,dict) or set(saved_range)!={'start','end'}:
            raise StudioError('Некорректный сохранённый длинный участок.')
        a,b=saved_range['start'],saved_range['end']
        if any(type(v) not in (float,int) or not math.isfinite(v) for v in (a,b)) or not 0<=a<b<=duration+.05 or not 2<=b-a<=60.01:
            raise StudioError('Сохранённый длинный участок должен быть внутри исходника и длиться 2–60 секунд.')
    result={'start':start,'end':end,'crop':crop,'role':role,'include_audio':audio,'strict_motion':strict_motion,'strict_motion_mp':round(mp,1),'long_motion':long_motion,'pixels':pixels}
    if long_motion: result['long_motion_range']={'start':start,'end':end}
    elif saved_range: result['long_motion_range']=saved_range
    return result

def prepare_path(root, path, value):
    path=Path(path)
    if not path.is_file():raise StudioError('Исходное видео не найдено.',404)
    info=probe(path)
    video=next((s for s in info['streams'] if s.get('codec_type')=='video' and not s.get('disposition',{}).get('attached_pic')),None)
    if not video:raise StudioError('В файле нет видео.',415)
    width,height=int(video['width']),int(video['height'])
    rotation=next((float(s['rotation']) for s in video.get('side_data_list',[]) if 'rotation' in s),0)
    if abs(rotation)%180==90:width,height=height,width
    duration=float(info.get('format',{}).get('duration') or video.get('duration') or 0)
    auto_result=None
    if isinstance(value,dict) and value.get('crop')=='auto':
        import base64
        draft=options(dict(value,crop=None),duration,width,height)
        frames=[]
        for fraction in (0,.5,1):
            at=min(duration-.02,draft['start']+(draft['end']-draft['start'])*fraction)
            jpeg=run_media(['ffmpeg.exe','-v','error','-ss',at,'-i',path,'-frames:v','1','-vf','scale=960:-2','-f','image2pipe','-vcodec','mjpeg','pipe:1'],root=root)
            frames.append('data:image/jpeg;base64,'+base64.b64encode(jpeg).decode('ascii'))
        auto_result=autoframe(root,{'frames':frames})
        value=dict(value,crop=auto_result['crop'])
    spec=options(value,duration,width,height)
    if auto_result:spec['autoframe']=auto_result
    x,y,w,h=spec.pop('pixels')
    temp=Path(root)/'runtime/tmp';temp.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='video-reference-',dir=temp) as folder:
        output=Path(folder)/'reference.mp4'
        scale = ('scale=trunc(iw*min(1\\,sqrt(1000000/(iw*ih)))/2)*2:trunc(ih*min(1\\,sqrt(1000000/(iw*ih)))/2)*2'
                 if spec['strict_motion'] else 'scale=min(1024\\,iw):min(1024\\,ih):force_original_aspect_ratio=decrease:force_divisible_by=2')
        args=['ffmpeg.exe','-y','-v','error','-nostdin',*INPUT_OPTIONS,'-ss',spec['start'],'-i',path,'-t',spec['end']-spec['start'],'-map','0:v:0',
              '-vf',f'crop={w}:{h}:{x}:{y},{scale},setsar=1,fps=24',
              '-c:v','libx264','-crf','18','-pix_fmt','yuv420p']
        args+=['-map','0:a:0?','-c:a','aac','-b:a','192k'] if spec['include_audio'] else ['-an']
        run_media([*args,'-map_metadata','-1','-movflags','+faststart',output],root=root)
        if spec['strict_motion'] and not spec['long_motion']:
            from .strict_motion_analysis import observe, capability_key
            spec['motion_analysis'] = observe(output)
            spec['motion_analysis']['_capability_key'] = capability_key()
        content=output.read_bytes()
    return content,{**spec,'source_name':path.name,'source_duration':duration,'source_width':width,'source_height':height}

def prepare_bytes(root, content, filename, value):
    temp=Path(root)/'runtime/tmp';temp.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='video-upload-',dir=temp) as folder:
        source=Path(folder)/('source'+Path(filename).suffix.lower());source.write_bytes(content)
        result,metadata=prepare_path(root,source,value)
        metadata['source_name']=Path(filename).name
        return result,metadata


def autoframe(root, payload):
    import base64
    import json
    from .storage import read_json
    frames=payload.get('frames')
    if not isinstance(frames,list) or not 1<=len(frames)<=5:
        raise StudioError('Нужны 1–5 кадров выбранного отрезка.')
    temp=Path(root)/'runtime/tmp';temp.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='autoframe-',dir=temp) as folder:
        folder=Path(folder)
        for i,value in enumerate(frames):
            if not isinstance(value,str) or not value.startswith('data:image/jpeg;base64,') or len(value)>500000:
                raise StudioError('Некорректный кадр авторамки.')
            try:data=base64.b64decode(value.split(',',1)[1],validate=True)
            except ValueError:raise StudioError('Некорректный JPEG.')
            (folder/f'{i}.jpg').write_bytes(data)
        settings=read_json(Path(root)/'data/settings.json',{})
        python=(Path(root)/settings.get('python_path','../python_embeded/python.exe')).resolve()
        raw=run_media([python,'-B',Path(__file__).with_name('video_autoframe_worker.py'),root,folder],root=root,timeout=60)
        return json.loads(raw)
