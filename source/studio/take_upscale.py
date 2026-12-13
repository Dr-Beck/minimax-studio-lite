"""Explicit RTX/RIFE derivative; the source and accepted take stay immutable."""
from .storage import StudioError, atomic_json, identifier
from .media_inputs import probe, run_media, check_media_cancel
from .rtx_upscale import upscale_patch, file_sha
from .output_processing import validate


def start(service, project_id, index, payload):
    with service.store.lock:
        project = service.checked(project_id, payload)
        if type(index) is not int or not 0 <= index < len(project['scenes']):
            raise StudioError('Сцена не найдена.', 404)
        take_id = identifier(payload.get('take_id', ''))
        take = next((t for t in project['scenes'][index]['takes'] if t['id'] == take_id), None)
        if not take or take['status'] != 'completed' or project.get('workspace') == 'audio':
            raise StudioError('Выберите готовый видеодубль.', 409)
        policy = validate({'rtx': payload.get('rtx', True), 'fps': payload.get('fps', 24)})
        if not policy['rtx'] and policy['fps'] == 24:
            raise StudioError('Включите RTX или выберите частоту RIFE.')
        if payload.get('scale', 2) != 2:
            raise StudioError('RTX увеличивает готовое видео в 2 раза.')
        if policy['fps'] != 24:
            from .rife import require
            require(service)
        name = 'composite.mp4' if take.get('composite') else 'video.mp4'
        relative = f'takes/{take_id}/{name}'
        source = service.store.project_dir(project_id) / relative
        if not source.is_file():
            raise StudioError('Файл готового дубля не найден.', 404)
        if policy['rtx']:
            from .rtx_native import verify_runtime
            verify_runtime(service.store.root)
        return service.launch(project, 'publish', lambda job: run(service, job), extra={
            'rtx_upscale': policy['rtx'], 'fps': policy['fps'], 'interpolation': 'rife' if policy['fps'] != 24 else 'none',
            'source_take_id': take_id, 'source_relative': relative,
            'project_status_before': project['status'], 'message': 'Обработка готового видео'})


def process_video(root, source, target, *, rtx=True, audio_source=None, cancelled=None, phase=None, gpu_uuid=None):
    """Produce a checked MP4; preserve source, audio and original frame timing."""
    audio_source = audio_source or source
    source_sha, audio_source_sha = file_sha(source), file_sha(audio_source)
    info = probe(source, cancelled=cancelled)
    video = next((s for s in info['streams'] if s.get('codec_type') == 'video'), None)
    if not video:
        raise StudioError('В дубле нет видео.', 409)
    width, height = int(video['width']), int(video['height'])
    factor = 2 if rtx else 1
    if rtx and max(width, height) * factor > 4096:
        raise StudioError('Для RTX ×2 исходная сторона должна быть не больше 2048 пикселей.', 409)
    target.parent.mkdir(parents=True, exist_ok=True)
    lossless = target.with_suffix('.mkv')
    partial = target.with_name(target.stem + '.partial.mp4')
    receipt = None
    try:
        if rtx:
            if phase: phase('RTX Video ×2: обработка кадров', 'rtx_upscale')
            receipt = upscale_patch(root, source, lossless, {'x': 0, 'y': 0, 'width': width, 'height': height},
                                    width * 2, height * 2, cancelled=cancelled,
                                    **({'gpu_uuid': gpu_uuid} if gpu_uuid else {}))
        if phase: phase('Сохраняем MP4 со звуком исходника', 'encoding')
        encode = ['-vf', 'zscale=matrixin=gbr:transferin=bt470m:primariesin=bt709:rangein=full:matrix=bt709:transfer=bt709:primaries=bt709:range=limited,format=yuv420p',
                  '-c:v', 'libx264', '-crf', '18', '-preset', 'fast', '-color_primaries', 'bt709',
                  '-color_trc', 'bt709', '-colorspace', 'bt709', '-color_range', 'tv'] if rtx else ['-c:v', 'copy']
        run_media(['ffmpeg.exe', '-y', '-v', 'error', '-i', lossless if rtx else source, '-i', audio_source,
                   '-map', '0:v:0', '-map', '1:a?', *encode, '-c:a', 'copy', '-movflags', '+faststart', partial],
                  root=root, timeout=3600, cancelled=cancelled)
        final = probe(partial, cancelled=cancelled)
        final_video = next(s for s in final['streams'] if s.get('codec_type') == 'video')
        if (final_video['width'], final_video['height']) != (width * factor, height * factor):
            raise StudioError('Неверный размер результата. Исходник сохранён.')
        frames = receipt['frames'] if receipt else int(video.get('nb_frames') or 0)
        if frames and int(final_video.get('nb_frames') or 0) != frames:
            raise StudioError('Число кадров результата не совпало. Исходник сохранён.')
        if abs(float(final_video.get('duration') or final['format']['duration']) -
               float(video.get('duration') or info['format']['duration'])) > .05:
            raise StudioError('Изменилась длительность. Исходник сохранён.')
        audio_sha = None
        if any(s.get('codec_type') == 'audio' for s in probe(audio_source, cancelled=cancelled)['streams']):
            from .clip_edit import all_audio_hash
            audio_sha = all_audio_hash(audio_source, root, cancelled=cancelled)
            if audio_sha != all_audio_hash(partial, root, cancelled=cancelled):
                raise StudioError('Не совпал звук исходника и результата.')
        if file_sha(source) != source_sha or file_sha(audio_source) != audio_source_sha:
            raise StudioError('Исходник изменился во время обработки. Результат не опубликован.')
        run_media(['ffmpeg.exe', '-v', 'error', '-xerror', '-i', partial, '-f', 'null', '-'],
                  root=root, timeout=3600, cancelled=cancelled)
        check_media_cancel(cancelled)
        partial.replace(target)
        result = {'width': width * factor, 'height': height * factor, 'source_sha256': audio_source_sha,
                  'output_sha256': file_sha(target), 'frames': frames, 'fps': final_video['avg_frame_rate'],
                  'duration': float(final_video.get('duration') or final['format']['duration']),
                  'runtime': receipt['spec']['runtime'] if receipt else 'RIFE',
                  'full_decode': True, 'audio_sha256': audio_sha, 'audio': 'copied from source'}
        atomic_json(target.with_suffix('.processing.json'), result)
        return result
    finally:
        partial.unlink(missing_ok=True)
        lossless.unlink(missing_ok=True)


def run(service, job):
    root = service.store.root
    folder = service.store.project_dir(job['project_id'])
    source = folder / job['source_relative']
    cancelled = lambda: service.closing.is_set() or service.cancel_events[job['id']].is_set()
    check_media_cancel(cancelled)
    working = source
    if job.get('interpolation') == 'rife':
        service.ensure_engine(job)
        from .exporter import interpolate
        working = interpolate(service, job, job['source_take_id'])
        job['submitted'] = False
        service.persist_job(job)
        check_media_cancel(cancelled)
    from .gpu_policy import resolve
    execution = resolve(service.settings.get())
    target = folder / 'exports' / ('processed-' + job['id'] + '.mp4')
    def phase(message, name):
        job.update(message=message, phase=name, progress=None)
        service.persist_job(job)
    result = process_video(root, working, target, rtx=job.get('rtx_upscale', True), audio_source=source,
                           cancelled=cancelled, phase=phase, gpu_uuid=(execution or {}).get('primary_uuid'))
    from .auto_color import correct_video
    phase('Проверяем цвет и яркость', 'color_correction')
    try:
        color = correct_video(target, cancelled=cancelled)
    except Exception as exc:
        check_media_cancel(cancelled)
        color = {'status': 'failed', 'reason': str(exc)[:1000]}
    if color.get('status') == 'cancelled':
        check_media_cancel(lambda: True)
    if color.get('status') in ('failed', 'skipped'):
        job.setdefault('warnings', []).append('Автокоррекция цвета не выполнена: ' + str(color.get('reason') or 'неизвестная ошибка'))
    result['color_correction'] = color
    job['color_correction'] = color
    if color.get('status') == 'corrected':
        if result.get('audio_sha256'):
            from .clip_edit import all_audio_hash
            if all_audio_hash(target, root, cancelled=cancelled) != result['audio_sha256']:
                raise StudioError('После коррекции цвета звук обработанного видео не совпал с исходником. Исходник сохранён.')
        # The processing receipt must describe the final published bytes.
        result['output_sha256'] = file_sha(target)
    atomic_json(target.with_suffix('.processing.json'), result)
    result.update(url=f"/media/{job['project_id']}/exports/{target.name}", source_take_id=job['source_take_id'],
                  interpolation=job.get('interpolation', 'none'))
    with service.store.lock:
        check_media_cancel(cancelled)
        job['rtx_result'] = result
        service.persist_job(job)
        service.finish(job, 'completed', 'Обработанное видео готово. Откройте или скачайте результат рядом с исходным дублем.')
