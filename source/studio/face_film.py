"""FaceRefine over a finished film, in bounded overlapping native-frame windows."""
import copy
import math
from fractions import Fraction

from .storage import StudioError, atomic_json, identifier, read_json, uid
from .media_inputs import probe, run_media, check_media_cancel
from .take_edit import audio_hash, digest

CORE_FRAMES = 300
HALO = 16


def windows(frames, width=None, height=None):
    if type(frames) is not int or frames < 1:
        raise StudioError('Не удалось определить кадровую длину фильма.')
    limit = CORE_FRAMES + 2*HALO
    if width and height:
        # Bound the raw float32 RGB batch too, not only its frame count.
        limit = min(limit, max(5, (1536*1024**2)//(width*height*3*4)))
    halo = min(HALO, max(0, (limit-5)//6))
    count = max(1, math.ceil(frames / (limit-2*halo)))
    edges = [round(frames * i / count) for i in range(count + 1)]
    return [{'start': max(0, a-halo), 'end': min(frames, b+halo), 'core_start': a, 'core_end': b, 'halo': halo}
            for a, b in zip(edges, edges[1:])]


def video_info(path, cancelled=None):
    info = probe(path, cancelled=cancelled)
    video = next((s for s in info['streams'] if s.get('codec_type') == 'video'), None)
    if not video:
        raise StudioError('В готовом файле нет видеодорожки.')
    frames = int(video.get('nb_frames') or 0)
    if not frames:
        raw = run_media(['ffprobe.exe', '-v', 'error', '-select_streams', 'v:0', '-count_frames',
                         '-show_entries', 'stream=nb_read_frames', '-of', 'default=nw=1:nk=1', path],
                        timeout=3600, cancelled=cancelled)
        frames = int(raw.strip())
    fps = Fraction(video.get('avg_frame_rate', '0'))
    if fps <= 0:
        raise StudioError('Не удалось определить частоту кадров фильма.')
    return {'frames': frames, 'fps': str(fps), 'width': video['width'], 'height': video['height'],
            'has_audio': any(s.get('codec_type') == 'audio' for s in info['streams'])}


def encode(root, inputs, filters, output, fps, cancelled):
    run_media(['ffmpeg.exe', '-y', '-v', 'error', *inputs, '-filter_complex', filters,
               '-map', '[v]', '-an', '-c:v', 'libx264', '-crf', '0', '-preset', 'fast',
               '-pix_fmt', 'yuv420p', '-r', fps, '-movflags', '+faststart', output],
              root=root, timeout=3600, cancelled=cancelled)


def assemble(root, source, segments, output, work, info, cancelled=None):
    """Blend matching halo frames; no duplicated overlap and no audio regeneration."""
    fps = Fraction(info['fps'])
    halo = segments[0]['halo']
    pieces = []
    for i, row in enumerate(segments):
        check_media_cancel(cancelled)
        start = row['core_start'] + (halo if i else 0)
        end = row['core_end'] - (halo if i+1 < len(segments) else 0)
        part = work/f'core-{i}.mp4'
        encode(root, ['-i', row['path']],
               f"[0:v]trim=start_frame={start-row['start']}:end_frame={end-row['start']},setpts=PTS-STARTPTS[v]",
               part, info['fps'], cancelled)
        pieces.append(part)
        if halo and i+1 < len(segments):
            following = segments[i+1]
            boundary = row['core_end']
            begin = boundary-halo
            duration = float(Fraction(2*halo, 1)/fps)
            filters = (f"[0:v]trim=start_frame={begin-row['start']}:end_frame={begin-row['start']+2*halo},setpts=PTS-STARTPTS[a];"
                       f"[1:v]trim=start_frame={begin-following['start']}:end_frame={begin-following['start']+2*halo},setpts=PTS-STARTPTS[b];"
                       f"[a][b]blend=all_expr='A*(1-min(1,T/{duration:.12f}))+B*min(1,T/{duration:.12f})'[v]")
            transition = work/f'join-{i}.mp4'
            encode(root, ['-i', row['path'], '-i', following['path']], filters, transition, info['fps'], cancelled)
            pieces.append(transition)
    manifest = work/'concat.txt'
    manifest.write_text(''.join("file '"+p.name+"'\n" for p in pieces), encoding='utf-8')
    run_media(['ffmpeg.exe', '-y', '-v', 'error', '-f', 'concat', '-safe', '0', '-i', manifest,
               '-i', source, '-map', '0:v:0', '-map', '1:a?', '-vf', f'setpts=N/({float(fps):.12f}*TB)',
               '-r', info['fps'], '-c:v', 'libx264', '-crf', '14', '-preset', 'fast', '-pix_fmt', 'yuv420p',
               '-c:a', 'copy', '-movflags', '+faststart', output],
              root=root, timeout=3600, cancelled=cancelled)
    after = video_info(output, cancelled)
    if any(after[k] != info[k] for k in ('frames', 'fps', 'width', 'height', 'has_audio')):
        atomic_json(work/'verification-failed.json', {'source': info, 'output': after})
        raise StudioError('Сборка FaceRefine изменила геометрию или кадровую длину; результат не опубликован. '+str({'source': info, 'output': after}))
    sound = audio_hash(source, root, cancelled=cancelled) if info['has_audio'] else None
    if sound is not None and sound != audio_hash(output, root, cancelled=cancelled):
        raise StudioError('Сборка FaceRefine не сохранила звук; результат не опубликован.')
    run_media(['ffmpeg.exe', '-v', 'error', '-i', output, '-f', 'null', '-'], root=root, timeout=3600, cancelled=cancelled)
    return {'full_decode': True, 'status': 'PASS', 'frames': info['frames'],
            'width': info['width'], 'height': info['height'], 'fps': float(fps),
            'duration': float(Fraction(info['frames'], 1)/fps), 'audio_sha256': sound,
            'audio_policy': 'original_packets', 'overlap_frames': 2*halo,
            'video_policy': 'native_fps_bounded_windows_aligned_overlap_blend'}


def start(service, project_id, payload):
    from .face_refine import preflight
    with service.store.lock:
        project = service.checked(project_id, payload)
        from .single_film import add_single_films, source_path
        add_single_films(project, service.store.project_dir(project_id))
        export_id = identifier(payload.get('export_id'))
        record = next((e for e in project.get('exports', []) if e['id'] == export_id), None)
        source = source_path(service.store.project_dir(project_id), record) if record else None
        if not record or not source.is_file():
            raise StudioError('Выберите готовую версию фильма.', 404)
        preflight(service)
        return service.launch(project, 'export', lambda job: worker(service, job), extra={
            'face_film': True, 'source_export_id': export_id, 'source_export': copy.deepcopy(record),
            'fps': record.get('fps', 24), 'interpolation': 'none', 'submitted': False,
            'preserve_completed_take': True, 'project_status_before': project['status'],
            'message': 'Восстанавливаем лицо в готовом фильме; исходник сохранится'})


def worker(service, job):
    from . import face_refine
    root = service.store.root
    folder = service.store.project_dir(job['project_id'])
    from .single_film import source_path
    source = source_path(folder, job['source_export'])
    work = folder/'exports'/f"{job['id']}-face-work"
    work.mkdir(parents=True, exist_ok=True)
    cancelled = lambda: service.closing.is_set() or service.cancel_events[job['id']].is_set()
    source_hash = digest(source, cancelled=cancelled)
    info = video_info(source, cancelled)
    plan = windows(info['frames'], info['width'], info['height'])
    pinned = {'sha256': source_hash, **info, 'windows': plan}
    saved_source = read_json(work/'source.json', {})
    if saved_source and saved_source != pinned:
        raise StudioError('Исходный фильм изменился. Сохранённые участки не применены к другой версии.')
    atomic_json(work/'source.json', pinned)
    from .gpu_policy import resolve
    policy = resolve(service.settings.get())
    if policy:
        job['execution_profile'] = service.engine.attest_execution(policy)
        service.persist_job(job)
    segments = read_json(work/'segments.json', [])
    for i, segment in enumerate(segments):
        if i >= len(plan) or any(segment.get(k) != v for k, v in plan[i].items()):
            raise StudioError('Сохранённые участки не совпали с планом обработки.')
        segment['path'] = folder/'takes'/identifier(segment['take_id'])/'video.mp4'
        if not segment['path'].is_file():
            raise StudioError('Не найден сохранённый участок FaceRefine; исходный фильм сохранён.')
    for i, row in enumerate(plan):
        if i < len(segments):
            continue
        check_media_cancel(cancelled)
        job.pop('memory_release', None)
        take_id = job.get('take_id') if job.get('face_segment_index') == i else None
        take_id = identifier(take_id) if take_id else uid()
        target = folder/'takes'/take_id
        target.mkdir(parents=True, exist_ok=True)
        fps = Fraction(info['fps'])
        request = {'config': {'face_refine': True, 'face_reference_id': 'video',
            'face_film': {'source_export_id': job['source_export_id'], 'fps': info['fps'], **row}}}
        if (target/'request.json').is_file():
            if read_json(target/'request.json', {}) != request:
                raise StudioError('Сохранённый участок относится к другой версии фильма.')
        else:
            run_media(['ffmpeg.exe', '-y', '-v', 'error', '-ss', f"{float(Fraction(row['start'], 1)/fps):.12f}",
                   '-i', source, '-map', '0:v:0', '-frames:v', row['end']-row['start'], '-an',
                   '-c:v', 'libx264', '-preset', 'fast', '-crf', '0', '-pix_fmt', 'yuv420p', '-r', info['fps'], target/'video.mp4'],
                  root=root, timeout=3600, cancelled=cancelled)
            atomic_json(target/'request.json', request)
        actual = video_info(target/'video.mp4', cancelled)
        if actual['frames'] != row['end']-row['start']:
            raise StudioError('Подготовленный участок не совпал с кадровой сеткой; фильм сохранён.')
        job.update(take_id=take_id, face_segment_index=i, face_segment_count=len(plan),
                   engine_prompt_completed=False, submitted=False, progress=None)
        service.persist_job(job)
        receipt = (face_refine.run(service, job) if actual['frames'] >= 5 else
                   {'status': 'skipped', 'message': 'В коротком фрагменте менее пяти кадров; исходные кадры сохранены.'})
        segments.append({**row, 'path': target/'video.mp4', 'take_id': take_id, 'receipt': receipt})
        atomic_json(work/'segments.json', [{**r, 'path': str(r['path'])} for r in segments])
        job.update(submitted=False, engine_prompt_completed=True)
        service.persist_job(job)
    # All GPU work is done; release models before encoding the full result.
    service.release_idle_render_cache(job['id'], finalizing=True)
    job.update(phase='finalizing', stage='Собираем фильм с исходным звуком', message='Собираем фильм с исходным звуком', progress=None)
    service.persist_job(job)
    candidate = work/'film.mp4'
    verification = assemble(root, source, segments, candidate, work, info, cancelled)
    from .auto_color import correct_video
    job.update(phase='color_correction', stage='Автокоррекция цвета', message='Проверяем цвет и яркость', progress=None)
    service.persist_job(job)
    try:
        color_result = correct_video(candidate, cancelled=cancelled)
    except Exception as exc:
        check_media_cancel(cancelled)
        color_result = {'status': 'failed', 'reason': str(exc)[:1000]}
    if color_result.get('status') == 'cancelled':
        check_media_cancel(lambda: True)
    if color_result.get('status') in ('failed', 'skipped'):
        job.setdefault('warnings', []).append('Автокоррекция цвета не выполнена: ' + str(color_result.get('reason') or 'неизвестная ошибка'))
    if color_result.get('status') == 'corrected':
        after = video_info(candidate, cancelled)
        if any(after[k] != info[k] for k in ('frames', 'fps', 'width', 'height', 'has_audio')):
            raise StudioError('Коррекция цвета изменила параметры фильма; исходная версия сохранена.')
        if info['has_audio'] and audio_hash(candidate, root, cancelled=cancelled) != verification['audio_sha256']:
            raise StudioError('После коррекции цвета звук не совпал с исходным фильмом; исходная версия сохранена.')
    job['color_correction'] = color_result
    service.persist_job(job)
    if digest(source, cancelled=cancelled) != source_hash:
        raise StudioError('Исходный фильм изменился во время обработки; новая версия не опубликована.')
    check_media_cancel(cancelled)
    output = folder/'exports'/f"{job['id']}.mp4"
    candidate.replace(output)
    completed = sum(s['receipt'].get('status') == 'completed' for s in segments)
    record = {'id': job['id'], 'url': f"/media/{job['project_id']}/exports/{job['id']}.mp4",
              'color_correction': color_result,
              'fps': float(Fraction(info['fps'])), 'stale': job['source_export'].get('stale', False),
              'take_ids': job['source_export'].get('take_ids', []), 'verification': verification,
              'face_refine': {'status': 'completed' if completed == len(segments) else 'partial' if completed else 'skipped',
                              'source_export_id': job['source_export_id'], 'source_sha256': source_hash,
                              'completed_segments': completed, 'total_segments': len(segments),
                              'segments': [{'start': s['core_start'], 'end': s['core_end'], **s['receipt']} for s in segments]}}
    atomic_json(work/'verification.json', verification)
    with service.store.lock:
        project = service.store.get(job['project_id'])
        previous = next((e for e in project['exports'] if e['id'] == record['id']), None)
        if previous:
            previous.update(record)
        else:
            project['exports'].append(record)
        project['status'] = 'completed'
        service.store.save(project, 'face_film_ready')
        job['export_id'] = record['id']
        service.persist_job(job)
    from .output_jobs import publish
    saved = publish(service, job, export_id=record['id'])
    with service.store.lock:
        project = service.store.get(job['project_id'])
        next(e for e in project['exports'] if e['id'] == record['id']).update(saved)
        service.store.save(project, 'face_film_output')
        service.finish(job, 'completed', f'Отдельная версия фильма готова. Лицо обработано в {completed} из {len(segments)} участков; исходный звук сохранён.')
