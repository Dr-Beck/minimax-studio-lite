"""Explicit RIFE derivative of a bookend take; original video stays immutable."""
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

from .media_inputs import check_media_cancel, probe, run_media
from .storage import StudioError, atomic_json, contained, identifier, read_json


def _digest(path):
    result=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):result.update(block)
    return result.hexdigest()


def _video_hash(root,path,start,end,cancelled):
    output=run_media(['ffmpeg.exe','-v','error','-i',path,'-map','0:v:0','-vf',
        f'trim=start_frame={start}:end_frame={end},setpts=PTS-STARTPTS','-fps_mode','passthrough',
        '-threads','1','-c:v','rawvideo','-pix_fmt','yuv420p','-f','hash','-hash','sha256','-'],root=root,timeout=3600,cancelled=cancelled)
    return output.decode().strip()


def _audio_hashes(root,path,streams,cancelled):
    return [run_media(['ffmpeg.exe','-v','error','-i',path,'-map',f'0:a:{index}','-c:a','copy',
        '-f','hash','-hash','sha256','-'],root=root,timeout=3600,cancelled=cancelled).decode().strip()
        for index in range(streams)]


def _audio_timing(root,path,streams,cancelled):
    """Fingerprint packet PTS and duration, not just compressed bytes."""
    result=[]
    for index in range(streams):
        data=run_media(['ffprobe.exe','-v','error','-select_streams',f'a:{index}',
            '-show_entries','packet=pts_time,duration_time','-show_packets','-of','json',path],
            root=root,timeout=3600,cancelled=cancelled)
        try:
            packets=json.loads(data)['packets']
            times=[(p['pts_time'],p['duration_time']) for p in packets]
        except (ValueError,KeyError,TypeError) as exc:
            raise StudioError('Не удалось проверить тайминг аудиопакетов; исходник сохранён.',409) from exc
        result.append(hashlib.sha256(json.dumps(times,separators=(',',':')).encode()).hexdigest())
    return result


def finalize_available(service,job):
    """A failed attempt is recoverable only with a matching durable candidate."""
    if job.get('status') not in ('interrupted','failed','cancelled') or job.get('seam_side') not in ('intro','outro'):
        return False
    try:
        jid=identifier(job['id']);pid=identifier(job['project_id']);tid=identifier(job['source_take_id'])
        folder=service.store.project_dir(pid)/'exports'
        record=read_json(folder/('seam-'+jid+'.pending.json'),{})
        if not isinstance(record,dict):return False
        result=record.get('result',{})
        if (record.get('schema')!=1 or record.get('job_id')!=jid or record.get('project_id')!=pid or
                not isinstance(result,dict) or result.get('source_take_id')!=tid):return False
        target=folder/('seam-'+jid+'.mp4');partial=folder/('seam-'+jid+'-work')/'result.partial.mp4'
        return target.is_file() or partial.is_file()
    except (OSError,ValueError,TypeError,KeyError,StudioError):return False


def _run_worker(command,root,cancelled):
    env=os.environ.copy();env['CUDA_VISIBLE_DEVICES']='-1'
    env['TEMP']=env['TMP']=str(root/'runtime/tmp')
    Path(env['TEMP']).mkdir(parents=True,exist_ok=True)
    with subprocess.Popen(command,cwd=root,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,
                          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) as process:
        try:
            while True:
                check_media_cancel(cancelled)
                try:_,error=process.communicate(timeout=.2);break
                except subprocess.TimeoutExpired:continue
            check_media_cancel(cancelled)
            if process.returncode:
                raise StudioError('Не удалось выполнить CPU RIFE; исходный дубль сохранён.',409,diagnostic=error.decode(errors='replace')[-1000:])
        finally:
            if process.poll() is None:
                process.terminate()
                try:process.communicate(timeout=3)
                except subprocess.TimeoutExpired:process.kill();process.communicate()


def start(service,project_id,payload):
    frames=payload.get('frames')
    if frames is not None and (type(frames) is not int or frames<2):
        raise StudioError('Для перехода нужно не меньше двух кадров.')
    with service.store.lock:
        project=service.checked(project_id,payload)
        take_id=identifier(payload.get('take_id'))
        take=next((t for scene in project['scenes'] for t in scene['takes'] if t['id']==take_id and t.get('status')=='completed' and t.get('composite')),None)
        if not take:raise StudioError('Выберите готовое начало или конец видео.',409)
        meta=take['composite'];side=meta.get('generation_mode');generated=meta.get('generated_frames')
        if side not in ('intro','outro') or type(generated) is not int or generated<3:
            raise StudioError('В новой части недостаточно кадров для перехода.',409)
        if frames is None:frames=min(12,generated-1)
        if frames>=generated:
            raise StudioError(f'Выберите не больше {generated-1} кадров: один кадр новой части нужен как начало перехода.',409)
        from .rife import require
        model_name=require(service)
        settings=service.settings.get();root=service.store.root
        comfy=(root/settings['comfy_path']).resolve();python=(root/settings['python_path']).resolve()
        from .model_paths import resolve_model
        found=resolve_model(comfy,'frame_interpolation',model_name,studio_root=root)
        if not found or not python.is_file() or not (comfy/'comfy_extras/frame_interpolation_models/ifnet.py').is_file():
            raise StudioError('Для CPU RIFE выберите совместимый Python и ComfyUI в настройках.',409)
        return service.launch(project,'publish',lambda job:run(service,job),extra={
            'source_take_id':take_id,'seam_frames':frames,'seam_side':side,
            'seam_comfy':str(comfy),'seam_python':str(python),'seam_model':str(found[1]),
            'project_status_before':project['status'],'message':'Подготавливаем отдельный переход RIFE'})


def run(service,job):
    root=service.store.root;folder=service.store.project_dir(job['project_id']);tid=identifier(job['source_take_id'])
    source=contained(folder,f'takes/{tid}/composite.mp4');meta=read_json(contained(folder,f'takes/{tid}/composite.json'))
    side=job['seam_side'];count=job['seam_frames'];seam=meta['seam_frame'];total=meta['frames'];generated=meta['generated_frames']
    if side!=meta.get('generation_mode') or type(seam) is not int or type(total) is not int or type(generated) is not int:
        raise StudioError('Метаданные стыка повреждены; исходник сохранён.',409)
    if generated<=count or not (seam==generated if side=='intro' else total-seam==generated):
        raise StudioError('Параметры стыка изменились; исходник сохранён.',409)
    cancelled=lambda:service.closing.is_set() or service.cancel_events[job['id']].is_set()
    check_media_cancel(cancelled)
    source_hash=_digest(source);model=Path(job['seam_model']);model_hash=_digest(model)
    info=probe(source,cancelled=cancelled);video=next(s for s in info['streams'] if s.get('codec_type')=='video')
    if int(video.get('nb_frames') or 0)!=total or video.get('avg_frame_rate')!='24/1':
        raise StudioError('Кадры или частота результата изменились; исходник сохранён.',409)
    audio_streams=sum(s.get('codec_type')=='audio' for s in info['streams'])
    source_range=(seam,total) if side=='intro' else (0,seam)
    video_hash=_video_hash(root,source,*source_range,cancelled)
    audio_hashes=_audio_hashes(root,source,audio_streams,cancelled)
    audio_timing=_audio_timing(root,source,audio_streams,cancelled)
    exports=folder/'exports';exports.mkdir(exist_ok=True);work=exports/('seam-'+identifier(job['id'])+'-work');work.mkdir()
    target=exports/('seam-'+job['id']+'.mp4');partial=work/'result.partial.mp4'
    candidate_ready=False;completed=False
    try:
        if target.exists() or target.with_suffix('.json').exists():
            raise StudioError('Вариант с этим идентификатором уже существует; он сохранён.',409)
        first,last=(seam-count-1,seam) if side=='intro' else (seam-1,seam+count)
        for label,index in (('first',first),('last',last)):
            run_media(['ffmpeg.exe','-y','-v','error','-i',source,'-vf',f'select=eq(n\\,{index})',
                '-frames:v','1',work/(label+'.png')],root=root,timeout=300,cancelled=cancelled)
        job.update(stage='CPU RIFE',message='Строим отдельный вариант перехода');service.persist_job(job)
        _run_worker([job['seam_python'],'-B',str(Path(__file__).with_name('seam_rife_cpu.py')),
            '--comfy',job['seam_comfy'],'--weights',job['seam_model'],'--first',str(work/'first.png'),
            '--last',str(work/'last.png'),'--output',str(work/'frames'),'--frames',str(count),'--side',side],root,cancelled)
        start,end=(seam-count,seam) if side=='intro' else (seam,seam+count)
        graph=(f'[0:v]split=2[a][b];[a]trim=end_frame={start},setpts=PTS-STARTPTS[x];'
               f'[1:v]format=yuv420p,setpts=PTS-STARTPTS[y];[b]trim=start_frame={end},setpts=PTS-STARTPTS[z];'
               '[x][y][z]concat=n=3:v=1:a=0[v]')
        run_media(['ffmpeg.exe','-y','-v','error','-i',source,'-framerate','24','-i',work/'frames/%02d.png',
            '-filter_complex',graph,'-map','[v]','-map','0:a?','-c:v','libx264','-preset','fast','-crf','0',
            '-pix_fmt','yuv420p','-c:a','copy','-movflags','+faststart',partial],root=root,timeout=3600,cancelled=cancelled)
        after=probe(partial,cancelled=cancelled);out=next(s for s in after['streams'] if s.get('codec_type')=='video')
        if (int(out.get('nb_frames') or 0)!=total or out.get('avg_frame_rate')!='24/1' or
                (out.get('width'),out.get('height'))!=(video.get('width'),video.get('height')) or
                abs(float(out.get('duration') or 0)-total/24)>.001 or
                sum(s.get('codec_type')=='audio' for s in after['streams'])!=audio_streams or
                _video_hash(root,partial,*source_range,cancelled)!=video_hash or
                _audio_hashes(root,partial,audio_streams,cancelled)!=audio_hashes or
                _audio_timing(root,partial,audio_streams,cancelled)!=audio_timing or
                _digest(source)!=source_hash or _digest(model)!=model_hash):
            raise StudioError('Не совпали исходные кадры, звук или тайминг; новый вариант не опубликован.',409)
        check_media_cancel(cancelled)
        result={'url':f'/media/{job["project_id"]}/exports/{target.name}','source_take_id':tid,'side':side,
                'modified_generated_frames':count,'method':'rife-cpu-v1','model_sha256':model_hash,
                'source_sha256':source_hash,'output_sha256':_digest(partial),'source_video_sha256':video_hash,
                'audio_packet_sha256':audio_hashes,'audio_timing_sha256':audio_timing,'fps':24,'frames':total,'duration':total/24,
                'warning':'Переход заменяет часть новых кадров и может размазывать или искажать движение. Сравните варианты.'}
        candidate_ready=True
        pending=exports/('seam-'+job['id']+'.pending.json')
        atomic_json(pending,{'schema':1,'job_id':job['id'],'project_id':job['project_id'],'result':result,
                             'composite_metadata_sha256':_digest(folder/'takes'/tid/'composite.json')})
        job['seam_attempt']='ready';service.persist_job(job)
        partial.replace(target)
        atomic_json(target.with_suffix('.json'),result)
        with service.store.lock:
            job['seam_result']=result;service.persist_job(job)
            service.finish(job,'completed','Отдельный вариант стыка готов. Сравните с исходным дублем.')
        completed=True
        pending.unlink(missing_ok=True)
    finally:
        if completed or not candidate_ready:shutil.rmtree(work,ignore_errors=True)


def finalize(service,job_id):
    """Publish a verified pre-existing candidate without executing RIFE again."""
    job_id=identifier(job_id)
    with service.store.lock:
        job=service.jobs.get(job_id)
        if not job or not job.get('owned') or job.get('seam_side') not in ('intro','outro'):
            raise StudioError('Задание сглаживания не найдено.',404)
        if job.get('status') in ('queued','running','cancelling'):
            raise StudioError('Задание ещё работает; дождитесь завершения.',409)
        pid=identifier(job['project_id']);tid=identifier(job['source_take_id'])
        folder=service.store.project_dir(pid);exports=folder/'exports'
        pending=exports/('seam-'+job_id+'.pending.json');target=exports/('seam-'+job_id+'.mp4')
        work=exports/('seam-'+job_id+'-work');partial=work/'result.partial.mp4'
        if job.get('status')=='completed' and isinstance(job.get('seam_result'),dict):
            saved=job['seam_result']
            if target.is_file() and _digest(target)==saved.get('output_sha256'):
                return {'job_id':job_id,'status':'completed','seam_result':saved}
        record=read_json(pending,{})
        if record.get('schema')!=1 or record.get('job_id')!=job_id or record.get('project_id')!=pid or not isinstance(record.get('result'),dict):
            raise StudioError('Готовая сборка ещё не найдена. Исходный дубль сохранён.',409)
        result=record['result'];expected_url=f'/media/{pid}/exports/{target.name}'
        if (result.get('url')!=expected_url or result.get('source_take_id')!=tid or
                result.get('side')!=job['seam_side'] or result.get('modified_generated_frames')!=job.get('seam_frames')):
            raise StudioError('Сведения о сборке не совпадают с заданием. Файлы сохранены.',409)
    source=contained(folder,f'takes/{tid}/composite.mp4');metadata=contained(folder,f'takes/{tid}/composite.json')
    candidate=target if target.is_file() else partial
    if not candidate.is_file():raise StudioError('Готовый файл не найден. Исходный дубль сохранён.',409)
    meta=read_json(metadata,{});side=job['seam_side'];seam=meta.get('seam_frame');total=meta.get('frames')
    if type(seam) is not int or type(total) is not int or total!=result.get('frames') or meta.get('generation_mode')!=side:
        raise StudioError('Исходный стык изменился. Файлы сохранены.',409)
    region=(seam,total) if side=='intro' else (0,seam)
    if (_digest(metadata)!=record.get('composite_metadata_sha256') or _digest(source)!=result.get('source_sha256') or
            _digest(candidate)!=result.get('output_sha256')):
        raise StudioError('Исходник или готовый файл изменился. Файлы сохранены.',409)
    info=probe(candidate);video=next((s for s in info['streams'] if s.get('codec_type')=='video'),{})
    streams=sum(s.get('codec_type')=='audio' for s in info['streams'])
    hashes=result.get('audio_packet_sha256');times=result.get('audio_timing_sha256')
    if (not isinstance(hashes,list) or not isinstance(times,list) or streams!=len(hashes) or len(times)!=streams or
            int(video.get('nb_frames') or 0)!=total or video.get('avg_frame_rate')!='24/1' or
            abs(float(video.get('duration') or 0)-total/24)>.001 or
            _video_hash(service.store.root,candidate,*region,None)!=result.get('source_video_sha256') or
            _audio_hashes(service.store.root,candidate,streams,None)!=hashes or
            _audio_timing(service.store.root,candidate,streams,None)!=times):
        raise StudioError('Готовый файл не прошёл проверку кадров или звука. Файлы сохранены.',409)
    with service.store.lock:
        if service.jobs.get(job_id) is not job or job.get('status') in ('queued','running','cancelling'):
            raise StudioError('Состояние задания изменилось. Повторите проверку.',409)
        if not target.exists():partial.replace(target)
        atomic_json(target.with_suffix('.json'),result)
        job['seam_result']=result;service.persist_job(job)
        service.finish(job,'completed','Готовый вариант стыка восстановлен без повторного RIFE.')
        pending.unlink(missing_ok=True)
    shutil.rmtree(work,ignore_errors=True)
    return {'job_id':job_id,'status':'completed','seam_result':result}
