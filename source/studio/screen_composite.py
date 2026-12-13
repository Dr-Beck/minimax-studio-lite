"""Persistent screen-composite settings and cancellable project job."""
import copy
import os
from pathlib import Path
from fractions import Fraction
import math

from .media_inputs import probe
from .screen_render import filtergraph, render
from .storage import StudioError, now, uid


def _intro(service, project, take_id):
    if take_id:
        from .take_postprocess import selected
        _, _, take, folder = selected(service, project['id'], take_id)
        names = ('full-video.mp4', 'composite.mp4', 'video.mp4')
        path = next((folder / name for name in names if (folder / name).is_file()), None)
        if path is None:
            raise StudioError('Файл выбранного дубля не найден.', 404)
        return path
    if project.get('workspace') != 'clip_edit':
        raise StudioError('Выберите готовый дубль или откройте заставку в редакторе.')
    from .clip_edit import source_path
    return source_path(service.store, project)


def _info(path):
    try:
        stat = path.stat()
    except OSError:
        raise StudioError('Видеофайл недоступен: ' + path.name, 404) from None
    metadata = probe(path)
    video = next((x for x in metadata['streams'] if x.get('codec_type') == 'video'), None)
    if not video:
        raise StudioError('В файле нет видеодорожки: ' + path.name)
    try:
        duration = float(metadata['format']['duration'])
    except (KeyError, ValueError, TypeError):
        raise StudioError('Не удалось определить длительность: ' + path.name) from None
    audio = next((x for x in metadata['streams'] if x.get('codec_type') == 'audio'), None)
    def stream_start(stream):
        try: return float(stream.get('start_time', 0))
        except (ValueError, TypeError): return 0.0
    offset = stream_start(audio) - stream_start(video) if audio else 0
    return {'path': str(path.resolve()), 'size': stat.st_size, 'mtime_ns': stat.st_mtime_ns,
            'duration': duration, 'width': video['width'], 'height': video['height'],
            'fps': video.get('avg_frame_rate'),
            'audio': bool(audio), 'audio_offset': offset}


def inspect_program(payload):
    path = payload.get('path')
    if not isinstance(path, str) or not Path(path).is_absolute():
        raise StudioError('Укажите полный путь к видео эфира.')
    return _info(Path(path))


def save(service, pid, payload):
    """Save editable settings without copying either source or starting work."""
    with service.store.lock:
        project = service.checked(pid, payload)
        if project.get('trashed_at'):
            raise StudioError('Сначала восстановите проект из корзины.', 409)
        if project.get('active_job_id') and service.jobs.get(project['active_job_id'], {}).get('status') in ('queued', 'running', 'cancelling'):
            raise StudioError('Дождитесь текущей операции проекта.', 409)
        config = payload.get('config')
        if not isinstance(config, dict):
            raise StudioError('Укажите настройки вставки экрана.')
        allowed = {'take_id', 'program_path', 'play', 'screen', 'occlusion', 'occlusion_start', 'occlusion_end', 'width', 'height', 'fps', 'intro_gain', 'program_gain'}
        if set(config) - allowed:
            raise StudioError('Неизвестные настройки вставки экрана.')
        path = config.get('program_path')
        if not isinstance(path, str) or not Path(path).is_absolute():
            raise StudioError('Укажите полный путь к видео эфира.')
        intro = _info(_intro(service, project, config.get('take_id')))
        program = _info(Path(path))
        options = {key: config[key] for key in ('play', 'screen', 'width', 'height', 'fps') if key in config}
        options.update({key: config[key] for key in ('occlusion', 'occlusion_start', 'occlusion_end', 'intro_gain', 'program_gain') if key in config})
        if not all(key in options for key in ('play', 'screen', 'width', 'height', 'fps')):
            raise StudioError('Укажите Play, ключевые кадры, размер и частоту результата.')
        options.update(intro_duration=intro['duration'], program_duration=program['duration'], intro_width=intro['width'], intro_height=intro['height'],
                       intro_audio=intro['audio'], program_audio=program['audio'],
                       intro_audio_offset=intro['audio_offset'], program_audio_offset=program['audio_offset'])
        _, duration, _ = filtergraph(**options)
        project['screen_composite'] = {'config': copy.deepcopy(config), 'intro': intro, 'program': program,
                                       'output_duration': duration, 'encoding': 'H.264/AAC; полный пересчёт видео',
                                       'temporary_mask_bytes': math.ceil((intro['duration']-config['play'])*float(Fraction(config['fps'])))*config['width']*config['height']}
        service.store.save(project, 'screen_composite_settings')
        return {'revision': project['revision'], **copy.deepcopy(project['screen_composite']),
                'outputs': copy.deepcopy(project.get('screen_composite_outputs', []))}


def start(service, pid, payload):
    with service.store.lock:
        project = service.checked(pid, payload)
        state = project.get('screen_composite')
        if not state:
            raise StudioError('Сначала сохраните настройки вставки экрана.')
        if project.get('active_job_id') and service.jobs.get(project['active_job_id'], {}).get('status') in ('queued', 'running', 'cancelling'):
            raise StudioError('Дождитесь текущей операции проекта.', 409)
        return service.launch(project, 'prepare', lambda job: worker(service, job), extra={
            'screen_composite': copy.deepcopy(state), 'project_status_before': project['status'],
            'preserve_completed_take': True})


def worker(service, job):
    state = job['screen_composite']
    config, intro, program = state['config'], state['intro'], state['program']
    cancelled = lambda: service.closing.is_set() or service.cancel_events[job['id']].is_set()
    for source in (intro, program):
        try:
            stat = Path(source['path']).stat()
        except OSError:
            raise StudioError('Исходное видео недоступно.', 409) from None
        if (stat.st_size, stat.st_mtime_ns) != (source['size'], source['mtime_ns']):
            raise StudioError('Исходное видео изменилось; сохраните настройки заново.', 409)
    result_id = uid()
    folder = service.store.project_dir(job['project_id']) / 'exports'
    folder.mkdir(parents=True, exist_ok=True)
    partial = folder / (result_id + '.partial.mp4')
    target = folder / (result_id + '.mp4')
    screen_input = folder / (result_id + '.screen.partial.mp4')
    options = {key: config[key] for key in ('play', 'screen', 'width', 'height', 'fps')}
    options.update({key: config[key] for key in ('occlusion', 'occlusion_start', 'occlusion_end', 'intro_gain', 'program_gain') if key in config})
    options.update(intro_duration=intro['duration'], program_duration=program['duration'], intro_width=intro['width'], intro_height=intro['height'],
                   intro_audio=intro['audio'], program_audio=program['audio'],
                   intro_audio_offset=intro.get('audio_offset',0), program_audio_offset=program.get('audio_offset',0))
    try:
        job.update(stage='Монтаж экрана', message='Собираем видео целиком; длинный эфир может обрабатываться долго.', progress=None)
        service.persist_job(job)
        from .media_inputs import run_media, MediaCancelled
        from .auto_color import correct_video
        duration=min(program['duration'], intro['duration']-config['play'])
        try:
            try:
                run_media(['ffmpeg.exe','-y','-v','error','-i',program['path'],'-t',str(duration),'-map','0:v:0','-an',
                           '-c:v','copy',screen_input],root=service.store.root,timeout=max(300,duration*20),cancelled=cancelled)
            except MediaCancelled:
                raise
            except StudioError:
                # Some codecs cannot be remuxed into MP4; only the short screen
                # interval is losslessly converted for analysis in that case.
                run_media(['ffmpeg.exe','-y','-v','error','-i',program['path'],'-t',str(duration),'-an',
                           '-c:v','libx264','-preset','fast','-crf','0','-fps_mode','passthrough',screen_input],
                          root=service.store.root,timeout=max(300,duration*20),cancelled=cancelled)
            color = correct_video(screen_input, reference=intro['path'], cancelled=cancelled)
        except MediaCancelled:
            raise
        except Exception as exc:
            color = {'status':'failed','reason':str(exc)}
        receipt = render(service.store.root, intro['path'], program['path'], partial, cancelled=cancelled,
                         screen_program=screen_input if color.get('status')=='corrected' else None, **options)
        receipt['color_match']=color
        if cancelled():
            from .media_inputs import MediaCancelled
            raise MediaCancelled()
        os.replace(partial, target)
        result = {'id': result_id, 'created_at': now(), 'url': f'/media/{job["project_id"]}/exports/{result_id}.mp4',
                  'settings': state, **receipt}
        with service.store.lock:
            project = service.store.get(job['project_id'])
            project.setdefault('screen_composite_outputs', []).append(result)
            project['status'] = job['project_status_before']
            service.store.save(project, 'screen_composite_ready')
        job['screen_composite_result'] = result
        service.finish(job, 'completed', 'Видео с экраном готово; исходники сохранены.')
    finally:
        partial.unlink(missing_ok=True)
        screen_input.unlink(missing_ok=True)
