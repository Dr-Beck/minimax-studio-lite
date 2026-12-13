"""Streaming long-video import, bounded edit windows, and full-timeline replacement."""
import copy
import hashlib
import json
import math
import shutil
from fractions import Fraction
from pathlib import Path

from .storage import StudioError, atomic_json, contained, now, read_json, uid
from .media_inputs import probe, run_media, check_media_cancel, MediaCancelled
from .take_edit import digest, prepare_snapshot, source_for_edit
from .render_spec import digest_json
from .generation_options import validate_options
from .render_spec import FILMMAKER_PROFILE

MAX_BYTES = None  # Streaming import is bounded by available disk space.

ROLE_START = '\n[Роли файлов Studio]\n'
ROLE_END = '\n[/Роли файлов Studio]'


def reference_roles(project):
    notes = project.get('notes', '')
    left = notes.find(ROLE_START)
    right = notes.find(ROLE_END, left)
    try:
        roles = json.loads(notes[left+len(ROLE_START):right]) if left >= 0 and right >= 0 else {}
    except ValueError:
        roles = {}
    return roles if isinstance(roles, dict) else {}


def photo_references(project):
    roles = reference_roles(project)
    photos = []
    for asset in project.get('references', []):
        if asset['kind'] != 'image':
            continue
        role = roles.get(asset['id'], {})
        description = role.get('description', '') if isinstance(role, dict) else ''
        photos.append({**copy.deepcopy(asset), 'label': f'Picture {len(photos)+1}',
                       'description': description if isinstance(description, str) else ''})
    return photos


def video_references(project):
    roles=reference_roles(project)
    internal={project.get('_take_edit',{}).get('asset_id')}
    boundary=project.get('_edit_boundary_context') or {}
    if isinstance(boundary,dict):
        internal.update(a.get('id') for a in boundary.values() if isinstance(a,dict))
    return [{**copy.deepcopy(a), 'description':roles.get(a['id'],{}).get('description',a.get('description',''))}
            for a in project.get('references',[]) if a['kind']=='video' and a['id'] not in internal]


def reference_fingerprint(project):
    refs = [[a['id'], a['sha256'], a['description']] for a in [*photo_references(project), *video_references(project)]]
    mods = (project.get('scenes') or [{}])[0].get('refmods', [])
    return digest_json([*refs, *([['refmods', mods]] if mods else [])])


def references_match(agreement, project):
    # Old photo-free agreements retain their meaning.
    return agreement.get('references', reference_fingerprint({'references': []})) == reference_fingerprint(project)


def references_described_in_chat(project):
    state = project.get('clip_editor', {})
    agreement = state.get('agreement') or {}
    return bool(agreement.get('ready') and not agreement.get('question') and
                agreement.get('change', '').strip() and references_match(agreement, project) and
                any(m.get('role') == 'user' and m.get('text', '').strip() for m in state.get('messages', [])))


def resolve_edit_seed(scene, current_scene, jobs, job, index):
    """Resolve once for a new edited take; leave existing receipts intact."""
    from .seed_options import resolve_video_attempt
    attempt = copy.deepcopy(scene)
    attempt['takes'] = copy.deepcopy(current_scene.get('takes', []))
    previous_jobs = sorted((j for j in jobs
        if j.get('id') != job['id'] and j.get('project_id') == job['project_id']
        and j.get('scene_index') == index and j.get('video_edit')
        and j.get('status') in ('failed', 'cancelled', 'interrupted') and not j.get('take_id')),
        key=lambda j:j.get('created_at', ''))
    for previous in previous_jobs:
        scenes = (previous.get('edit_snapshot') or {}).get('scenes') or []
        if index < len(scenes) and type(scenes[index].get('seed')) is int:
            attempt['takes'].append({'seed': scenes[index]['seed'], 'status': previous['status']})
    return resolve_video_attempt(attempt, retake=True)


def compose_edit_snapshot(project, source_snapshot, store=None):
    """Combine a source-only window with explicitly assigned, ordered photos."""
    snapshot = copy.deepcopy(source_snapshot)
    source_id = snapshot['_take_edit']['asset_id']
    source = next((a for a in snapshot['references'] if a['id'] == source_id and a['kind'] == 'video'), snapshot.get('_edit_source_reference'))
    if source is None:
        raise StudioError('Закреплённый видеореференс недоступен.', 409)
    photos = photo_references(project)
    if len(photos) > 9:
        raise StudioError('Для правки можно назначить до 9 фотографий.')
    for asset in photos:
        if asset.get('crop') is not None or asset.get('original') is not None:
            raise StudioError('Фотографии для правки должны быть исходными, без обрезки.', 409)
        if store is not None:
            from .media_inputs import asset_path
            path = asset_path(store, project['id'], asset)
            if not path.is_file() or digest(path) != asset['sha256']:
                raise StudioError('Фотография изменилась или недоступна. Назначьте её заново.', 409)
    from .edit_boundary import context_assets, POLICY, END_POLICY
    snapshot['_edit_source_reference'] = copy.deepcopy(source)
    boundary = snapshot.get('_edit_boundary_context')
    # At both physical ends there is no outside footage to join. Legacy
    # snapshots contain repeated endpoint frames here; forcing those guides
    # makes a full-clip change revert to the original during the last second.
    if boundary and all(boundary.get(side, {}).get('available_source_seconds') == 0
                        for side in ('before', 'after')):
        snapshot.pop('_edit_boundary_context')
        snapshot['_edit_full_source'] = True
    elif (boundary and boundary.get('policy') == POLICY
          and boundary.get('after', {}).get('available_source_seconds') == 0
          and boundary.get('before', {}).get('available_source_seconds', 0) > 0):
        # Older prepared snapshots included a synthetic repeated tail at EOF.
        # Keep their pinned before-context but never send that fake ending.
        snapshot['_edit_boundary_context'] = {**boundary, 'policy': END_POLICY}
        snapshot['_edit_boundary_context'].pop('after', None)
    region=project.get('clip_editor',{}).get('region') or project.get('_edit_region')
    if region:
        state=project.get('clip_editor',{})
        if state and state.get('region_selection') != state['selection']['signature']:
            raise StudioError('Участок изменился. Назначьте маску заново.',409)
        from .edit_region import validate
        snapshot['_edit_region']=validate(region,state['selection']['duration'] if state else source['duration'])
        snapshot.pop('_edit_boundary_context',None)
    contexts=copy.deepcopy(context_assets(snapshot,store) or [source])
    videos=video_references(project)
    if store is not None:
        from .media_inputs import asset_path
        for asset in videos:
            path=asset_path(store,project['id'],asset)
            if not path.is_file() or digest(path)!=asset['sha256']:
                raise StudioError('Видеореференс изменился или недоступен. Назначьте его заново.',409)
    if len(contexts)+len(videos)>3:
        raise StudioError('Вход H3 принимает 3 видео, включая контекст редактирования. Снимите лишний видеореференс.')
    snapshot['references'] = [*contexts, *videos, *photos]
    snapshot['notes'] = project.get('notes', '')
    project_scenes = project.get('scenes') or []
    if project_scenes and snapshot.get('scenes'):
        snapshot['scenes'][0]['refmods'] = copy.deepcopy(project_scenes[0].get('refmods', []))
    if 'lora' in project.get('clip_editor', {}):
        snapshot['scenes'][0].setdefault('generation', {}).update(project['clip_editor']['lora'])
    snapshot['_edit_reference_fingerprint'] = reference_fingerprint(project)
    return snapshot


def audio_mode(value):
    if value not in ('original', 'generated'):
        raise StudioError('Выберите исходный звук или новый звук участка.')
    return value


def replacement_audio_filter(source, selection, ratio):
    """Mix only inside the selected interval; keep all timing sample-aligned."""
    rate = 48000
    start, end, total = (round(value * rate) for value in
                         (selection['start'], selection['end'], source['duration']))
    length = end - start
    fade = min(1440, length // 4)  # 30 ms; both overlaps stay inside the selection.
    tempo, filters = 1 / ratio, []
    while tempo > 2:
        filters.append('atempo=2'); tempo /= 2
    while tempo < .5:
        filters.append('atempo=0.5'); tempo *= 2
    filters.append(f'atempo={tempo:.12f}')
    normal = 'aresample=48000:async=1:first_pts=0,aformat=sample_fmts=fltp:channel_layouts=stereo'
    base = (f'[0:a:0]{normal},apad,atrim=end_sample={total}' if source['audio_streams'] else
            f'anullsrc=r=48000:cl=stereo,atrim=end_sample={total}')
    return (f'{base},asetpts=PTS-STARTPTS,asplit=2[before][after];'
            f'[before]atrim=end_sample={start+fade},asetpts=PTS-STARTPTS[head];'
            f'[after]atrim=start_sample={end-fade}:end_sample={total},asetpts=PTS-STARTPTS[tail];'
            f'[1:a:0]asetpts=PTS-STARTPTS,{normal},{",".join(filters)},apad,'
            f'atrim=end_sample={length},asetpts=PTS-STARTPTS[newaudio];'
            f'[head][newaudio]acrossfade=ns={fade}:c1=tri:c2=tri[headnew];'
            f'[headnew][tail]acrossfade=ns={fade}:c1=tri:c2=tri,apad,atrim=end_sample={total}[audioout]')


def inspect_source(path, *, cancelled=None):
    info = probe(path, cancelled=cancelled)
    videos = [s for s in info['streams'] if s.get('codec_type') == 'video' and not s.get('disposition', {}).get('attached_pic')]
    if len(videos) != 1:
        raise StudioError('Выберите файл с одной видеодорожкой.', 415)
    v = videos[0]
    try:
        duration = float(info['format'].get('duration', 0))
        video_duration = float(v.get('duration') or duration)
        rate = v.get('avg_frame_rate')
        fps = float(Fraction(rate if rate not in (None, '0/0', 'N/A') else v.get('r_frame_rate', '0')))
        frames = int(v['nb_frames']) if v.get('nb_frames') not in (None, 'N/A') else 0
        if not all(math.isfinite(n) and n > 0 for n in (duration, video_duration, fps)):
            raise ValueError()
    except (ValueError, TypeError, ZeroDivisionError):
        raise StudioError('Не удалось определить длительность и частоту кадров. Сохраните совместимую копию видео.', 415)
    if v.get('codec_name') not in ('h264','vp8','vp9','av1') or info['format'].get('format_name') not in ('mov,mp4,m4a,3gp,3g2,mj2','matroska,webm'):
        raise StudioError('Для встроенного плеера откройте MP4/MOV с H.264 или WebM. Этот формат требует предварительной конвертации.',415)
    if any(s.get('codec_type')=='audio' and s.get('codec_name') not in ('aac','mp3','ac3','eac3','alac','opus') for s in info['streams']):
        raise StudioError('Эту аудиодорожку нельзя скопировать в итоговый MP4. Нужна совместимая копия исходника; перекодировать звук молча Studio не будет.',415)
    width, height = int(v['width']), int(v['height'])
    rotation = next((float(s['rotation']) for s in v.get('side_data_list', []) if 'rotation' in s), 0)
    if abs(rotation) % 180 == 90:
        width, height = height, width
    if abs(rotation) % 90 or video_duration < 2 or not 0 < fps <= 120 or max(width, height) > 4096:
        raise StudioError('Поддерживается видео от 2 секунд, до 4K и 120 кадров/с, с обычным поворотом кадра.', 415)
    if v.get('color_transfer') in ('smpte2084', 'arib-std-b67') or v.get('pix_fmt') not in ('yuv420p', 'yuvj420p', 'yuv422p', 'yuv444p', 'rgb24', 'bgr24', 'nv12'):
        raise StudioError('Сейчас правка участка рассчитана на обычное SDR-видео. HDR/10-bit не преобразуется молча.', 415)
    if v.get('sample_aspect_ratio') not in (None, 'N/A', '0:1', '1:1'):
        raise StudioError('Для этого видео с неквадратным пикселем сначала нужна отдельная подготовка формата.', 415)
    return {'width': width, 'height': height, 'duration': duration, 'video_duration': video_duration,
            'fps': fps, 'time_base': v['time_base'], 'rotation': rotation,
            'format_start': float(info['format'].get('start_time') or 0),
            'video_start': float(v.get('start_time') or 0), 'frames': frames,
            'audio_streams': sum(s.get('codec_type') == 'audio' for s in info['streams']),
            'color_space': v.get('color_space'), 'color_range': v.get('color_range'),
            'boundary_copy_supported': (v.get('codec_name')=='h264' and v.get('pix_fmt')=='yuv420p' and not rotation
                                        and v.get('field_order') in (None,'progressive','unknown')
                                        and all(s.get('codec_type') in ('video','audio') for s in info['streams'])),
            'packet_copy_supported': (v.get('codec_name')=='h264' and v.get('pix_fmt')=='yuv420p' and not rotation
                                      and v.get('avg_frame_rate')==v.get('r_frame_rate')
                                      and v.get('field_order') in (None,'progressive','unknown'))}


def use_smart_assembly(source):
    return source.get('duration',0)>300 or (source.get('duration',0)>15 and
        (source.get('boundary_copy_supported',False) or source.get('packet_copy_supported',True)))


def should_use_smart_assembly(source, replacement=None):
    """Long sources must retry bounded planning, never silently encode the film."""
    return bool(source.get('duration',0)>300 or (use_smart_assembly(source)
        and not (replacement or {}).get('splice_incompatible')))


def prepare_splice_plan(root, original, selection, *, cancelled=None):
    """Try the existing CFR plan, then preserve actual source timestamp slots."""
    from .splice_mux import plan_idr_interval, plan_boundary_splice
    from .splice_render import preflight_matching_encoder
    try:
        plan = plan_idr_interval(original,selection['start'],selection['end'],cancelled=cancelled)
    except MediaCancelled:
        raise
    except StudioError:
        try:
            plan = plan_boundary_splice(original,selection['start'],selection['end'],cancelled=cancelled)
        except MediaCancelled:
            raise
        except StudioError as exc:
            raise StudioError('Не удалось найти безопасные стыки для вклейки без полного перекода. '
                              'Исходник сохранён; полный перекод не запускается. '+str(exc),409) from exc
    preflight_matching_encoder(root,original,plan,cancelled=cancelled)
    return plan


def source_path(store, project, *, verify_identity=False, cancelled=None):
    source = project['clip_editor']['source']
    if source.get('storage_mode') == 'project_take':
        parent = project['clip_editor']['parent']
        path = contained(store.project_dir(parent['project_id']),
                         f'takes/{parent["take_id"]}/full-video.mp4')
    elif source.get('storage_mode') == 'linked':
        path = Path(source['external_path'])
    else:
        from .media_inputs import asset_path
        path = asset_path(store, project['id'], source)
    try:
        stat = path.stat()
    except OSError:
        raise StudioError('Исходник недоступен. Верните файл на прежнее место или подключите его заново.', 409) from None
    if stat.st_size != source['bytes'] or stat.st_mtime_ns != source['mtime_ns']:
        raise StudioError('Исходный файл изменился. Загрузите его заново; правка остановлена.', 409)
    if verify_identity and source.get('storage_mode') in ('linked','project_take'):
        if digest(path, cancelled=cancelled) != source['sha256']:
            raise StudioError('Исходный файл изменился при сохранённых размере и времени. Подключите его заново; правка остановлена.', 409)
        after = path.stat()
        if (after.st_size, after.st_mtime_ns) != (stat.st_size, stat.st_mtime_ns):
            raise StudioError('Исходный файл изменился во время проверки. Повторите операцию.', 409)
    return path


def check_output_space(store, source):
    # Reserve space for the full result and temporary encoding output, not a source copy.
    reserve = source['bytes'] * 2 + 1024**3
    free = shutil.disk_usage(store.root).free
    if free < reserve:
        raise StudioError(f'Для сборки полного ролика нужно примерно {reserve/1024**3:.1f} ГБ свободного места в папке Studio; доступно {free/1024**3:.1f} ГБ. Исходник не копируется.',409)


def select_range(path, source, start, end, *, cancelled=None):
    from fractions import Fraction

    if any(type(v) not in (int, float) or not math.isfinite(v) for v in (start, end)):
        raise StudioError('Начало и конец должны быть временем в секундах.')
    if end-start > 15+1e-7:
        raise StudioError('За один запуск можно изменить до 15 секунд. Для длинного участка обработайте части по очереди, выбирая «Продолжить с этой версии».')
    video_end = source.get('video_start', source['format_start']) - source['format_start'] + source['video_duration']
    # The editor displays milliseconds; rounding a physical EOF must not turn
    # a request for the final frame into an out-of-range error or a fake seam.
    at_eof = abs(end-video_end) <= .000501
    if start < 0 or (end > video_end + 0.00001 and not at_eof) or end-start < 2-1e-7:
        raise StudioError('Выберите участок внутри видео длиной от 2 до 15 секунд.')
    offset = source['format_start']
    raw = run_media(['ffprobe.exe', '-v', 'error', '-select_streams', 'v:0', '-read_intervals',
                     f'{max(0,start-1)+offset:.9f}%{min(video_end,end+1)+offset:.9f}',
                     '-show_frames', '-show_entries', 'frame=best_effort_timestamp_time', '-of', 'csv=p=0', path], cancelled=cancelled)
    # Compare the probe's decimal timestamps exactly. A tolerance at the length
    # limits can otherwise admit a window shorter than 5s or longer than 15s.
    offset_time = Fraction(str(offset))
    source_end = Fraction(str(video_end))
    requested_start, requested_end = Fraction(str(start)), Fraction(str(end))
    probe_start = max(0, requested_start-1)
    stamps = []
    for line in raw.decode().splitlines():
        try:
            stamp = Fraction(line.split(',')[0]) - offset_time
            if probe_start <= stamp <= min(source_end, requested_end+1):
                stamps.append(stamp)
        except ValueError:
            continue
    stamps.append(source_end)
    if at_eof:
        # End is the actual sample endpoint, not the last frame's start.
        # Choose a frame-aligned beginning under the real 2–15 second limits.
        candidates = [t for t in stamps if 2 <= source_end-t <= 15]
        if not candidates:
            raise StudioError('После привязки к кадрам участок выходит за 2–15 секунд. Немного передвиньте начало или конец.')
        actual_start = min(candidates, key=lambda t: (abs(t-requested_start), t))
        actual_end = source_end
    else:
        # Retain the existing start-ceil compatibility for non-terminal edits.
        actual_start = next((t for t in sorted(set(stamps)) if t >= requested_start-Fraction('0.00001')), None)
        candidates = [t for t in stamps if actual_start is not None and 2 <= t-actual_start <= 15]
        if not candidates:
            raise StudioError('После привязки к кадрам участок выходит за 2–15 секунд. Немного передвиньте начало или конец.')
        target_end = actual_start + (requested_end-requested_start)
        actual_end = min(candidates, key=lambda t: (abs(t-target_end), t))
    duration = float(actual_end-actual_start)
    actual_start, actual_end = float(actual_start), float(actual_end)
    return {'requested_start': start, 'requested_end': end, 'start': actual_start, 'end': actual_end,
            'duration': duration, 'h3_frames': min(360, math.ceil(duration*24-0.0001)),
            'signature': digest_json([source['sha256'], actual_start, actual_end])}


def window_megapixels(source, value=None):
    if value is None:
        return 1.0 if max(source['width'],source['height'])>=3840 else .6
    return value


def window_dimensions(source, megapixels=None):
    budget=window_megapixels(source,megapixels)*1000000
    factor=min(1.0,math.sqrt(budget/(source['width']*source['height'])))
    return max(64,round(source['width']*factor/32)*32),max(64,round(source['height']*factor/32)*32)


def window_matches(source,snapshot,megapixels=None):
    material=(snapshot or {}).get('_take_edit',{})
    return ((material.get('width'),material.get('height'))==window_dimensions(source,megapixels)
            and bool((snapshot or {}).get('_edit_boundary_context') or (snapshot or {}).get('_edit_region')
                     or (snapshot or {}).get('_edit_full_source')))


def effective_content_rect(rect):
    # Prepared windows are YUV420: FFmpeg pad/crop floors offsets to the chroma
    # grid. Keep that same physical rectangle even after a YUV444 derivative.
    return {**rect,'x':int(rect['x'])//2*2,'y':int(rect['y'])//2*2}


def extract_window(store, project, selection, *, cancelled=None, megapixels=None):
    path = source_path(store, project, verify_identity=True, cancelled=cancelled)
    source = project['clip_editor']['source']
    width,height=window_dimensions(source,megapixels)
    fit = min(width/source['width'], height/source['height'])
    cw, ch = max(2, int(source['width']*fit)//2*2), max(2, int(source['height']*fit)//2*2)
    x, y = (width-cw)//4*2, (height-ch)//4*2
    take_id = uid()
    folder = store.project_dir(project['id']) / 'takes' / take_id
    folder.mkdir(parents=True)
    output = folder / 'video.mp4'
    created_files = []
    try:
        run_media(['ffmpeg.exe', '-y', '-v', 'error', '-ss', selection['start'], '-t', selection['duration'],
                   '-i', path, '-map', '0:v:0', '-an', '-vf',
                   f'fps=24,scale={cw}:{ch},pad={width}:{height}:{x}:{y},setsar=1,tpad=stop_mode=clone:stop_duration=0.5',
                   '-frames:v', selection['h3_frames'], '-c:v', 'libx264', '-preset', 'fast', '-crf', '16',
                   '-pix_fmt', 'yuv420p', '-map_metadata', '-1', output], root=store.root, timeout=180, cancelled=cancelled)
        take = {'id': take_id, 'status': 'completed', 'quality': 'final', 'attention': 'sla', 'prompt': '',
                'stale': False, 'config': {}, 'created_at': now(), 'window_source': True}
        temporary = copy.deepcopy(project)
        temporary.pop('clip_editor', None)
        temporary['scenes'][0].update(takes=[take], accepted_take_id=take_id, duration=min(15,selection['duration']))
        snapshot = prepare_snapshot(store, temporary, 0, source_for_edit(store, temporary, 0, take_id, cancelled=cancelled), cancelled=cancelled, created_files=created_files)
        from .edit_boundary import prepare_contexts
        rect = {'x':x,'y':y,'width':cw,'height':ch}
        snapshot['_edit_source_reference'] = copy.deepcopy(snapshot['references'][0])
        video_start = source.get('video_start', source['format_start'])-source['format_start']
        if (selection['start'] <= max(0, video_start)+0.000001
                and selection['end'] >= video_start+source['video_duration']-0.000001):
            snapshot['_edit_full_source'] = True
        else:
            snapshot['_edit_boundary_context'] = prepare_contexts(store,project,selection,path,(width,height),rect,
                                                                 cancelled=cancelled,created_files=created_files)
        return snapshot, {'x': x, 'y': y, 'width': cw, 'height': ch}
    except Exception:
        for path in created_files:
            path.unlink(missing_ok=True)
        shutil.rmtree(folder)
        raise


def all_audio_hash(path, root, *, cancelled=None):
    timeout = max(180, path.stat().st_size / (5 * 1024**2))
    return run_media(['ffmpeg.exe', '-v', 'error', '-i', path, '-map', '0:a', '-c:a', 'copy', '-f', 'hash', '-hash', 'sha256', '-'], root=root, timeout=timeout, cancelled=cancelled).decode().strip()


def all_video_hash(path, root, *, cancelled=None):
    timeout = max(180, path.stat().st_size / (5 * 1024**2))
    return run_media(['ffmpeg.exe','-v','error','-i',path,'-map','0:v:0','-c:v','copy',
                      '-f','hash','-hash','sha256','-'],root=root,timeout=timeout,
                     cancelled=cancelled).decode().strip()


def _prepare_patch_resize(store, folder, geometry_patch, rect, source, *, cancelled=None, progress=None):
    """Prepare an exact-size derivative without changing the original take or links."""
    from .rtx_upscale import upscale_patch, file_sha
    width, height = int(source['width']), int(source['height'])
    cw, ch = int(rect['width']), int(rect['height'])
    needs_upscale = width > cw or height > ch
    check_media_cancel(cancelled)
    if not needs_upscale:
        return geometry_patch, {'method':'native', 'reason':None, 'rtx_used':False, 'prepared':False}
    candidate = folder/'video-rtx.mkv'
    saved = read_json(folder/'video-rtx.rtx.json', {})
    spec = saved.get('spec', {})
    cached = (candidate.is_file() and spec.get('source_sha256') == file_sha(geometry_patch)
              and spec.get('rect') == [rect[k] for k in ('x','y','width','height')]
              and spec.get('size') == [width,height] and spec.get('color_schema') == 2
              and spec.get('quality') == 4 and spec.get('runtime') == 'RTX Video SDK VSR 1'
              and saved.get('output_sha256') == file_sha(candidate))
    if cached:
        if progress:progress('Используем сохранённое увеличение RTX')
        return candidate, {'method':'cached_rtx','reason':None,'rtx_used':True,'prepared':True}
    request = read_json(folder/'request.json', {})
    gpu_uuid = request.get('config',{}).get('execution_profile',{}).get('primary_uuid')
    try:
        # Mixed resize first reduces the oversized axis, then RTX enlarges the other.
        rtx_input, rtx_rect = geometry_patch, rect
        if width < cw or height < ch:
            rtx_input = folder/'video-rtx-input.mkv'
            partial = folder/'video-rtx-input.partial.mkv'
            partial.unlink(missing_ok=True)
            run_media(['ffmpeg.exe','-y','-v','error','-i',geometry_patch,'-an','-vf',
                       f'crop={cw}:{ch}:{rect["x"]}:{rect["y"]},scale={min(width,cw)}:{min(height,ch)}:flags=lanczos',
                       '-c:v','ffv1',partial],root=store.root,timeout=300,cancelled=cancelled)
            partial.replace(rtx_input)
            rtx_rect = {'x':0,'y':0,'width':min(width,cw),'height':min(height,ch)}
            check_media_cancel(cancelled)
            cached = (candidate.is_file() and spec.get('source_sha256') == file_sha(rtx_input)
                      and spec.get('rect') == [rtx_rect[k] for k in ('x','y','width','height')]
                      and spec.get('size') == [width,height] and spec.get('color_schema') == 2
                      and spec.get('quality') == 4 and spec.get('runtime') == 'RTX Video SDK VSR 1'
                      and saved.get('output_sha256') == file_sha(candidate))
            if cached:
                if progress:progress('Используем сохранённое увеличение RTX')
                return candidate, {'method':'cached_rtx','reason':None,'rtx_used':True,'prepared':True}
        if progress:progress('Увеличиваем вставку RTX до размера исходника')
        upscale_patch(store.root,rtx_input,candidate,rtx_rect,width,height,cancelled=cancelled,
                      **({'gpu_uuid':gpu_uuid} if gpu_uuid else {}))
        return candidate, {'method':'rtx','reason':None,'rtx_used':True,'prepared':True}
    except MediaCancelled:
        raise
    except Exception as exc:
        check_media_cancel(cancelled)
        reason = str(exc).strip() or type(exc).__name__
        if progress:progress('RTX недоступен: используем увеличение CPU (Lanczos): '+reason)
        material = folder/'video-scaled.mkv'
        partial = folder/'video-scaled.partial.mkv'
        partial.unlink(missing_ok=True)
        run_media(['ffmpeg.exe','-y','-v','error','-i',geometry_patch,'-an','-vf',
                   f'crop={cw}:{ch}:{rect["x"]}:{rect["y"]},scale={width}:{height}:flags=lanczos',
                   '-c:v','ffv1',partial],root=store.root,timeout=300,cancelled=cancelled)
        partial.replace(material)
        return material, {'method':'cpu_lanczos','reason':reason,'rtx_used':False,'prepared':True}


def compose_smart_full(store, project_id, take_id, replacement, *, cancelled=None, progress=None):
    """Long-video export: VSR patch, limited IDR island, copied source packets."""
    from .splice_mux import mux_matching_h264
    from .splice_render import encode_island
    from .rtx_upscale import file_sha
    mode = audio_mode(replacement.get('audio_mode','original'))
    project = store.get(project_id)
    source = project['clip_editor']['source']
    if source != replacement['source']:
        raise StudioError('Источник изменился; сборка остановлена.',409)
    original = source_path(store,project,verify_identity=True,cancelled=cancelled)
    selection = replacement['selection']
    folder = store.project_dir(project_id)/'takes'/take_id
    output = folder/'full-video.mp4'
    receipt = folder/'full-smart-edit.json'
    if receipt.is_file() and output.is_file():
        saved = read_json(receipt)
        policy = 'generated_window' if mode=='generated' else 'original_stream_copy'
        if (saved.get('export_schema') in (2,3) and saved.get('source_sha256')==source['sha256']
                and saved.get('audio_policy')==policy and saved.get('output_sha256')==file_sha(output)):
            return saved
    patch = folder/'video.mp4'
    if not patch.is_file():raise StudioError('Сгенерированный H3-дубль недоступен.',409)
    rect = effective_content_rect(replacement['content_rect'])
    patch_info = probe(patch,cancelled=cancelled)
    patch_video = next(s for s in patch_info['streams'] if s.get('codec_type')=='video')
    if mode == 'generated' and not any(s.get('codec_type')=='audio' for s in patch_info['streams']):
        raise StudioError('MiniMax не вернул новую звуковую дорожку. Исходник сохранён.',409)
    plan = replacement.get('splice_plan') or prepare_splice_plan(store.root,original,selection,cancelled=cancelled)
    if plan['encoded_seconds'] >= source['duration']-.000001:
        raise StudioError('Полное перекодирование исходника запрещено.',409)
    rtx_needed = ((int(patch_video['width']),int(patch_video['height'])) != (source['width'],source['height'])
                  or any(rect[key] != value for key,value in [('x',0),('y',0),('width',source['width']),('height',source['height'])]))
    estimated_frames = int(patch_video.get('nb_frames') or 360)
    upscale_needed = source['width'] > rect['width'] or source['height'] > rect['height']
    rtx_max = source['width']*source['height']*4*estimated_frames if upscale_needed else 0
    smart = folder/'full-video.smart.partial.mp4'
    audio_partial = folder/'full-video.audio.partial.mp4'
    smart.unlink(missing_ok=True)
    audio_partial.unlink(missing_ok=True)
    reserve = source['bytes']*(2 if mode=='generated' else 1) + rtx_max + 2*1024**3
    free = shutil.disk_usage(store.root).free
    if free < reserve:
        raise StudioError(f'Для сборки нужно примерно {reserve/1024**3:.1f} ГБ свободного места; доступно {free/1024**3:.1f} ГБ.',409)
    from .geometry_alignment import aligned_patch
    if progress:progress('Выравниваем геометрию вставки')
    geometry_patch, geometry = aligned_patch(store,project_id,take_id,cancelled=cancelled)
    material, resize = _prepare_patch_resize(store,folder,geometry_patch,rect,source,cancelled=cancelled,progress=progress)
    rtx_used = resize['rtx_used']
    if rtx_needed and not resize['prepared']:
        material = folder/'video-scaled.mkv'
        scaled_partial = folder/'video-scaled.partial.mkv'
        scaled_partial.unlink(missing_ok=True)
        run_media(['ffmpeg.exe','-y','-v','error','-i',geometry_patch,'-an','-vf',
                   f'crop={rect["width"]}:{rect["height"]}:{rect["x"]}:{rect["y"]},scale={source["width"]}:{source["height"]}:flags=lanczos',
                   '-c:v','ffv1',scaled_partial],root=store.root,timeout=300,cancelled=cancelled)
        scaled_partial.replace(material)
        resize['method'] = 'cpu_lanczos'
    from .color_match import match_color
    from .temporal_color import stabilize
    from .masked_color import apply_masked_color
    if progress:progress('Проверяем покадровые скачки яркости')
    material, masked_color=apply_masked_color(store,folder,original,material,replacement,cancelled=cancelled)
    material,temporal=stabilize(store,folder,original,material,replacement,cancelled=cancelled)
    if progress:progress('Подбираем цвет и яркость по исходнику')
    color_match,color_filter=match_color(store,folder,original,material,replacement,rtx_rgb=rtx_used,
                                       rect=None if rtx_needed else rect,cancelled=cancelled)
    if masked_color is not None: color_match=masked_color
    color_match['temporal']=temporal
    if progress:progress(f'Кодируем только {plan["encoded_seconds"]:.2f} с вокруг вставки; остальное копируем')
    island = folder/'video-island.mp4'
    island_receipt = folder/'video-island.json'
    island_spec = {'plan':plan,'material_sha256':file_sha(material),'selection':selection,'blend_schema':2,'color_schema':2,'color_filter':color_filter}
    cached_island = read_json(island_receipt,{})
    if not (island.is_file() and cached_island.get('spec')==island_spec and
            cached_island.get('output_sha256')==file_sha(island)):
        island.unlink(missing_ok=True)
        encode_island(store.root,original,material,island,selection,plan,cancelled=cancelled,rtx_rgb=rtx_used,color_filter=color_filter)
        atomic_json(island_receipt,{'spec':island_spec,'output_sha256':file_sha(island)})
    proof = mux_matching_h264(original,island,smart,plan,cancelled=cancelled)
    if mode=='generated':
        patch_duration = float(patch_video['duration'])
        ratio = selection['duration']/patch_duration
        filter_audio = replacement_audio_filter(source,selection,ratio)
        extra = []
        for index in range(1,source['audio_streams']):extra += ['-map',f'0:a:{index}']
        partial = audio_partial
        partial.unlink(missing_ok=True)
        run_media(['ffmpeg.exe','-y','-v','error','-i',smart,'-i',patch,'-filter_complex',filter_audio,
                   '-map','0:v:0','-map','[audioout]',*extra,'-c:v','copy','-c:a','copy',
                   '-c:a:0','aac','-b:a:0','192k',partial],root=store.root,
                  timeout=max(1800,source['duration']*10),cancelled=cancelled)
        if all_video_hash(smart,store.root,cancelled=cancelled) != all_video_hash(partial,store.root,cancelled=cancelled):
            raise StudioError('Аудиосборка изменила сжатый видеоряд.',409)
    candidate = audio_partial if mode=='generated' else smart
    info = inspect_source(candidate,cancelled=cancelled)
    boundary = plan.get('timestamp_mode') == 'source_slots_bf0'
    expected_duration = proof['output_container_duration'] if boundary else source['duration']
    if (info['width'],info['height']) != (source['width'],source['height']) or abs(info['duration']-expected_duration)>.01:
        raise StudioError('Точная сборка изменила размер или длительность.',409)
    before = after = None
    if mode=='original' and source['audio_streams']:
        before = all_audio_hash(original,store.root,cancelled=cancelled)
        after = all_audio_hash(candidate,store.root,cancelled=cancelled)
        if before != after:raise StudioError('Исходный звук изменился при сборке.',409)
    if not boundary:
        run_media(['ffmpeg.exe','-v','error','-i',candidate,'-f','null','-'],root=store.root,
                   timeout=max(1800,source['duration']*10),cancelled=cancelled)
    source_path(store,project,verify_identity=True,cancelled=cancelled)
    candidate.replace(output)
    if mode=='generated':smart.unlink(missing_ok=True)
    result = {**info,**proof,'source_sha256':source['sha256'],'selection':selection,
              'audio_policy':'generated_window' if mode=='generated' else 'original_stream_copy',
              'audio_encoding':'AAC 192k; primary track re-encoded' if mode=='generated' else 'stream copy',
              'original_audio_hash':before,'output_audio_hash':after,
              'video_encoding':'H264 copied source packets outside limited IDR island',
               'full_decode':not boundary,'url':f'/media/{project_id}/takes/{take_id}/full-video.mp4',
               'export_schema':3,'rtx_used':rtx_used,'resize_policy':resize['method'],'resize_reason':resize['reason'],'output_sha256':file_sha(output),'geometry':geometry,'color_match':color_match}
    atomic_json(receipt,result)
    return result


def compose_full(store, project_id, take_id, replacement, *, cancelled=None, progress=None):
    check_media_cancel(cancelled)
    folder = store.project_dir(project_id) / 'takes' / take_id
    mode = audio_mode(replacement.get('audio_mode', 'original'))
    expected = 'generated_window' if mode=='generated' else 'original_stream_copy'
    for name in ('full-edit.json','full-smart-edit.json'):
        cached = read_json(folder/name, {})
        if cached and cached.get('audio_policy') != expected:
            raise StudioError('Сохранённый результат относится к другому выбору звука.',409)
    (folder/'full-video.partial.mp4').unlink(missing_ok=True)
    source = replacement.get('source',{})
    # Long sources always require bounded splice planning, including old jobs
    # carrying a CFR refusal. Never silently start a whole-film re-encode.
    if should_use_smart_assembly(source, replacement):
        return compose_smart_full(store,project_id,take_id,replacement,cancelled=cancelled,progress=progress)
    mode = audio_mode(replacement.get('audio_mode', 'original'))
    folder = store.project_dir(project_id) / 'takes' / take_id
    receipt = folder / 'full-edit.json'
    if receipt.is_file():
        result = read_json(receipt)
        expected_policy = 'generated_window' if mode == 'generated' else 'original_stream_copy'
        if result.get('audio_policy') != expected_policy:
            raise StudioError('Сохранённый результат относится к другому выбору звука.', 409)
        return result
    project = store.get(project_id)
    original = source_path(store, project, verify_identity=True, cancelled=cancelled)
    partial = folder / 'full-video.partial.mp4'
    # This file belongs to this take and is always overwritten on retry.
    partial.unlink(missing_ok=True)
    check_output_space(store, project['clip_editor']['source'])
    source, selection = replacement['source'], replacement['selection']
    rect = effective_content_rect(replacement['content_rect'])
    if source != project['clip_editor']['source']:
        raise StudioError('Источник полного ролика изменился; сборка остановлена.', 409)
    patch_video = folder / 'video.mp4'
    original_patch = patch_video
    patch_info = probe(patch_video, cancelled=cancelled)
    patch_duration = float(next(s for s in patch_info['streams'] if s['codec_type']=='video')['duration'])
    if mode == 'generated' and not any(s['codec_type'] == 'audio' for s in patch_info['streams']):
        raise StudioError('MiniMax не вернул новую звуковую дорожку. Исходник сохранён; результат с подменой звука не выдан.', 409)
    from .geometry_alignment import aligned_patch
    patch_video, geometry = aligned_patch(store,project_id,take_id,cancelled=cancelled)
    patch_video, resize = _prepare_patch_resize(store,folder,patch_video,rect,source,cancelled=cancelled,progress=progress)
    from .color_match import match_color
    from .temporal_color import stabilize
    from .masked_color import apply_masked_color
    if progress:progress('Проверяем покадровые скачки яркости')
    patch_video, masked_color=apply_masked_color(store,folder,original,patch_video,replacement,cancelled=cancelled)
    patch_video,temporal=stabilize(store,folder,original,patch_video,replacement,cancelled=cancelled)
    color_match,color_filter=match_color(store,folder,original,patch_video,replacement,rtx_rgb=resize['rtx_used'],
                                         rect=None if resize['prepared'] else rect,cancelled=cancelled)
    if masked_color is not None: color_match=masked_color
    color_match['temporal']=temporal
    if progress:progress('Собираем полный ролик с выбранным звуком')
    ratio = selection['duration']/patch_duration
    start, end = selection['start'], selection['end']
    fade = min(0.125, selection['duration']*.025)/ratio
    from .splice_render import boundary_fades
    fades=boundary_fades(selection,source['duration'],patch_duration,fade)
    # Framesync may repeat the final base frame at a fractional patch timestamp
    # after the base's last frame. Bound video by the original frame count;
    # trimming the filter (not the muxer) leaves every copied audio packet intact.
    frame_bound = f',trim=end_frame={int(source["frames"])}' if source.get('frames') else ''
    if resize['rtx_used'] and not color_filter:
        from .color_pipeline import rtx_output_filter
        color_filter=rtx_output_filter(next(s for s in probe(original,cancelled=cancelled)['streams'] if s['codec_type']=='video'))
    resize_filter = '' if resize['prepared'] else (f'crop={rect["width"]}:{rect["height"]}:{rect["x"]}:{rect["y"]},'
                    f'scale={source["width"]}:{source["height"]}:flags=lanczos,')
    if not resize['prepared'] and (rect['width'] != source['width'] or rect['height'] != source['height']):
        resize['method'] = 'cpu_lanczos'
    vf = (f'[0:v:0]settb=AVTB[base];[1:v:0]settb=AVTB,setpts=PTS-STARTPTS,'
          f'{resize_filter}{color_filter+"," if color_filter else ""}format=yuva420p,{fades}'
          f'setpts=PTS*{ratio:.12f}+{start:.9f}/TB[patch];'
          f"[base][patch]overlay=0:0:eof_action=repeat:repeatlast=1:enable='gte(t,{start-0.000001:.9f})*lt(t,{end-0.000001:.9f})'{frame_bound}[out]")
    audio_args = ['-map', '0:a?', '-c:a', 'copy']
    if mode == 'generated':
        vf += ';' + replacement_audio_filter(source, selection, ratio).replace('[1:a:0]','[2:a:0]')
        audio_args = ['-map', '[audioout]']
        for index in range(1, source['audio_streams']):
            audio_args += ['-map', f'0:a:{index}']
        audio_args += ['-c:a', 'copy', '-c:a:0', 'aac', '-b:a:0', '192k']
    color_args=[]
    if color_filter:
        from .splice_render import _color_args
        color_args=_color_args(next(s for s in probe(original,cancelled=cancelled)['streams'] if s['codec_type']=='video'))
    args = ['ffmpeg.exe', '-y', '-v', 'error', '-copyts', '-start_at_zero', '-i', original, '-i', patch_video]
    if mode == 'generated':args += ['-i',original_patch]
    args += ['-filter_complex', vf, '-map', '[out]', *audio_args, '-c:v', 'libx264', '-preset', 'fast', '-crf', '16',
            '-pix_fmt', 'yuv420p', *color_args, '-fps_mode', 'passthrough', '-enc_time_base', source['time_base'],
            '-map_metadata', '-1', '-metadata:s:v:0', 'rotate=0', '-movflags', '+faststart', partial]
    full_timeout = max(1800, source['duration'] * 20)
    run_media(args, root=store.root, timeout=full_timeout, cancelled=cancelled)
    info = inspect_source(partial, cancelled=cancelled)
    if (info['width'], info['height']) != (source['width'], source['height']) or abs(info['duration']-source['duration']) > 0.01:
        raise StudioError('Полный результат изменил размер или длительность. Исходник сохранён; результат не выдан.', 409)
    if source['frames'] and info['frames'] != source['frames']:
        raise StudioError('Сборка изменила число кадров полного ролика.', 409)
    before = after = None
    if mode == 'original' and source['audio_streams']:
        before, after = all_audio_hash(original,store.root,cancelled=cancelled),all_audio_hash(partial,store.root,cancelled=cancelled)
        if before != after or info['audio_streams'] != source['audio_streams']:
            raise StudioError('Проверка копирования исходного звука не прошла.', 409)
    if mode == 'generated' and info['audio_streams'] != max(1, source['audio_streams']):
        raise StudioError('Новая звуковая дорожка не прошла проверку.', 409)
    run_media(['ffmpeg.exe', '-v', 'error', '-i', partial, '-f', 'null', '-'], root=store.root, timeout=full_timeout, cancelled=cancelled)
    check_media_cancel(cancelled)
    output = folder / 'full-video.mp4'
    partial.replace(output)
    result = {**info, 'selection': selection, 'source_sha256':source['sha256'], 'full_decode':True,'geometry':geometry,'color_match':color_match,
              'audio_policy':'generated_window' if mode == 'generated' else 'original_stream_copy',
              'audio_encoding':'AAC 192k; primary track re-encoded, other tracks copied' if mode == 'generated' else 'stream copy',
              'original_audio_hash':before,'output_audio_hash':after,'rtx_used':resize['rtx_used'],
              'resize_policy':resize['method'],'resize_reason':resize['reason'],
              'url':f'/media/{project_id}/takes/{take_id}/full-video.mp4', 'video_encoding':'H264 CRF16; original content outside selected frames, re-encoded'}
    atomic_json(receipt,result)
    return result


class ClipEditor:
    def __init__(self, service):
        self.service, self.store = service, service.store

    def import_path(self, value, *, parent=None, title=None, cancelled=None):
        if not isinstance(value, str) or not value.strip():
            raise StudioError('Укажите полный путь к исходному видео.')
        path = Path(value.strip().strip('"'))
        if not path.is_absolute() or not path.is_file() or path.suffix.lower() not in ('.mp4','.mov','.mkv','.webm','.m4v'):
            raise StudioError('Выберите существующий видеофайл MP4, MOV, MKV или WebM по полному пути.')
        path = path.resolve()
        before = path.stat()
        sha = None
        for row in ([] if parent else self.store.list()):
            if row.get('workspace') != 'clip_edit':
                continue
            existing = self.store.get(row['id'])['clip_editor']['source']
            if (existing.get('storage_mode') == 'linked' and existing.get('external_path') == str(path)
                    and existing['bytes'] == before.st_size and existing['mtime_ns'] == before.st_mtime_ns):
                if sha is None:
                    sha = digest(path, cancelled=cancelled or self.service.closing.is_set)
                if sha == existing['sha256']:
                    return self.view(row['id'])
        source = inspect_source(path,cancelled=cancelled)
        if sha is None:
            sha = digest(path, cancelled=cancelled or self.service.closing.is_set)
        after = path.stat()
        if (before.st_size,before.st_mtime_ns) != (after.st_size,after.st_mtime_ns):
            raise StudioError('Во время открытия исходник изменился. Повторите открытие.',409)
        p = self.store.create({'title':(title or path.stem)[:180], 'scene_count':1,'scene_duration':5})
        source.update(storage_mode='project_take' if parent else 'linked',name=path.name,
                      sha256=sha,bytes=after.st_size,mtime_ns=after.st_mtime_ns,
                      url=f'/api/clip-edits/{p["id"]}/source')
        if not parent:source['external_path']=str(path)
        p.update(workspace='clip_edit',plan_approved=True,plan='Правка выбранного участка внешнего видео.')
        from .author_context import request_id
        if not parent and request_id.get():p['clip_open_request_id'] = request_id.get()
        p['clip_editor']={'source':source,'selection':None,'messages':[],'agreement':None}
        if parent:p['clip_editor']['parent']=parent
        self.store.save(p,'clip_linked')
        return self.view(p['id'])

    def import_stream(self, reader, length, filename, *, cancelled=None, parent=None):
        if not isinstance(length, int) or length <= 0 or Path(filename).suffix.lower() not in ('.mp4','.mov','.mkv','.webm','.m4v'):
            raise StudioError('Выберите видео MP4, MOV, MKV или WebM.', 413)
        if shutil.disk_usage(self.store.root).free < length*3 + 1024**3:
            raise StudioError('Недостаточно места для исходника и полной исправленной версии.', 409)
        temp = self.store.root/'runtime/tmp'/('clip-import-'+uid()+Path(filename).suffix.lower())
        temp.parent.mkdir(parents=True,exist_ok=True)
        try:
            remaining=length;sha=hashlib.sha256()
            with temp.open('xb') as f:
                while remaining:
                    check_media_cancel(cancelled)
                    block=reader.read(min(1024*1024,remaining))
                    if not block: raise StudioError('Загрузка оборвалась. Выберите файл снова.',400)
                    f.write(block);sha.update(block);remaining-=len(block)
            source=inspect_source(temp,cancelled=cancelled)
            check_media_cancel(cancelled)
            p=self.store.create({'title':Path(filename).stem[:180], 'scene_count':1,'scene_duration':5})
            name=uid()+temp.suffix;assets=self.store.project_dir(p['id'])/'assets';assets.mkdir(exist_ok=True)
            target=assets/name;temp.replace(target)
            source.update(filename=name,name=Path(filename).name[:200],sha256=sha.hexdigest(),bytes=length,mtime_ns=target.stat().st_mtime_ns,
                          url=f'/media/{p["id"]}/assets/{name}')
            p.update(workspace='clip_edit',plan_approved=True,plan='Правка выбранного участка импортированного видео.')
            p['clip_editor']={'source':source,'selection':None,'messages':[],'agreement':None}
            if parent:p['clip_editor']['parent']=parent
            self.store.save(p,'clip_imported')
            return self.view(p['id'])
        finally:
            temp.unlink(missing_ok=True)

    def checked(self,project_id,payload,*,allow_trashed=False):
        p=self.service.checked(project_id,payload)
        if p.get('workspace')!='clip_edit':raise StudioError('Откройте проект правки участка.',409)
        if p.get('trashed_at') and not allow_trashed:raise StudioError('Сначала восстановите ролик из корзины.',409)
        return p

    def set_region(self, project_id, payload):
        from .edit_region import set_region
        return set_region(self, project_id, payload)

    def set_audio(self, project_id, payload):
        mode = audio_mode(payload.get('audio_mode'))
        with self.store.lock:
            p = self.checked(project_id, payload)
            state = p['clip_editor']
            if state.get('audio_mode', 'original') != mode:
                state['audio_mode'] = mode
                state['agreement'] = None
                state.pop('reference_agreement',None)
                self.store.save(p, 'clip_audio_choice')
            return self.view(project_id)

    def reference_role(self, project_id, payload):
        description = payload.get('description')
        if not isinstance(description, str) or len(description) > 1500:
            raise StudioError('Назначение файла должно быть короче 1500 знаков.')
        with self.store.lock:
            p = self.checked(project_id, payload)
            asset = next((a for a in p['references'] if a['id'] == payload.get('asset_id') and a['kind'] in ('image','video')), None)
            if asset is None:
                raise StudioError('Фотография не назначена этому ролику.', 404)
            roles = reference_roles(p)
            roles[asset['id']] = {'file': asset['name'], 'description': description.strip()}
            notes = p.get('notes', '')
            left, right = notes.find(ROLE_START), notes.find(ROLE_END, notes.find(ROLE_START))
            block = ROLE_START + json.dumps(roles, ensure_ascii=False) + ROLE_END
            p['notes'] = notes[:left] + block + notes[right+len(ROLE_END):] if left >= 0 and right >= 0 else notes + block
            self.store.invalidate_media_prompt(p)
            self.store.save(p, 'clip_reference_role')
            return self.view(project_id)

    def set_lora(self,project_id,payload):
        with self.store.lock:
            p = self.checked(project_id,payload)
            choice = {k:payload[k] for k in ('extra_lora','extra_lora_strength','extra_loras') if k in payload}
            if 'extra_lora' not in choice and 'extra_loras' not in choice:
                raise StudioError('Выберите LoRA или «Без LoRA».')
            validate_options({'generation':choice})
            from .lora_activation import scene_settings, context
            context(self.store.root, scene_settings(self.service.settings.get(), {'generation':choice}))
            p['clip_editor']['lora'] = choice
            p['clip_editor'].pop('prepared_prompt',None)
            self.store.save(p,'clip_lora')
            return self.view(project_id)

    def set_characters(self, project_id, payload):
        from .refmods import resolve_selection
        with self.store.lock:
            p = self.checked(project_id, payload)
            chosen = resolve_selection(self.service, payload.get('refmods'))
            if chosen != p['scenes'][0].get('refmods', []):
                p['scenes'][0]['refmods'] = chosen
                self.store.invalidate_media_prompt(p)
                self.store.save(p, 'clip_characters')
            return self.view(project_id)

    def view(self,project_id):
        p=self.store.get(project_id)
        if p.get('workspace')!='clip_edit':raise StudioError('Проект правки не найден.',404)
        state=copy.deepcopy(p['clip_editor']);state.pop('snapshot',None);state.pop('content_rect',None);state.pop('selection_cache',None)
        state['auto_color']=True
        state['references'] = photo_references(p)
        state['refmods'] = copy.deepcopy(p['scenes'][0].get('refmods', []))
        state['video_references'] = video_references(p)
        state['references_described_in_chat'] = references_described_in_chat(p)
        project_jobs=sorted((j for j in self.service.jobs.values() if j['project_id']==project_id),key=lambda j:j.get('created_at',''))
        jobs=[{k:j.get(k) for k in ('id','take_id','status','kind','message','progress','engine_prompt_completed','submitted','clip_prepare','clip_branch','result_project_id','result_take_id','analysis_path','analysis')} for j in project_jobs]
        for row, job in zip(jobs, project_jobs):
            recoverable = job.get('status') in ('failed', 'cancelled', 'interrupted')
            row['sample_recovery_available'] = recoverable and self.service.sample_recovery_available(job)
            row['partial_sampler_recovery'] = self.service.partial_sampler_recovery(job) if recoverable else []
            if job.get('clip_replacement') and job['status']=='completed' and not job.get('save_warning'):
                row['message']='Полный исправленный ролик готов к просмотру.'
        versions=[{'id':t['id'],'created_at':t['created_at'],'result':t['clip_result'],'face_refine':t.get('face_refine'),'feedback':t.get('edit_feedback','')} for t in p['scenes'][0]['takes'] if t.get('clip_result') and t['status']=='completed']
        resolution_mp=window_megapixels(state['source'],state.get('resolution_mp'))
        width,height=window_dimensions(state['source'],resolution_mp)
        if 'lora' not in state:
            settings=self.service.settings.get()
            state['lora']={key.removeprefix('h3_'):copy.deepcopy(value) for key,value in settings.items() if key in ('h3_extra_lora','h3_extra_lora_strength','h3_extra_loras')}
        state['generation']={'width':width,'height':height,'megapixels':width*height/1000000,
                             'seed':p['scenes'][0]['seed'], 'seed_mode':p['scenes'][0].get('seed_mode','fixed'),
                             'steps':state.get('generation_steps',FILMMAKER_PROFILE['steps']),
                             'resolution_mp':resolution_mp,
                             'needs_prepare':not bool(p['clip_editor'].get('snapshot'))}
        return {'id':p['id'],'title':p['title'],'revision':p['revision'],'trashed':bool(p.get('trashed_at')),**state,'jobs':jobs,'versions':versions,
                'screen_composite':copy.deepcopy(p.get('screen_composite')),'screen_composite_outputs':copy.deepcopy(p.get('screen_composite_outputs', [])),
                'music_mix':copy.deepcopy(p.get('music_mix')),'music_mix_outputs':copy.deepcopy(p.get('music_mix_outputs', []))}

    def select(self,project_id,payload):
        with self.store.lock:
            p=self.checked(project_id,payload)
            current=p['clip_editor'].get('selection')
            if current and window_matches(p['clip_editor']['source'],p['clip_editor'].get('snapshot'),p['clip_editor'].get('resolution_mp')) and all(type(payload.get(k)) in (int,float) and abs(current[k]-payload[k])<0.000001 for k in ('start','end')):
                return {'unchanged':True}
            return self.service.launch(p,'prepare',self.select_worker,extra={
                'clip_prepare':True,'range_start':payload.get('start'),'range_end':payload.get('end')})

    def select_worker(self,job):
        cancelled=lambda:self.service.cancel_events[job['id']].is_set() or self.service.closing.is_set()
        snapshot=None;created=False;published=False
        try:
            p=self.store.get(job['project_id']);state=p['clip_editor']
            job.update(message='Подготавливаем выбранный участок; генерация не запускается.')
            self.service.persist_job(job)
            selection=select_range(source_path(self.store,p,verify_identity=True,cancelled=cancelled),state['source'],job['range_start'],job['range_end'],cancelled=cancelled)
            cached=state.get('selection_cache',{}).get(selection['signature'])
            if cached and window_matches(state['source'],cached['snapshot'],state.get('resolution_mp')):
                snapshot,rect=cached['snapshot'],cached['content_rect']
            else:
                snapshot,rect=extract_window(self.store,p,selection,cancelled=cancelled,megapixels=state.get('resolution_mp'));created=True
            with self.store.lock:
                check_media_cancel(cancelled)
                current=self.store.get(p['id'])
                current['clip_editor'].update(selection=selection,snapshot=snapshot,content_rect=rect,agreement=None)
                current['clip_editor'].pop('reference_agreement',None)
                current['clip_editor'].setdefault('selection_cache',{})[selection['signature']]={'snapshot':snapshot,'content_rect':rect}
                current['status']='scenes'
                self.store.save(current,'clip_range_selected')
                published=True
                self.service.finish(job,'completed','Участок готов к обсуждению.')
        except MediaCancelled:
            self.service.finish(job,'cancelled','Подготовка участка остановлена. Предыдущее выделение сохранено.')
        finally:
            if created and not published and snapshot:
                self.remove_prepared_window(job['project_id'],snapshot)

    def remove_prepared_window(self,project_id,snapshot):
        source=snapshot['_take_edit']
        folder=self.store.project_dir(project_id)
        filenames=[source['asset_id']+'.mp4',source['asset_id']+'.json']
        filenames.extend(item['asset_id']+'.jpg' for item in snapshot.get('_edit_review_images',[]))
        context = snapshot.get('_edit_boundary_context',{})
        for asset in (context.get('before'),context.get('after')):
            if asset:filenames.extend((asset['filename'],asset['id']+'.json'))
        for name in filenames:
            contained(folder/'assets',name).unlink(missing_ok=True)
        path=contained(folder/'takes',source['take_id'])
        if path.is_dir() and not path.is_symlink() and not getattr(path,'is_junction',lambda:False)():
            shutil.rmtree(path)

    def storage_info(self,project_id):
        p=self.store.get(project_id)
        if p.get('workspace')!='clip_edit':raise StudioError('Ролик не найден.',404)
        folder=self.store.project_dir(project_id);total=0
        import os
        for base,dirs,files in os.walk(folder,followlinks=False):
            dirs[:]=[d for d in dirs if not (Path(base)/d).is_symlink() and not getattr(Path(base)/d,'is_junction',lambda:False)()]
            for name in files:
                path=Path(base)/name
                if not path.is_symlink():
                    try:total+=path.stat().st_size
                    except FileNotFoundError:pass
        return {'bytes':total,'free_bytes':shutil.disk_usage(self.store.root).free}

    def new_discussion(self,project_id,payload):
        with self.store.lock:
            p=self.checked(project_id,payload);state=p['clip_editor']
            if state['messages']:
                state.setdefault('discussions',[]).append({'at':now(),'messages':state['messages'],'agreement':state.get('agreement')})
            state['messages']=[];state['agreement']=None
            state.pop('reference_agreement',None)
            p['status']='scenes'
            self.store.save(p,'clip_new_discussion')
            return self.view(project_id)

    def branch(self,project_id,payload):
        with self.store.lock:
            p=self.checked(project_id,payload)
            take=next((t for t in p['scenes'][0]['takes'] if t['id']==payload.get('take_id') and t['status']=='completed' and t.get('clip_result')),None)
            if not take:raise StudioError('Выберите готовую полную версию.',409)
            return self.service.launch(p,'prepare',self.branch_worker,extra={'clip_branch':True,'source_take_id':take['id']})

    def branch_worker(self,job):
        cancelled=lambda:self.service.cancel_events[job['id']].is_set() or self.service.closing.is_set()
        source=contained(self.store.project_dir(job['project_id']),f"takes/{job['source_take_id']}/full-video.mp4")
        title=self.store.get(job['project_id'])['title']+' · продолжение'
        try:
            result=self.import_path(str(source),title=title,cancelled=cancelled,
                parent={'project_id':job['project_id'],'take_id':job['source_take_id']})
            with self.store.lock:
                original=self.store.get(job['project_id'])
                branch=self.store.get(result['id'])
                branch['scenes'][0]['refmods']=copy.deepcopy(original['scenes'][0].get('refmods', []))
                if 'lora' in original['clip_editor']:
                    branch['clip_editor']['lora']=copy.deepcopy(original['clip_editor']['lora'])
                self.store.save(branch,'clip_branch_settings')
                job['result_project_id']=result['id']
                self.service.finish(job,'completed','Создана новая ветка без копирования полного ролика; прежние правки сохранены.')
        except MediaCancelled:
            self.service.finish(job,'cancelled','Создание ветки остановлено.')

    def delete(self,project_id,payload):
        # This endpoint is invoked only by the explicit permanent-delete dialog.
        with self.store.lock:
            p=self.checked(project_id,payload,allow_trashed=True)
            if not p.get('trashed_at') or payload.get('confirm_title')!=p['title']:
                raise StudioError('Сначала переместите ролик в корзину и введите его название.',409)
            for row in [*self.store.list(),*self.store.list(trashed=True)]:
                if row['id']==project_id or row.get('workspace')!='clip_edit':continue
                child=self.store.get(row['id'])
                if child['clip_editor'].get('parent',{}).get('project_id')==project_id:
                    raise StudioError('На этот ролик ссылается другая ветка. Сначала удалите зависимую ветку.',409)
            jobs=[j for j in self.service.jobs.values() if j['project_id']==project_id]
            if any(j['status'] in ('queued','running','cancelling') or
                   j['status']=='interrupted' and j.get('submitted') and not j.get('engine_prompt_completed')
                   for j in jobs):
                raise StudioError('Сначала завершите или восстановите задания этого ролика.',409)
            folder=self.store.project_dir(project_id)
            from .trash import dependent_project, raw_queue_uses_folder
            if raw_queue_uses_folder(self.service,folder,project_id):
                raise StudioError('Файлы проекта используются заданием движка. Дождитесь завершения.',409)
            dependent=dependent_project(self.store,project_id,folder,self.service)
            if dependent:
                raise StudioError('Видео используется проектом «'+str(dependent.get('title',''))+'». Сначала сохраните или переподключите его исходник.',409)
            from .project_recovery_cleanup import cleanup
            cleanup(self.service, project_id)
            # Reject links before recursive deletion, including the project itself.
            for path in [folder,*folder.rglob('*')]:
                if path.is_symlink() or getattr(path,'is_junction',lambda:False)():
                    raise StudioError('В папке есть ссылка. Автоматическое удаление остановлено.',409)
            if folder.resolve().parent not in (self.store.projects.resolve(), self.store.named_projects.resolve()):
                raise StudioError('Папка выходит за пределы проектов.',403)
            from .deletion_guard import project_deletion_lease
            from .deferred_deletion import DeletionBusy, schedule, location
            try:
                with project_deletion_lease(self.service,project_id,folder):
                    shutil.rmtree(folder)
            except DeletionBusy:
                return schedule(self.service,p,folder)
            location(self.store.root,project_id).unlink(missing_ok=True)
            for j in jobs:
                (self.store.data/'jobs'/(j['id']+'.json')).unlink(missing_ok=True)
                self.service.jobs.pop(j['id'],None);self.service.cancel_events.pop(j['id'],None)
            return {'deleted':True}

    def chat(self,project_id,payload):
        with self.store.lock:
            p=self.checked(project_id,payload);state=p['clip_editor']
            text=payload.get('message')
            if not state.get('selection'):raise StudioError('Сначала выберите участок 2–15 секунд.',409)
            if not isinstance(text,str) or not text.strip() or len(text)>10000:raise StudioError('Напишите замечание или ответ до 10 000 знаков.')
            state['messages'].append({'role':'user','text':text.strip(),'at':now(),'selection':state['selection']['signature']})
            state['agreement']=None
            state.pop('reference_agreement',None)
            state.pop('prepared_prompt',None)
            self.store.save(p,'clip_message')
            return self.service.launch(p,'rewrite',self.chat_worker,0,{'clip_chat':True})

    def chat_worker(self,job):
        p=self.store.get(job['project_id']);state=p['clip_editor']
        cancelled=self.service.cancel_events[job['id']].is_set
        snapshot = compose_edit_snapshot(p, state['snapshot'], self.store)
        snapshot['_edit_audio_mode'] = state.get('audio_mode', 'original')
        result=self.service.planner.clip_dialog(snapshot,state['selection'],state['messages'],cancelled)
        with self.store.lock:
            if cancelled():self.service.finish(job,'cancelled','Ответ остановлен; видео не запускалось.');return
            current=self.store.get(p['id']);cs=current['clip_editor']
            if cs['selection']['signature']!=state['selection']['signature']:raise StudioError('Участок изменился. Повторите обсуждение.',409)
            if reference_fingerprint(current) != snapshot['_edit_reference_fingerprint']:
                raise StudioError('Фотографии или их роли изменились. Повторите обсуждение.', 409)
            cs['messages'].append({'role':'assistant','text':result['reply']+('\n'+result['question'] if result['question'] else ''),'at':now(),'selection':cs['selection']['signature']})
            cs['agreement']={**result,'selection':cs['selection']['signature'],'conversation':digest_json(cs['messages']),
                             'audio_mode':cs.get('audio_mode','original'), 'references':snapshot['_edit_reference_fingerprint']}
            self.store.save(current,'clip_reply')
        if result['ready'] and not result['question']:
            agreement=cs['agreement']
            snapshot['_take_edit']['audio_mode']=cs.get('audio_mode','original')
            snapshot['_edit_agreement']={'plan':agreement,'messages':cs['messages'],'original_window':cs['selection']}
            job['message']='Правка согласована. Сценарист готовит промпт для MiniMax…'
            self.service.persist_job(job)
            prepared=self.service.planner.edit_take(snapshot,0,agreement['change'],cancelled=cancelled)
            with self.store.lock:
                if cancelled():self.service.finish(job,'cancelled','Подготовка промпта остановлена; видео не запускалось.');return
                current=self.store.get(p['id']);cs=current['clip_editor']
                if cs.get('agreement')!=agreement:raise StudioError('Правка изменилась во время подготовки промпта.',409)
                if not references_match(agreement, current):
                    raise StudioError('Фотографии или их роли изменились во время подготовки.', 409)
                cs['prepared_prompt']={'prompt':prepared['prompt'],'agreement':copy.deepcopy(agreement)}
                self.store.save(current,'clip_prompt_ready')
        self.service.finish(job,'completed','Промпт готов. Нажмите «ЖЖОМ».' if result['ready'] and not result['question'] else 'Сценарист ждёт вашего ответа.')

    def prepare_external(self, project_id, payload):
        """Bind an external author's exact prompt to the current range and roles."""
        from .media_inputs import input_contract
        from .h3_prompt import validate_h3_prompt
        with self.store.lock:
            p = self.checked(project_id, payload)
            state = p['clip_editor']
            if not state.get('snapshot') or not state.get('selection'):
                raise StudioError('Сначала выберите участок и дождитесь его подготовки.', 409)
            change, prompt = payload.get('change'), payload.get('prompt')
            if not isinstance(change, str) or not change.strip() or len(change) > 20000:
                raise StudioError('Опишите правку текстом до 20000 знаков.')
            snapshot = compose_edit_snapshot(p, state['snapshot'], self.store)
            inputs = input_contract(snapshot, 0)
            prompt = validate_h3_prompt(prompt, **{k: inputs[k] for k in ('picture_count', 'video_count', 'audio_count', 'h3_mode')})
            state['messages'].append({'role': 'user', 'text': change, 'selection': state['selection']['signature']})
            agreement = {'ready': True, 'question': '', 'change': change,
                         'selection': state['selection']['signature'], 'conversation': digest_json(state['messages']),
                         'audio_mode': state.get('audio_mode', 'original'), 'references': reference_fingerprint(p)}
            state['agreement'] = agreement
            state.pop('reference_agreement', None)
            state['prepared_prompt'] = {'prompt': prompt, 'agreement': copy.deepcopy(agreement), 'author': 'external_agent'}
            self.store.save(p, 'agent_clip_prompt_ready')
            return self.view(project_id)

    def apply(self,project_id,payload, *, external_author=False):
        with self.store.lock:
            p=self.checked(project_id,payload);state=p['clip_editor'];agreement=state.get('agreement') or state.get('reference_agreement')
            if external_author:
                prepared = state.get('prepared_prompt') or {}
                if not agreement or prepared.get('author') != 'external_agent' or prepared.get('agreement') != agreement or not prepared.get('prompt'):
                    raise StudioError('Подготовьте актуальный промпт агента для этого участка.', 409)
            prepared=state.get('prepared_prompt')
            previous=agreement
            latest=next((m.get('text') for m in reversed(state['messages']) if m['role']=='user'),'')
            changed_chat=agreement and agreement.get('conversation')!=digest_json(state['messages'])
            change=payload.get('change') or (latest if changed_chat else (agreement or {}).get('change')) or latest
            if not change.strip():raise StudioError('Опишите, что изменить в выбранном участке.')
            agreement={**(agreement or {}),'ready':True,'question':'','change':change,
                'selection':state['selection']['signature'],'conversation':digest_json(state['messages']),
                'audio_mode':state.get('audio_mode','original'),'references':reference_fingerprint(p)}
            if (change!=(previous or {}).get('change') or (previous or {}).get('selection')!=agreement['selection']
                    or (previous or {}).get('references',agreement['references'])!=agreement['references']):
                state.pop('prepared_prompt',None)
            elif prepared and prepared.get('agreement')==previous:
                prepared['agreement']=copy.deepcopy(agreement)
            state['agreement']=agreement
            reference_update=False
            from .face_refine import enabled
            face_refine = enabled(payload.get('face_refine', False))
            auto_color = True
            steps = payload.get('steps',state.get('generation_steps',FILMMAKER_PROFILE['steps']))
            if type(steps) is not int:
                raise StudioError('Число шагов: целое число от 1 до 10000.')
            validate_options({'steps':steps})
            resolution_mp = window_megapixels(state['source'],payload.get('resolution_mp',state.get('resolution_mp')))
            mode = audio_mode(state.get('audio_mode', 'original'))
            source_path(self.store,p)
            if state['source']['duration'] <= 300:
                check_output_space(self.store,state['source'])
            snapshot=compose_edit_snapshot(p, state['snapshot'], self.store)
            if reference_update:
                state['agreement'] = agreement
                state.pop('prepared_prompt',None)
                state.pop('reference_agreement',None)
                self.store.save(p,'clip_reference_reprepare')
            snapshot['scenes'][0]['steps'] = steps
            from .seed_options import validate as validate_seed
            seed=payload.get('seed',p['scenes'][0]['seed'])
            seed_mode=payload.get('seed_mode',p['scenes'][0].get('seed_mode','fixed'))
            validate_seed(seed,seed_mode)
            snapshot['scenes'][0].update(seed=seed,seed_mode=seed_mode)
            p['scenes'][0].update(seed=seed,seed_mode=seed_mode)
            snapshot['_edit_audio_mode'] = mode
            snapshot['_take_edit']['audio_mode'] = mode
            snapshot['_edit_agreement']={'plan':agreement,'messages':state['messages'],'original_window':state['selection']}
            prepared=state.get('prepared_prompt')
            if prepared and prepared.get('agreement')==agreement:
                from .h3_prompt import validate_h3_prompt
                from .media_inputs import input_contract
                inputs = input_contract(snapshot, 0)
                try:
                    previous_context = state['snapshot'].get('_edit_boundary_context') or {}
                    current_context = snapshot.get('_edit_boundary_context') or {}
                    context_changed = previous_context.get('policy') != current_context.get('policy')
                    if context_changed and not external_author:
                        raise StudioError('Контекст правки изменился.',409)
                    if context_changed:
                        validate_h3_prompt(prepared['prompt'], **{k:inputs[k] for k in ('picture_count','video_count','audio_count','h3_mode')})
                except StudioError:
                    if external_author:
                        raise StudioError('Состав видеореференсов изменился. Прочитайте inputs и подготовьте промпт для текущего ролика.',409)
                    state.pop('prepared_prompt',None)
                    self.store.save(p,'clip_prompt_contract_changed')
                else:
                    snapshot['_prepared_edit_prompt']=prepared['prompt']
            if external_author:
                snapshot['_external_author'] = True
            if state.get('auto_color') is not auto_color or state.get('generation_steps') != steps or state.get('resolution_mp') != resolution_mp:
                state['auto_color']=auto_color
                state['generation_steps']=steps
                state['resolution_mp']=resolution_mp
                self.store.save(p,'clip_generation_choices')
            return self.service.launch(p,'rewrite',self.apply_worker,0,
                {'face_refine':face_refine,'video_edit':True,'edit_snapshot':snapshot,'feedback':agreement['change'],
                 'reviewed_take_id':snapshot['_take_edit']['take_id'],
                 'clip_replacement':{'source':state['source'],'selection':state['selection'],'content_rect':state['content_rect'],'agreement':agreement,'audio_mode':mode,'auto_color':auto_color,'resolution_mp':resolution_mp}})

    def apply_worker(self,job):
        """Resize the same agreed interval before sampling, without another writer call."""
        replacement=job['clip_replacement'];old=job['edit_snapshot'];snapshot=None;published=False
        cancelled=lambda:self.service.cancel_events[job['id']].is_set() or self.service.closing.is_set()
        try:
            check_media_cancel(cancelled)
            self.service.ensure_engine(job)
            if not window_matches(replacement['source'],old,replacement.get('resolution_mp')):
                job['message']='Подготавливаем участок в выбранном разрешении…'
                self.service.persist_job(job)
                p=self.store.get(job['project_id'])
                snapshot,rect=extract_window(self.store,p,replacement['selection'],cancelled=cancelled,megapixels=replacement.get('resolution_mp'))
                with self.store.lock:
                    check_media_cancel(cancelled)
                    current=self.store.get(p['id']);state=current['clip_editor']
                    if state['selection']['signature']!=replacement['selection']['signature'] or state['source']!=replacement['source']:
                        raise StudioError('Исходник или участок изменился; повторите запуск.',409)
                    state.update(snapshot=copy.deepcopy(snapshot),content_rect=rect)
                    if snapshot.get('_edit_boundary_context') and not old.get('_edit_boundary_context') and not old.get('_edit_region'):
                        state.pop('prepared_prompt',None)
                    state.setdefault('selection_cache',{})[state['selection']['signature']]={'snapshot':copy.deepcopy(snapshot),'content_rect':rect}
                    self.store.save(current,'clip_resolution_prepared');published=True
                    snapshot = compose_edit_snapshot(old, snapshot, self.store)
                    snapshot['scenes'][0]['steps']=old['scenes'][0]['steps']
                    for key in ('_replay_profile','generation','seed','seed_mode'):
                        if key in old['scenes'][0]:snapshot['scenes'][0][key]=copy.deepcopy(old['scenes'][0][key])
                    for key in ('_edit_audio_mode','_edit_agreement','_prepared_edit_prompt','_external_author'):
                        if key=='_prepared_edit_prompt' and snapshot.get('_edit_boundary_context') and not old.get('_edit_boundary_context') and not old.get('_edit_region'):continue
                        if key in old:snapshot[key]=copy.deepcopy(old[key])
                    snapshot['_take_edit']['audio_mode']=replacement['audio_mode']
                    job['edit_snapshot']=snapshot;job['reviewed_take_id']=snapshot['_take_edit']['take_id']
                    replacement['content_rect']=rect
                    self.service.persist_job(job)
            check_media_cancel(cancelled)
            self.service.edit_take_worker(job)
        except MediaCancelled:
            self.service.finish(job,'cancelled','Подготовка разрешения остановлена. Исходник и согласованная правка сохранены.')
        finally:
            if snapshot and not published:self.remove_prepared_window(job['project_id'],snapshot)
