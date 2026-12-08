"""Scene-scoped, reversible library of saved motion tracks."""
import copy
import math
import os
import tempfile
import zipfile
import re
import shutil
from pathlib import Path

from ..storage import Store, StudioError, atomic_json, available_folder, contained, identifier, now, read_json, uid


def _text(value):
    return ' '.join(value.split()).strip() if isinstance(value,str) else ''


def _generic(value):
    return not value or bool(re.fullmatch(r'(?:Движение|Новый проект|Новый фильм|Сцена\s+\d+)(?:\s*[·-]\s*\d+)?',value,re.I))


def _short(value):
    text=_text(value)
    if len(text)<=76:return text
    shortened=text[:73].rsplit(' ',1)[0]
    return (shortened if len(shortened)>=20 else text[:73]).rstrip(' ,;:.-')+'…'


def card(project,scene,motion):
    from ..motion_workspace import _current, _mode
    current=_current(motion)
    if not isinstance(current,dict):current={}
    mode=_mode(current)
    story=motion.get('story') if mode=='free' and isinstance(motion.get('story'),dict) else {}
    draft=motion.get('story_draft') if mode=='free' and isinstance(motion.get('story_draft'),dict) else {}
    brief=_text(story.get('brief')) or _text(draft.get('brief')) or _text(current.get('source_text'))
    actions=[]
    for item in story.get('actions',[]) if isinstance(story.get('actions',[]),list) else []:
        value=_text(item.get('description')) if isinstance(item,dict) else ''
        if value:actions.append(value)
    # Older free tracks may only have source text or authored Russian segments.
    if not actions and brief:actions=[brief]
    if not actions:
        for part in current.get('segments',[]) if isinstance(current.get('segments',[]),list) else []:
            value=_text(part.get('text')) if isinstance(part,dict) else ''
            if value and re.search('[А-Яа-яЁё]',value):actions.append(value)
    scene_description=_text(scene.get('description'))
    if mode=='phone':actions=['Заставка с телефоном']
    elif not actions and scene_description:actions=[scene_description]
    has_material=bool(brief or actions or current.get('segments') or motion.get('render') or motion.get('previous_render') or mode=='phone')
    named=_text(motion.get('title')) or _text(motion.get('name'))
    project_title=_text(project.get('title'))
    scene_title=_text(scene.get('title'))
    if named:title=named
    elif len(project.get('scenes',[]))>1 and not _generic(project_title) and not project.get('auto_title'):
        suffix=scene_title if not _generic(scene_title) else (_short(brief) or _short(actions[0]) if actions else scene_title)
        title=project_title+' · '+(suffix or 'Сцена '+str(scene.get('index',0)+1))
    elif not _generic(project_title) and not project.get('auto_title'):title=project_title
    elif not _generic(scene_title):title=scene_title
    elif brief:title=_short(brief)
    elif actions:title=_short(actions[0])
    elif mode=='phone':title='Заставка с телефоном'
    elif has_material:title='Движение без описания'
    else:title='Пустой черновик'
    duration=(motion.get('import') or {}).get('duration_seconds') or (story.get('duration') if story else draft.get('duration'))
    if type(duration) not in (int,float) or not math.isfinite(duration) or duration<=0:
        parts=current.get('segments',[])
        lengths=[x.get('duration') for x in parts if isinstance(x,dict)] if isinstance(parts,list) else []
        duration=sum(lengths) if lengths and len(lengths)==len(parts) and all(type(x) in (int,float) and math.isfinite(x) and x>0 for x in lengths) else None
    return {'title':title, 'actions':actions, 'duration':duration, 'empty':not has_material,
            'created_at':project.get('created_at'), 'revision':project['revision'], 'trashed_at':motion.get('library_trashed_at')}


def preview_state(store,project,scene,motion):
    from ..motion_workspace import _current, _mode
    mode=_mode(_current(motion));render=motion.get('render') or {}
    valid=isinstance(render,dict) and render.get('status')=='completed' and isinstance(render.get('main'),str)
    if valid and mode=='free' and motion.get('story'):
        status=motion.get('story_status') or {};gen=motion.get('generation') or {}
        valid=(status.get('status')=='completed' or
               status.get('status')=='generating' and status.get('generation_token')==gen.get('token') and gen.get('status')=='completed')
    if valid:
        try:
            project_dir=store.project_dir(project['id'])
            path=contained(project_dir,render['main'])
            root=contained(project_dir,Path('motion')/identifier(scene['id']))
            valid=path.is_relative_to(root) and path.is_file()
        except (StudioError,OSError,TypeError,ValueError):valid=False
    return {'preview_available':bool(valid),
            'preview_note':'' if valid else ('Заставка ещё не рассчитана' if mode=='phone' else 'Макет ещё не рассчитан')}


def set_trashed(service,pid,data,trashed):
    from ..motion_workspace import _checked, _scene_running
    with service.store.lock:
        project,scene=_checked(service.store,pid,data)
        motion=scene.get('motion')
        if not isinstance(motion,dict) or not motion:
            raise StudioError('Сохранённое движение не найдено.',404)
        if (pid,scene['id']) in _scene_running(service) or (motion.get('story_status',{}).get('status') in ('planning','planning_edit') and motion.get('story_status',{}).get('token') in getattr(service,'_motion_story_tokens',set())):
            raise StudioError('Дождитесь завершения подготовки движения или остановите её.',409)
        if bool(motion.get('library_trashed_at'))!=trashed:
            if trashed:motion['library_trashed_at']=now()
            else:motion.pop('library_trashed_at',None)
            project=service.store.save(project,'motion_library_trash' if trashed else 'motion_library_restore')
        return {'project_id':pid,'scene_index':data.get('scene_index',0),'revision':project['revision'],'trashed':trashed}


def _valid_skeleton(path):
    """Verify the arrays consumed by generic_pose_worker once, during copying."""
    if path is None:
        return False
    try:
        import numpy as np
        with np.load(path,allow_pickle=False) as data:
            joints=data['posed_joints']
            rotations=data['global_rot_mats']
            fps=float(data['fps']) if 'fps' in data else 30.0
            return (joints.ndim==3 and joints.shape[0]>0 and joints.shape[1:]==(77,3)
                    and rotations.shape==(len(joints),77,3,3) and math.isfinite(fps) and fps>0
                    and np.issubdtype(joints.dtype,np.floating) and np.issubdtype(rotations.dtype,np.floating)
                    and np.isfinite(joints).all() and np.isfinite(rotations).all())
    except (ImportError,OSError,ValueError,KeyError,TypeError,EOFError,OverflowError,zipfile.BadZipFile):
        return False


def _copy_preview(service, source_project, source_scene, source_motion, target_project, target_scene, scene, target_dir, preview_allowed=True):
    """Copy only the current, complete neutral preview and its compatible skeleton."""
    from ..motion_workspace import view, _mode
    render=source_motion.get('render')
    if not isinstance(render,dict) or render.get('status')!='completed' or not render.get('main'):
        return None,False,'Актуального макета нет. Пересчитайте движение.'
    if not preview_allowed:
        return None,False,'Сохранённый макет относится к предыдущей версии. Пересчитайте движение.'
    source_dir=service.store.project_dir(source_project['id']).resolve()
    scene_root=contained(source_dir,Path('motion')/identifier(source_scene['id']))
    fields=('main','side','main_still','side_still','camera_samples','pose_samples')
    patterns={'main':r'main-[a-f0-9]{12}\.mp4','side':r'side-[a-f0-9]{12}\.mp4',
              'main_still':r'main(?:-still)?-[a-f0-9]{12}\.png','side_still':r'side(?:-still)?-[a-f0-9]{12}\.png',
              'camera_samples':r'camera(?:-samples)?-[a-f0-9]{12}\.json',
              'pose_samples':r'pose(?:-samples)?-[a-f0-9]{12}\.json'}
    def checked(value,pattern):
        if not isinstance(value,str) or not value:return None
        relative=Path(value)
        if relative.is_absolute() or '..' in relative.parts or not re.fullmatch(pattern,relative.name):return None
        candidate=contained(source_dir,relative)
        if not candidate.is_relative_to(scene_root) or not candidate.is_file():return None
        # Never follow a link or junction inside the source motion tree.
        node=source_dir
        for part in relative.parts:
            node=node/part
            if node.is_symlink() or getattr(node,'is_junction',lambda:False)():return None
        return candidate
    files={}
    try:
        missing=[]
        for key in fields:
            value=render.get(key)
            if not value:continue
            path=checked(value,patterns[key])
            if not path:
                if key=='main':return None,False,'Основное видео макета недоступно. Пересчитайте движение.'
                missing.append(key)
                continue
            files[key]=path
        if 'main' not in files:return None,False,'Основное видео макета не найдено. Пересчитайте движение.'
        skeleton=None
        if _mode(scene)=='free' and source_motion.get('motion_segments')==scene.get('segments'):
            skeleton=checked(source_motion.get('motion_path') or render.get('motion_path'),r'motion_00(?:_steps_adjusted_[a-f0-9]{12})?\.npz')
            if not _valid_skeleton(skeleton):skeleton=None
        token=uid()
        output=contained(target_dir,Path('motion')/identifier(target_scene['id'])/token)
        output.mkdir(parents=True,exist_ok=False)
        written=[]
        try:
            copied={'status':'completed','token':token}
            for key,path in files.items():
                dest=output/path.name;shutil.copyfile(path,dest);written.append(dest)
                copied[key]=str(dest.relative_to(target_dir))
            if skeleton:
                dest=output/skeleton.name;shutil.copyfile(skeleton,dest);written.append(dest)
                copied['motion_path']=str(dest.relative_to(target_dir))
            atomic_json(output/'.studio-motion-owned.json',{'project_id':target_project['id'],'scene_id':target_scene['id'],'token':token,'files':[x.name for x in written]})
            notice=('Макет и скелет движения скопированы.' if skeleton else
                'Макет скопирован. Для изменения движения потребуется новый расчёт.' if _mode(scene)=='free' else
                'Макет скопирован. Повторный расчёт использует подключённый шаблон телефона.')
            if missing:notice+=' Некоторые дополнительные ракурсы или данные отсутствуют; при необходимости пересчитайте макет.'
            return copied,bool(skeleton),notice
        except Exception:
            for dest in written:dest.unlink(missing_ok=True)
            if output.is_dir() and not any(output.iterdir()):output.rmdir()
            raise
    except (OSError,StudioError,ValueError,TypeError):
        return None,False,'Не удалось безопасно скопировать макет. Дорожка сохранена; пересчитайте движение.'


def _source_snapshot(service,pid,data):
    from ..motion_workspace import _checked, _current, _validate, _mode, view
    project,source=_checked(service.store,pid,data)
    motion=source.get('motion')
    if not isinstance(motion,dict) or not motion or motion.get('library_trashed_at'):
        raise StudioError('Движение не найдено в библиотеке. Восстановите его из корзины.',404)
    scene=_validate(copy.deepcopy(_current(motion)))
    identifier(source['id'])
    mode=_mode(scene)
    preview_allowed=(mode!='free' or not motion.get('story') or
                     view(service,pid,data.get('scene_index',0)).get('story_status',{}).get('status')=='completed')
    keys=('render','motion_path','motion_segments','import')
    saved={key:copy.deepcopy(motion[key]) for key in keys if key in motion}
    if mode=='free':
        for key in ('story','story_draft'):
            if isinstance(motion.get(key),dict):saved[key]=copy.deepcopy(motion[key])
    duration=source.get('duration')
    if type(duration) not in (int,float) or not 2<=duration<=15:
        duration=project.get('scene_duration',8)
    if type(duration) not in (int,float) or not 2<=duration<=15:duration=8
    return {'source_scene':{'id':source['id'],'index':data.get('scene_index',0)},
            'scene':scene,'motion':saved,'title':card(project,source,motion)['title'],
            'scene_duration':duration,'aspect_ratio':project.get('aspect_ratio','16:9'), 'resolution_mp':project.get('resolution_mp',.6), 'motion_exact_aspect':project.get('motion_exact_aspect'),
            'preview_allowed':preview_allowed}


def _recovered_result(service,receipt):
    target_id=receipt['target_id']
    try:target=service.store.get(target_id)
    except StudioError as exc:
        if exc.status==404:return None
        raise
    result=target.get('motion_library_copy_result')
    if not isinstance(result,dict) or result.get('project_id')!=target_id:
        raise StudioError('Копия найдена, но её данные не подтверждены. Проверьте библиотеку.',409)
    return result


def duplicate(service,pid,data):
    from ..motion_workspace import _mode
    from ..author_context import request_id as request_context
    request=identifier(data.get('request_id') or request_context.get() or '')
    identity={'project_id':pid,'scene_index':data.get('scene_index',0),'revision':data.get('revision')}
    receipt_path=service.store.data/'private'/'motion-library'/'requests'/(request+'.json')
    with service.store.lock:
        receipt=read_json(receipt_path)
        if receipt:
            if receipt.get('identity')!=identity:
                raise StudioError('Этот номер запроса уже использован для другой дорожки.',409)
            if receipt.get('result'):return receipt['result']
            result=_recovered_result(service,receipt)
            if result:
                atomic_json(receipt_path,{'identity':identity,'state':'completed','result':result})
                return result
        else:
            snapshot=_source_snapshot(service,pid,data)
            target=service.store.prepare_create({'title':snapshot['title'][:108]+' · копия',
                'scene_count':1,'scene_duration':snapshot['scene_duration'],'aspect_ratio':snapshot['aspect_ratio'],'resolution_mp':snapshot.get('resolution_mp',.6)})
            if snapshot.get('motion_exact_aspect'): target['motion_exact_aspect'] = snapshot['motion_exact_aspect']
            receipt={'identity':identity,'state':'starting','target_id':target['id'],
                     'target_project':target,'snapshot':snapshot}
            atomic_json(receipt_path,receipt)
        snapshot=receipt['snapshot'];scene=copy.deepcopy(snapshot['scene']);motion=snapshot['motion']
        target=copy.deepcopy(receipt['target_project'])
        target['title']=service.store.unique_title(snapshot['title'][:108]+' · копия')
        copy_state={'scene':scene}
        if isinstance(motion.get('story'),dict):
            copy_state['story']=copy.deepcopy(motion['story'])
            copy_state['story_status']={'status':'edited','message':'Дорожка скопирована. Пересчитайте макет.'}
        if isinstance(motion.get('story_draft'),dict):copy_state['story_draft']=copy.deepcopy(motion['story_draft'])
        staging=service.store.data/'private'/'motion-library'/'staging'
        staging.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='copy-',dir=staging) as temporary:
            stage_store=Store(Path(temporary))
            target=stage_store.save(target,'create')
            target_scene=target['scenes'][0]
            stage=stage_store.project_dir(target['id'])
            preview,skeleton,notice=_copy_preview(service,{'id':pid},snapshot['source_scene'],motion,
                                                  target,target_scene,scene,stage,snapshot['preview_allowed'])
            if preview:
                copy_state['render']=preview
                copy_state['generation']={'status':'completed','phase':'completed','token':preview['token']}
                if skeleton:
                    copy_state['motion_path']=preview['motion_path']
                    copy_state['motion_segments']=copy.deepcopy(scene.get('segments',[]))
                if 'story' in copy_state:
                    copy_state['story_status']={'status':'generating','generation_token':preview['token']}
            imported = motion.get('import')
            if isinstance(imported, dict):
                # Preserve both source and normalized movement even when preview is stale.
                source_dir = service.store.project_dir(pid).resolve()
                imported_files = []
                for key in ('source_path',):
                    value = imported.get(key)
                    if not isinstance(value, str): continue
                    path = contained(source_dir, value)
                    if path.is_file() and not path.is_symlink(): imported_files.append((key, path))
                value = motion.get('motion_path')
                if isinstance(value, str):
                    path = contained(source_dir, value)
                    if path.is_file() and not path.is_symlink(): imported_files.append(('motion_path', path))
                if len(imported_files) != 2:
                    raise StudioError('Исходник или нормализованное движение не найдены; копия не создана.', 409)
                token = uid()
                folder = contained(stage, Path('motion') / identifier(target_scene['id']) / token)
                folder.mkdir(parents=True, exist_ok=False)
                copied_import = copy.deepcopy(imported)
                for key, path in imported_files:
                    dest = folder / path.name
                    shutil.copyfile(path, dest)
                    relative = str(dest.relative_to(stage))
                    if key == 'motion_path': copy_state['motion_path'] = relative
                    else: copied_import[key] = relative
                copy_state['import'] = copied_import
                copy_state['motion_segments'] = copy.deepcopy(scene.get('segments', []))
                atomic_json(folder / '.studio-motion-owned.json', {'project_id': target['id'], 'scene_id': target_scene['id'], 'token': token, 'files': [p.name for p in folder.iterdir()]})
            target_scene['motion']=copy_state
            result={'project_id':target['id'],'scene_index':0,'revision':target['revision']+1,
                    'preview_copied':bool(preview),'skeleton_copied':skeleton,'notice':notice,'mode':_mode(scene)}
            target['motion_library_copy_result']=result
            stage_store.validate_project(target)
            target=stage_store.save(target,'motion_library_duplicate')
            service.store.named_projects.mkdir(parents=True,exist_ok=True)
            destination=available_folder(service.store.named_projects,target['title'])
            os.replace(stage,destination)
        atomic_json(receipt_path,{'identity':identity,'state':'completed','result':result})
        return result
