"""Portable media assets and explicit H3 input roles (no GPU imports)."""
from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
import time
from pathlib import Path

from .storage import StudioError, atomic_json, contained, identifier, uid

MODES = ('standard', 'keyframes', 'intro', 'outro')
SLOTS = ('first_frame', 'last_frame', 'source_video')
APP_ROOT = Path(__file__).resolve().parents[1]
EXTENSIONS = {'.png', '.jpg', '.jpeg', '.webp', '.mp4', '.mov', '.mkv', '.webm', '.avi', '.m4v', '.wav', '.mp3', '.flac', '.m4a', '.ogg'}
IMAGE_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.webp'}
INPUT_OPTIONS = ['-protocol_whitelist', 'file,pipe', '-format_whitelist',
                 'image2,png_pipe,jpeg_pipe,webp_pipe,mov,matroska,webm,avi,wav,mp3,flac,ogg']
MAX_UPLOAD_BYTES = 256 * 1024 * 1024


def upload_digest(content):
    if isinstance(content, Path):
        with content.open('rb') as source:
            return hashlib.file_digest(source, 'sha256').hexdigest()
    if hasattr(content, 'row'):
        return content.row['sha256']
    return hashlib.sha256(content).hexdigest()


def validate_asset(asset, kind=None):
    if not isinstance(asset, dict) or asset.get('kind') not in ('image', 'video', 'audio'):
        raise StudioError('Некорректное медиа.')
    identifier(asset.get('id'))
    filename = asset.get('filename')
    if not isinstance(filename, str) or '/' in filename or '\\' in filename or Path(filename).suffix.lower() not in EXTENSIONS:
        raise StudioError('Некорректное имя медиа.')
    identifier(Path(filename).stem)
    if kind and asset['kind'] != kind:
        raise StudioError('Медиа не соответствует назначению.')


def validate_references(refs):
    if not isinstance(refs, list):
        raise StudioError('Референсы должны быть списком.')
    seen, counts, scoped = set(), {'image': 0, 'video': 0, 'audio': 0}, {}
    for asset in refs:
        validate_asset(asset)
        if asset['id'] in seen:
            raise StudioError('Референс назначен дважды.')
        seen.add(asset['id'])
        scope = asset.get('motion_scene_id') or asset.get('reference_scene_id')
        group = scoped.setdefault(scope, {'image':0,'video':0,'audio':0}) if scope else counts
        group[asset['kind']] += 1
    limits = {'image':9,'video':3,'audio':3}
    if any(counts[k] > limits[k] for k in limits) or any(
            counts[k] + group[k] > limits[k] for group in scoped.values() for k in limits):
        raise StudioError('На фильм: до 9 изображений, до 3 видео и до 3 аудиореференсов.')


def upload_asset(store, project_id, revision, content, filename, purpose, scene_index=None,
                 original_content=None, original_name=None, crop=None, replace_asset_id=None, upload_id=None, description=None,
                 frame_fit=None, video_edit=None, video_prepared=None, video_original=None, motion_scene_id=None, reference_scene_id=None):
    if purpose not in ('reference', *SLOTS):
        raise StudioError('Неизвестное назначение медиа.')
    from .input_library import InputAsset
    library_source = isinstance(content, InputAsset)
    library_original = content if library_source else None
    if library_source and (video_edit is not None or frame_fit is not None):
        content = content.path if video_edit is not None else content.path.read_bytes()
        library_source = False
    disk_video = isinstance(content, Path) and video_edit is not None
    disk_source = isinstance(content, Path) and purpose == 'source_video' and video_edit is None
    if not (library_source or disk_video or disk_source) and (not isinstance(content, bytes) or not content or len(content) > MAX_UPLOAD_BYTES):
        raise StudioError('Пустой файл или файл больше 256 МиБ.', 413)
    if description is not None and (not isinstance(description,str) or len(description)>1500):
        raise StudioError('Назначение файла должно быть короче 1500 знаков.')
    preparation = video_prepared
    source_video = None
    if video_edit is not None:
        if purpose != 'reference' or crop is not None or original_content is not None:
            raise StudioError('Обрезка видео применяется к видеореференсу.')
        from .video_reference import prepare_bytes, prepare_path
        source_video = (library_original if library_original is not None else content, filename)
        content, preparation = (prepare_path(store.root, content, video_edit) if disk_video else
                                prepare_bytes(store.root, content, filename, video_edit))
        preparation['source_name'] = Path(filename).name
        filename = Path(filename).stem + '-reference.mp4'
    if upload_id is not None:
        identifier(upload_id)
    with store.lock:
        existing = store.get(project_id)
        if existing.get('workspace') == 'clip_edit':
            # Validate even idempotent retries before accepting an assignment.
            store.media_project(project_id, revision)
            if (purpose != 'reference' or scene_index is not None or
                    (Path(filename).suffix.lower() not in IMAGE_EXTENSIONS and not preparation) or
                    crop is not None or original_content is not None or original_name is not None or
                    (replace_asset_id is not None and not preparation)):
                raise StudioError('Для правки участка загрузите исходную фотографию как референс, без обрезки или замены кадра.', 415)
        if upload_id:
            existing=store.get(project_id)
            candidates=list(existing['references'])
            for scene in existing['scenes']:
                candidates.extend(a for a in scene.get('media',{}).values() if a)
            previous_upload=next((a for a in candidates if a.get('upload_id')==upload_id),None)
            if previous_upload:
                if (previous_upload.get('upload_sha256')!=upload_digest(content) or previous_upload.get('upload_purpose')!=purpose or previous_upload.get('upload_scene_index')!=scene_index or
                    previous_upload.get('motion_scene_id')!=motion_scene_id or previous_upload.get('reference_scene_id')!=reference_scene_id):
                    raise StudioError('Этот номер загрузки уже относится к другому файлу.',409)
                return previous_upload
        project = store.media_project(project_id, revision)
        scoped_id = motion_scene_id or reference_scene_id
        if (motion_scene_id and reference_scene_id) or (scoped_id and (purpose != 'reference' or not any(s.get('id') == scoped_id for s in project['scenes']))):
            raise StudioError('Сцена референса не найдена.', 409)
        geometry = None
        aspect_changed = False
        if frame_fit is not None:
            if purpose not in ('first_frame', 'last_frame') or crop or original_content or replace_asset_id or upload_id:
                raise StudioError('frame_fit применяется только к загрузке первого/последнего кадра без crop/upload_id.')
            if type(scene_index) is not int or not 0 <= scene_index < len(project['scenes']):
                raise StudioError('Укажите существующую сцену.')
            from .frame_geometry import prepare_frame
            prepared, aspect, geometry = prepare_frame(store.root, content, filename, project['aspect_ratio'], frame_fit)
            if aspect != project['aspect_ratio']:
                from .resolution import matches_aspect
                others = [a for i, s in enumerate(project['scenes']) for role, a in s.get('media', {}).items()
                          if a and role in ('first_frame', 'last_frame') and (i != scene_index or role != purpose)]
                if any(s.get('takes') for s in project['scenes']) or any(not matches_aspect(a['width'], a['height'], aspect) for a in others):
                    raise StudioError('Формат исходника конфликтует с другими кадрами или готовыми дублями. Создайте новый проект либо явно подготовьте crop/pad.', 409)
                project['aspect_ratio'] = aspect
                aspect_changed = True
            original_content, original_name = library_original if library_original is not None else content, filename
            content, filename = prepared, Path(filename).stem + '-frame.png'
        if purpose != 'reference':
            if type(scene_index) is not int or not 0 <= scene_index < len(project['scenes']):
                raise StudioError('Укажите существующую сцену.')
        elif scene_index is not None:
            raise StudioError('Общий референс не назначается отдельной сцене.')
        previous = None
        if replace_asset_id:
            candidates = project['references'] if purpose == 'reference' else [project['scenes'][scene_index].get('media', {}).get(purpose)]
            previous = next((a for a in candidates if a and a['id'] == replace_asset_id), None)
            expected_kind = 'video' if preparation else 'image'
            if not previous or previous['kind'] != expected_kind:
                raise StudioError('Файл уже заменён. Откройте обрезку заново.', 409)
            if purpose == 'reference':
                # Recropping/retrimming is an edit, never an implicit change of scope.
                prior = previous.get('motion_scene_id'), previous.get('reference_scene_id')
                if scoped_id and prior != (motion_scene_id, reference_scene_id):
                    raise StudioError('Область референса изменилась. Откройте его заново.', 409)
                motion_scene_id, reference_scene_id = prior
        if crop is not None:
            if not isinstance(crop, dict) or crop.get('aspect_ratio') != project['aspect_ratio']:
                raise StudioError('Формат фильма изменился. Подтвердите обрезку заново.', 409)
            for key in ('x', 'y', 'width', 'height'):
                value = crop.get(key)
                if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 1:
                    raise StudioError('Некорректная рамка обрезки.')
            if min(crop['width'], crop['height']) <= 0 or crop['x'] + crop['width'] > 1.000001 or crop['y'] + crop['height'] > 1.000001:
                raise StudioError('Рамка выходит за границы изображения.')
        elif (original_content is not None or previous) and geometry is None and not preparation:
            raise StudioError('Подтвердите рамку обрезки.')
        original = (previous.get('original') or previous) if previous else None
        if original_content is not None:
            if previous or not original_content or len(original_content) > MAX_UPLOAD_BYTES:
                raise StudioError('Некорректный исходник изображения.')
            original = import_asset(store, project, original_content, original_name, 'first_frame')
        if crop is not None and not original:
            raise StudioError('Для повторной обрезки нужен исходник.')
        # Replacement must also work when all reference slots are occupied.
        import_project = dict(project, references=[a for a in project['references']
            if (not previous or a['id'] != previous['id'])
            and (not (a.get('motion_scene_id') or a.get('reference_scene_id')) or (a.get('motion_scene_id') or a.get('reference_scene_id')) == (motion_scene_id or reference_scene_id))])
        if preparation:
            import_project['_prepared_video_reference'] = True
            if source_video:
                video_original = import_asset(store, import_project, source_video[0], source_video[1], 'source_video')
        try:
            asset = import_asset(store, import_project, content, filename, purpose)
        except Exception:
            # A failed prepared import must not strand a gigabyte-sized source.
            # Only the original created by this request belongs to this cleanup.
            if source_video and video_original:
                folder = store.project_dir(project_id) / 'assets'
                for name in (video_original['filename'], video_original['id']+'.json',
                             video_original['id']+'-preview.jpg'):
                    contained(folder, name).unlink(missing_ok=True)
            raise
        if preparation:
            asset['video_reference'] = preparation
            asset['reference_role'] = preparation['role']
            if video_original:
                asset['original'] = video_original
        if geometry is not None:
            asset.update(original=original, frame_geometry=geometry)
        if crop is not None:
            aw, ah = map(int, project['aspect_ratio'].split(':'))
            if asset['kind'] != 'image' or abs(asset['width'] * ah - asset['height'] * aw) > max(aw, ah):
                raise StudioError('Обрезанный кадр не соответствует формату фильма.')
            asset.update(original=original, crop=crop)
            atomic_json(store.project_dir(project_id) / 'assets' / (asset['id'] + '.json'), asset)
        if purpose == 'reference':
            if motion_scene_id is not None:
                target = next((s for s in project['scenes'] if s.get('id') == motion_scene_id), None)
                if target is None or asset['kind'] != 'video':
                    raise StudioError('Сцена видеореференса не найдена.', 409)
                asset['motion_scene_id'] = motion_scene_id
                if target.get('generation_mode') != 'standard':
                    target['keyframe_model'] = 'ref2va'
            if reference_scene_id is not None:
                target = next((s for s in project['scenes'] if s.get('id') == reference_scene_id), None)
                if target is None:
                    raise StudioError('Сцена референса не найдена.', 409)
                asset['reference_scene_id'] = reference_scene_id
                if target.get('generation_mode') != 'standard':
                    target['keyframe_model'] = 'ref2va'
            project['reference_workspace'] = True
            if previous:
                project['references'][project['references'].index(previous)] = asset
                # Role descriptions are keyed by immutable asset id in the notes block.
                project['notes'] = project.get('notes', '').replace('"' + previous['id'] + '"', '"' + asset['id'] + '"')
            else:
                project['references'].append(asset)
            scoped_id = motion_scene_id or reference_scene_id
            target_index = next((i for i, s in enumerate(project['scenes']) if s.get('id') == scoped_id), None) if scoped_id is not None else None
            store.invalidate_media_prompt(project, target_index)
        else:
            project['scenes'][scene_index].setdefault('media', {})[purpose] = asset
            store.invalidate_media_prompt(project, None if aspect_changed else scene_index)
        if upload_id:
            asset.update(upload_id=upload_id,upload_sha256=upload_digest(content),upload_purpose=purpose,upload_scene_index=scene_index)
        if description is not None and purpose=='reference':
            # Commit attachment and its writer role together, before replying.
            start='\n[Роли файлов Studio]\n';end='\n[/Роли файлов Studio]'
            notes=project.get('notes','');left=notes.find(start);right=notes.find(end,left)
            try:roles=json.loads(notes[left+len(start):right]) if left>=0 and right>=0 else {}
            except ValueError:roles={}
            if not isinstance(roles,dict):roles={}
            roles[asset['id']]={'file':asset['name'],'description':description.strip()}
            block=start+json.dumps(roles,ensure_ascii=False)+end
            project['notes']=notes[:left]+block+notes[right+len(end):] if left>=0 and right>=0 else notes+block
        atomic_json(store.project_dir(project_id)/'assets'/(asset['id']+'.json'),asset)
        store.validate_project(project)
        store.save(project, 'media_uploaded')
        return asset


class MediaCancelled(StudioError):
    def __init__(self):
        super().__init__('Сборка остановлена; сгенерированный дубль сохранён.', 409)


def check_media_cancel(cancelled):
    if cancelled and cancelled():
        raise MediaCancelled()


def run_media(args, *, timeout=180, root=APP_ROOT, cancelled=None):
    check_media_cancel(cancelled)
    env = os.environ.copy()
    temporary = Path(root) / 'runtime' / 'tmp'
    temporary.mkdir(parents=True, exist_ok=True)
    env.update(TMP=str(temporary), TEMP=str(temporary))
    try:
        command = [str(APP_ROOT / 'runtime/bin' / args[0]), *map(str, args[1:])]
        options = dict(stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=root,
                       env=env, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if cancelled is None:
            result = subprocess.run(command, timeout=timeout, **options)
        else:
            with subprocess.Popen(command, **options) as process:
                deadline = time.monotonic() + timeout
                try:
                    while True:
                        check_media_cancel(cancelled)
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise subprocess.TimeoutExpired(command, timeout)
                        try:
                            stdout, stderr = process.communicate(timeout=min(0.2, remaining))
                            break
                        except subprocess.TimeoutExpired:
                            continue
                    check_media_cancel(cancelled)
                    result = subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
                finally:
                    # Reap only this call's child before acknowledging cancellation.
                    if process.poll() is None:
                        process.terminate()
                        try:
                            process.communicate(timeout=2)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.communicate()
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise StudioError('Обработка медиа недоступна или превысила время ожидания.', 415) from exc
    if result.returncode:
        raise StudioError('Не удалось прочитать или обработать медиафайл. Проверьте формат и целостность файла.', 415)
    return result.stdout


def probe(path, *, cancelled=None):
    data = run_media(['ffprobe.exe', '-v', 'error', *INPUT_OPTIONS, '-show_streams', '-show_format', '-of', 'json', path], timeout=30, cancelled=cancelled)
    try:
        metadata = json.loads(data)
        if not isinstance(metadata, dict) or not isinstance(metadata.get('streams'), list):
            raise ValueError()
        return metadata
    except (ValueError, UnicodeDecodeError) as exc:
        raise StudioError('Не удалось прочитать метаданные медиа.', 415) from exc


def asset_path(store, project_id, asset):
    from .storage import read_json
    aid = asset.get('id') or Path(asset['filename']).stem
    meta = asset if asset.get('input_path') else read_json(store.project_dir(project_id) / 'assets' / (identifier(aid) + '.json'), asset)
    if meta.get('input_path'):
        return contained(contained(store.root, 'Input'), meta['input_path'])
    return contained(store.project_dir(project_id) / 'assets', asset['filename'])


def import_asset(store, project, content, filename, purpose):
    from .input_library import InputAsset, attach, publish
    if isinstance(content, InputAsset):
        return attach(store, project, content, purpose)
    extension = Path(filename).suffix.lower()
    if extension not in EXTENSIONS:
        raise StudioError('Поддерживаются PNG/JPEG/WebP, MP4/MOV/MKV/WebM и WAV/MP3/FLAC/M4A/OGG.', 415)
    asset_id = uid()
    folder = store.project_dir(project['id']) / 'assets'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (asset_id + extension)
    digest = hashlib.sha256()
    size = 0
    try:
        with path.open('xb') as handle:
            if isinstance(content, Path):
                with content.open('rb') as source:
                    for block in iter(lambda: source.read(1024 * 1024), b''):
                        handle.write(block); digest.update(block); size += len(block)
            else:
                handle.write(content); digest.update(content); size = len(content)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    try:
        metadata = probe(path)
        streams = metadata.get('streams', [])
        video = next((s for s in streams if s.get('codec_type') == 'video' and not s.get('disposition', {}).get('attached_pic')), None)
        audio = next((s for s in streams if s.get('codec_type') == 'audio'), None)
        image_format = metadata.get('format', {}).get('format_name') in ('image2', 'png_pipe', 'jpeg_pipe', 'webp_pipe')
        if (extension in IMAGE_EXTENSIONS) != image_format:
            raise StudioError('Содержимое файла не соответствует расширению.', 415)
        kind = 'image' if image_format and video else 'video' if video else 'audio' if audio else None
        if project.get('workspace') == 'clip_edit' and kind != 'image' and not (kind == 'video' and project.get('_prepared_video_reference')):
            raise StudioError('Для правки участка доступны только фотографии.', 415)
        if kind is None or purpose in ('first_frame', 'last_frame') and kind != 'image' or purpose == 'source_video' and kind != 'video':
            raise StudioError('Для кадров выберите картинку; для вступления/продолжения — видео.', 415)
        try:
            width, height = (int(video.get('width', 0)), int(video.get('height', 0))) if video else (0, 0)
            duration = float(metadata.get('format', {}).get('duration') or (video or audio or {}).get('duration') or 0)
        except (ValueError, TypeError, OverflowError) as exc:
            raise StudioError('Некорректные размеры или длительность медиа.', 415) from exc
        if video and (not 0 < width <= 16384 or not 0 < height <= 16384 or width * height > 64000000):
            raise StudioError('Изображение слишком большое: максимум 64 мегапикселя.', 415)
        if not math.isfinite(duration) or kind != 'image' and not 0 < duration <= 7200:
            raise StudioError('Не удалось определить длительность; поддерживаются файлы до двух часов.', 415)
        if kind == 'image':
            duration = 0
        limit=(32 if kind=='image' else 1) if project.get('workspace')=='refmod' else (9 if kind=='image' else 3)
        if purpose == 'reference' and sum(a['kind'] == kind for a in project['references']) >= limit:
            raise StudioError('На фильм: до 9 изображений, до 3 видео и до 3 аудиореференсов.')
        asset = {'id': asset_id, 'filename': path.name, 'name': Path(filename).name[:200], 'kind': kind,
                 'width': width, 'height': height, 'duration': duration, 'has_audio': bool(audio),
                 'sha256': digest.hexdigest(), 'size': size}
        asset['url'] = f'/media/{project["id"]}/assets/{path.name}'
        if video:
            thumbnail = folder / (asset_id + '-preview.jpg')
            run_media(['ffmpeg.exe', '-v', 'error', '-nostdin', *INPUT_OPTIONS, '-i', path, '-map', f'0:{video["index"]}', '-frames:v', '1', '-vf', 'scale=480:480:force_original_aspect_ratio=decrease', '-update', '1', thumbnail], root=store.root)
            if not thumbnail.is_file() or not thumbnail.stat().st_size:
                raise StudioError('Не удалось подготовить превью медиа.', 415)
            asset['preview_url'] = f'/media/{project["id"]}/assets/{thumbnail.name}'
        publish(store, asset, path, move=True)
        atomic_json(folder / (asset_id + '.json'), asset)
        return asset
    except Exception:
        # These are new, unreferenced files belonging solely to this failed upload.
        path.unlink(missing_ok=True)
        (folder / (asset_id + '-preview.jpg')).unlink(missing_ok=True)
        raise


def validate_frame_geometry(project, index):
    from .resolution import matches_aspect
    scene = project['scenes'][index]
    if scene.get('generation_mode') not in ('keyframes','intro','outro'):
        return
    roles = ('first_frame',) if scene.get('generation_mode')=='intro' else ('last_frame',) if scene.get('generation_mode')=='outro' else ('first_frame','last_frame')
    for role in roles:
        asset = scene.get('media', {}).get(role)
        if asset and not matches_aspect(asset.get('width', 0), asset.get('height', 0), project['aspect_ratio']):
            raise StudioError(f"Первый/последний кадр {asset.get('width')}×{asset.get('height')} не соответствует формату {project['aspect_ratio']}. Подготовьте обрезку/поля или выберите формат исходника; растягивание запрещено.", 409)


def input_contract(project, index, require_complete=True):
    scene = project['scenes'][index]
    mode = scene.get('generation_mode', 'standard')
    if mode not in MODES:
        raise StudioError('Неизвестный режим создания сцены.')
    media = scene.get('media', {})
    reference_family = scene.get('keyframe_model') == 'ref2va' or bool(scene.get('refmods'))
    refs = project.get('references', []) if mode == 'standard' or reference_family else []
    if scene.get('continuous_boundary_reference') is True:
        hidden = set((project.get('continuous_video') or {}).get('hidden_reference_ids', []))
        refs = [a for a in refs if a.get('id') not in hidden]
    refs = [a for a in refs if not a.get('motion_scene_id') or a['motion_scene_id'] == scene.get('id')]
    refs = [a for a in refs if not a.get('reference_scene_id') or a['reference_scene_id'] == scene.get('id')]
    # Resolve current roles for every consumer, including the native screenplay writer.
    from .clip_edit import reference_roles
    roles = reference_roles(project)
    refs = [dict(a, description=roles.get(a['id'], {}).get('description', a.get('description', a.get('name','')))) for a in refs]
    pictures, videos, audios = [], [], []
    if mode == 'keyframes':
        pictures = [dict(media[slot], role=slot) for slot in ('first_frame', 'last_frame') if media.get(slot)]
        if require_complete and not pictures:
            raise StudioError('Загрузите начальный и/или конечный кадр.', 409)
        keyframe_model = 'ref2va' if reference_family else scene.get('keyframe_model', 'fl2va')
        if keyframe_model not in ('fl2va', 'ref2va'):
            raise StudioError('Выберите FL2VA или Ref2VA для кадров.')
        h3_mode = 'ref2va' if keyframe_model == 'ref2va' else 'fl2va' if len(pictures) == 2 else 'i2va' if media.get('first_frame') else 'l2va'
    elif mode in ('intro', 'outro'):
        if require_complete and not media.get('source_video'):
            raise StudioError('Загрузите видео, к которому нужно добавить начало или конец.', 409)
        h3_mode = 'l2va' if mode == 'intro' else 'i2va'
        if media.get('source_video'):
            pictures = [dict(media['source_video'], role='source_endpoint')]
        outer_slot = 'first_frame' if mode=='intro' else 'last_frame'
        if reference_family:
            h3_mode='ref2va'
        if media.get(outer_slot):
            pictures.append(dict(media[outer_slot],role=outer_slot))
            if not reference_family:
                h3_mode='fl2va'
    else:
        pictures = [a for a in refs if a['kind'] == 'image']
        videos = [a for a in refs if a['kind'] == 'video']
        audios = [a for a in refs if a['kind'] == 'audio']
        h3_mode = 'ref2va' if refs else 't2va'
    if mode != 'standard' and reference_family:
        pictures += [dict(a, role='reference') for a in refs if a['kind'] == 'image']
        videos = [a for a in refs if a['kind'] == 'video']
        audios = [a for a in refs if a['kind'] == 'audio']
    if require_complete and mode == 'keyframes':
        for asset in pictures:
            if asset.get('role') in ('first_frame','last_frame') and asset.get('crop') and asset['crop'].get('aspect_ratio') != project['aspect_ratio']:
                raise StudioError('Формат фильма изменился. Нажмите ножницы и подтвердите кадрирование изображения.', 409)
    if len(pictures) > 9:
        raise StudioError('Вход H3 принимает до 9 обычных изображений, включая крайние кадры и стык исходного видео.')
    labels = []
    for i, asset in enumerate(pictures):
        labels.append({'label': f'Picture {i+1}', 'kind': 'image', 'asset_id': asset['id'], 'role': asset.get('role', 'reference'),
                       'description': asset.get('description') or asset.get('name', ''), 'width': asset.get('width'), 'height': asset.get('height')})
    audio_index = 0
    if project.get('workspace') == 'audio':
        if videos:
            raise StudioError('Выберите звуковой участок видео кнопкой «Обрезать / извлечь звук».')
        if project.get('audio', {}).get('kind') == 'voice' and (len(audios) > 1 or len(pictures) > 1):
            raise StudioError('Для одной записи голоса выберите один аудиообразец и не более одного фото.')
        if any(not 2 <= a.get('duration', 0) <= 15.01 for a in audios):
            raise StudioError('Обрежьте аудиообразец до 2–15 секунд.')
    if project.get('workspace') == 'audio' or any(a.get('audio_role') for a in audios):
        if sum(a.get('duration', 0) for a in audios) > 15.01:
            raise StudioError('Общая длина аудиообразцов — до 15 секунд. Обрежьте записи или уберите лишние.')
    for i, asset in enumerate(videos):
        if asset.get('has_audio'):
            audio_index += 1
            labels.append({'label': f'Audio {audio_index}', 'kind': 'audio', 'asset_id': asset['id'], 'role': f'Video {i+1} soundtrack'})
        labels.append({'label': f'Video {i+1}', 'kind': 'video', 'asset_id': asset['id'], 'description': asset.get('description') or asset.get('name', ''), 'duration': min(15, asset.get('duration', 15)), 'role': asset.get('reference_role','reference'), 'preparation': asset.get('video_reference')})
    for asset in audios:
        if asset.get('audio_role') == 'voice' and asset.get('speaker_asset_id') and not any(p['id'] == asset['speaker_asset_id'] for p in pictures):
            raise StudioError('Голос потерял связь с картинкой героя. Выберите героя заново или закадровый голос.')
        if asset.get('audio_role') and not 2 <= asset.get('duration', 0) <= 15.01:
            raise StudioError('Для аудиореференса выберите участок 2–15 секунд.')
        audio_index += 1
        labels.append({'label': f'Audio {audio_index}', 'kind': 'audio', 'asset_id': asset['id'], 'description': asset.get('description') or asset.get('name', ''),
                       **({k: asset.get(k) for k in ('audio_role', 'speaker_asset_id')} if asset.get('audio_role') else {})})
    from .refmods import augment_contract
    from .scene_memory import augment_contract as add_memory
    return augment_contract(project, index, add_memory(project, index, {'generation_mode': mode, 'keyframe_model': 'ref2va' if reference_family else scene.get('keyframe_model', 'fl2va'), 'h3_mode': h3_mode, 'pictures': pictures, 'videos': videos, 'audios': audios,
            'labels': labels, 'picture_count': len(pictures), 'video_count': len(videos), 'audio_count': audio_index,
            'context_frames': scene.get('context_frames', 22), 'source_video': media.get('source_video') if mode in ('intro', 'outro') else None}))
