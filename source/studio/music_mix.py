"""Mix an existing local music file over a video without replacing its source."""
import copy
import math
import os
from pathlib import Path
from .media_inputs import probe, run_media
from .screen_composite import _info, _intro
from .storage import StudioError, now, uid


def save(service, pid, payload):
    with service.store.lock:
        project = service.checked(pid, payload)
        if project.get('trashed_at'):
            raise StudioError('Сначала восстановите проект из корзины.', 409)
        if project.get('active_job_id') and service.jobs.get(project['active_job_id'], {}).get('status') in ('queued','running','cancelling'):
            raise StudioError('Дождитесь текущей операции проекта.', 409)
        config = payload.get('config')
        if not isinstance(config, dict) or set(config)-{'take_id','music_path','start','music_gain','original_gain','fade_in','fade_out'}:
            raise StudioError('Укажите настройки музыки.')
        path = config.get('music_path')
        if not isinstance(path, str) or not Path(path).is_absolute():
            raise StudioError('Укажите полный путь к аудиофайлу.')
        path = Path(path)
        try: stat = path.stat()
        except OSError: raise StudioError('Аудиофайл недоступен.', 404) from None
        metadata = probe(path)
        if not any(x.get('codec_type') == 'audio' for x in metadata['streams']):
            raise StudioError('В выбранном файле нет аудиодорожки.')
        try: music_duration = float(metadata['format']['duration'])
        except (KeyError, ValueError, TypeError): raise StudioError('Не удалось определить длительность музыки.') from None
        values = {key: config.get(key, default) for key,default in (('start',0),('music_gain',.25),('original_gain',1),('fade_in',0),('fade_out',0))}
        if any(type(v) not in (float,int) or not math.isfinite(v) or v < 0 for v in values.values()):
            raise StudioError('Время и громкость должны быть неотрицательными числами.')
        source = _info(_intro(service, project, config.get('take_id')))
        if values['start'] >= source['duration']:
            raise StudioError('Начало музыки должно быть внутри видео.')
        state = {'config': {**copy.deepcopy(config), **values}, 'source': source,
                 'music': {'path':str(path.resolve()),'size':stat.st_size,'mtime_ns':stat.st_mtime_ns,'duration':music_duration},
                 'output_duration':source['duration'], 'encoding':'видеопоток без перекодирования, смешанный звук AAC'}
        project['music_mix'] = state
        service.store.save(project, 'music_mix_settings')
        return {'revision':project['revision'], **copy.deepcopy(state), 'outputs':copy.deepcopy(project.get('music_mix_outputs', []))}


def start(service, pid, payload):
    with service.store.lock:
        project = service.checked(pid, payload)
        if not project.get('music_mix'): raise StudioError('Сначала сохраните настройки музыки.')
        if project.get('active_job_id') and service.jobs.get(project['active_job_id'], {}).get('status') in ('queued','running','cancelling'):
            raise StudioError('Дождитесь текущей операции проекта.', 409)
        return service.launch(project, 'prepare', lambda job: worker(service, job), extra={
            'music_mix': copy.deepcopy(project['music_mix']), 'project_status_before': project['status'], 'preserve_completed_take':True})


def worker(service, job):
    state=job['music_mix']; config=state['config']; source=state['source']; music=state['music']
    cancelled=lambda:service.closing.is_set() or service.cancel_events[job['id']].is_set()
    for item in (source,music):
        try: stat=Path(item['path']).stat()
        except OSError: raise StudioError('Исходный файл недоступен.',409) from None
        if (stat.st_size,stat.st_mtime_ns)!=(item['size'],item['mtime_ns']):
            raise StudioError('Исходный файл изменился; сохраните настройки заново.',409)
    length=min(music['duration'],source['duration']-config['start'])
    fade_in=min(config['fade_in'],length); fade_out=min(config['fade_out'],length)
    music_filter=f"[1:a:0]asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,atrim=duration={length},volume={config['music_gain']}"
    if fade_in: music_filter+=f',afade=t=in:st=0:d={fade_in}'
    if fade_out: music_filter+=f',afade=t=out:st={length-fade_out}:d={fade_out}'
    music_filter+=f",adelay={round(config['start']*48000)}S:all=1,apad=whole_dur={source['duration']}[music]"
    if source['audio']:
        offset=source.get('audio_offset',0)
        trim=f'atrim=start={-offset},' if offset<0 else ''
        delay=round(max(0,offset)*48000)
        graph=(f"[0:a:0]{trim}asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,volume={config['original_gain']},adelay={delay}S:all=1,apad=whole_dur={source['duration']}[original];"
               +music_filter+';[original][music]amix=inputs=2:duration=first:normalize=0[out]')
    else: graph=music_filter+';[music]anull[out]'
    result_id=uid();folder=service.store.project_dir(job['project_id'])/'exports';folder.mkdir(parents=True,exist_ok=True)
    partial=folder/(result_id+'.partial.mp4');target=folder/(result_id+'.mp4')
    try:
        job.update(stage='Наложение музыки',message='Сохраняем исходное видео и сводим звуковые дорожки.',progress=None);service.persist_job(job)
        args=['ffmpeg.exe','-y','-v','error','-i',source['path'],'-i',music['path'],'-filter_complex',graph,
                   '-map','0:v:0','-map','[out]']
        if source['audio']:
            args += ['-map','0:a?','-map','-0:a:0?']
        run_media(args + ['-t',source['duration'],'-c:v','copy','-c:a','copy','-c:a:0','aac','-b:a:0','192k',
                   '-movflags','+faststart',partial],root=service.store.root,timeout=max(1800,source['duration']*5),cancelled=cancelled)
        if cancelled():
            from .media_inputs import MediaCancelled
            raise MediaCancelled()
        os.replace(partial,target)
        result={'id':result_id,'created_at':now(),'url':f'/media/{job["project_id"]}/exports/{result_id}.mp4','settings':state}
        with service.store.lock:
            project=service.store.get(job['project_id']);project.setdefault('music_mix_outputs',[]).append(result)
            project['status']=job['project_status_before'];service.store.save(project,'music_mix_ready')
        service.finish(job,'completed','Видео с музыкой готово. Исходник сохранён.')
    finally: partial.unlink(missing_ok=True)
