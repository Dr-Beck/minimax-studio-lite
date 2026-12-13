"""Pinned video-to-video corrections; source files and accepted takes stay immutable."""
import copy
import hashlib
import shutil
from fractions import Fraction
from pathlib import Path

from .media_inputs import probe, run_media, check_media_cancel
from .take_dependencies import uses_previous, needs_previous
from .storage import StudioError, atomic_json, contained, identifier, legal_frames, read_json, uid


def digest(path, *, cancelled=None):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            check_media_cancel(cancelled)
            h.update(block)
    return h.hexdigest()


def full_reference_frames(source_frames, requested_frames, side):
    if side != 'head' or not 48 <= source_frames <= requested_frames <= 362 or requested_frames % 17 != 5:
        raise StudioError('Полный видеореференс не помещается в запрос: обрезка запрещена.', 409)
    return source_frames, requested_frames - source_frames


def source_for_edit(store, project, index, take_id, *, cancelled=None):
    identifier(take_id)
    take = next((t for t in project['scenes'][index]['takes'] if t['id'] == take_id), None)
    if not take or take.get('status') != 'completed':
        raise StudioError('Выберите готовый дубль, который хотите исправить.', 409)
    if take.get('stale') or index and uses_previous(take.get('config', {})) and take.get('config', {}).get('previous_take_id') != project['scenes'][index-1].get('accepted_take_id'):
        raise StudioError('Этот дубль устарел после замены предыдущей сцены. Выберите актуальный дубль.', 409)
    filename = 'composite.mp4' if take.get('composite') else 'video.mp4'
    path = contained(store.project_dir(project['id']), f'takes/{take_id}/{filename}')
    if not path.is_file():
        raise StudioError('Видео выбранного дубля недоступно.', 409)
    info = probe(path, cancelled=cancelled)
    video = next(s for s in info['streams'] if s.get('codec_type') == 'video')
    frames = int(video.get('nb_frames') or 0)
    if Fraction(video.get('avg_frame_rate', '0')) != 24 or not 48 <= frames <= 362:
        raise StudioError('Исправление целого дубля поддерживает видео 24 кадра/с длиной от 2 до примерно 15 секунд. Этот ролик выходит за пределы H3; он не будет обрезан. Выберите более короткий дубль.', 409)
    width, height = int(video['width']), int(video['height'])
    if width % 32 or height % 32:
        raise StudioError('Размер этого дубля несовместим с H3. Исходник не изменён.', 409)
    return {'take_id': take_id, 'filename': filename, 'sha256': digest(path, cancelled=cancelled), 'frames': frames,
            'width': width, 'height': height, 'fps': 24, 'duration': frames / 24,
            'has_audio': any(s.get('codec_type') == 'audio' for s in info['streams']),
            'prompt': take.get('prompt', ''), 'quality': take.get('quality', 'final'),
            'attention': take.get('attention', 'sla'), 'source_config': copy.deepcopy(take.get('config', {}))}


def verify_source(store, project_id, source, *, cancelled=None):
    path = contained(store.project_dir(project_id), f"takes/{identifier(source['take_id'])}/{source['filename']}")
    if digest(path, cancelled=cancelled) != source['sha256']:
        raise StudioError('Исходное видео изменилось после выбора. Исправление остановлено.', 409)
    return path


def prepare_snapshot(store, project, index, source, *, cancelled=None, created_files=None):
    path = verify_source(store, project['id'], source, cancelled=cancelled)
    asset_id = uid()
    assets = store.project_dir(project['id']) / 'assets'
    assets.mkdir(exist_ok=True)
    target = assets / (asset_id + '.mp4')
    if created_files is not None:
        created_files.extend([target, assets / (asset_id + '.json')])
    with path.open('rb') as reader, target.open('wb') as writer:
        while block := reader.read(1024 * 1024):
            check_media_cancel(cancelled)
            writer.write(block)
    if digest(target, cancelled=cancelled) != source['sha256']:
        raise StudioError('Не удалось зафиксировать видео для исправления.', 409)
    asset = {'id': asset_id, 'filename': target.name, 'kind': 'video', 'name': 'Выбранный дубль',
             **{k: source[k] for k in ('width', 'height', 'duration', 'sha256')},
             'has_audio': False, 'description': 'The entire selected source video; edit only the requested defect.'}
    # Audio is copied AFTER generation, never treated as a generative reference.
    atomic_json(assets / (asset_id + '.json'), asset)
    snapshot = copy.deepcopy(project)
    snapshot['references'] = [asset]
    scene = snapshot['scenes'][index]
    scene.update(generation_mode='standard', continuity='none', media={},
                 duration=min(15, source['duration']), generation={}, steps=6,
                 quality=source['quality'], attention=source['attention'])
    snapshot['_take_edit'] = {**source, 'asset_id': asset_id}
    snapshot['_edit_review_images'] = []
    for number, frame in enumerate(sorted({0, source['frames']//3, 2*source['frames']//3, source['frames']-1})):
        image_id = uid()
        image = assets / (image_id + '.jpg')
        if created_files is not None:
            created_files.append(image)
        run_media(['ffmpeg.exe', '-v', 'error', '-i', target, '-vf',
                   f"select=eq(n\\,{frame}),scale=1024:1024:force_original_aspect_ratio=decrease",
                   '-frames:v', '1', '-update', '1', image], root=store.root, cancelled=cancelled)
        snapshot['_edit_review_images'].append({'label': f'Source video review frame at {frame/24:.3f}s (not an H3 Picture reference)',
                                                'asset_id': image_id, 'sha256': digest(image, cancelled=cancelled), 'path': str(image)})
    return snapshot


def configure_graph(graph, config, snapshot):
    source = snapshot['_take_edit']
    spec = config['render_spec']
    boundary = snapshot.get('_edit_boundary_context')
    if boundary:
        from .edit_boundary import frame_budget, context_assets, END_POLICY
        budget = frame_budget(source['frames'], boundary['policy'])
        terminal = boundary['policy'] == END_POLICY
        contexts = context_assets(snapshot)
        for key,asset in zip(('50','51'),contexts):
            node = graph.get(key,{})
            if node.get('class_type')!='StudioReferenceMedia' or node.get('inputs',{}).get('asset_id')!=asset['id']:
                raise StudioError('Отсутствует закреплённый контекст начала/конца H3. Подготовьте участок заново.',409)
        length = budget['sampled_frames']
    else:
        length = legal_frames(source['duration'])
    graph['8']['inputs'].update(width=source['width'], height=source['height'], length=length)
    if boundary:
        graph['50']['inputs'].update(width=source['width'],height=source['height'],frames=22,side='tail',preserve_full=False,exact_context=True)
        if not terminal:
            graph['51']['inputs'].update(width=source['width'],height=source['height'],frames=22,side='head',preserve_full=False,exact_context=True)
        graph['9'] = {'class_type':'StudioEditBoundaryContext','inputs':{
            'conditioning':['8',0],'latent':['8',1],'vae':['3',0],'audio_vae':['4',0],
            'head_images':['50',0],'head_audio':['50',1],'tail_images':['51',0],'tail_audio':['51',1],
            'context_frames':22}}
        if terminal:
            graph['9'] = {'class_type':'StudioSourceContext','inputs':{
                'conditioning':['8',0],'latent':['8',1],'vae':['3',0],'audio_vae':['4',0],
                'images':['50',0],'audio':['50',1],'side':'outro','context_frames':22}}
        # Frozen outside context is cropped from the delivered video. Anchor
        # the visible entry and guide the motion approaching the exit too.
        # Add guides AFTER SourceContext, which removes guides in frozen runs.
        graph['152'] = {'class_type':'ImageFromBatch','inputs':{
            'image':['50',0],'batch_index':21,'length':1}}
        graph['154'] = {'class_type':'MiniMaxH3AddGuide','inputs':{
            'positive':['9',0],'latent':['9',1],'vae':['3',0],
            'image':['152',0],'frame_idx':budget['start']}}
        if not terminal:
            graph['153'] = {'class_type':'StudioReferenceMedia','inputs':{
                'project_id':snapshot['id'],'asset_id':source['asset_id'],
                'width':source['width'],'height':source['height'],
                'frames':22,'side':'tail','preserve_full':False}}
            graph['155'] = {'class_type':'MiniMaxH3AddGuide','inputs':{
                'positive':['154',0],'latent':['9',1],'vae':['3',0],
                'image':['153',0],'frame_idx':budget['end']-22}}
        graph['10']['inputs']['conditioning'] = ['154' if terminal else '155',0]
        # Sparse attention must retain positional guides and reference blocks.
        # Otherwise matching endpoints can still contain one-frame flashes.
        if graph['7']['class_type'] == 'H3SLAAttention':
            graph['7']['inputs']['reference_protection'] = 'Heavy Enforcement'
        config_source = {**source,'source_frames':source['frames'],'source_duration':source['duration'],
                         'frames':budget['middle_frames'],'duration':budget['middle_frames']/24}
    else:
        graph['50']['inputs'].update(width=source['width'], height=source['height'], frames=length, preserve_full=True, exact_context=True)
        config_source = source
    # No scene-global picture/audio/video references are present in this snapshot.
    config.update(width=source['width'], height=source['height'], frames=length,
                  duration=source['duration'], generation_mode='edit', continuity='none',
                   source_pin=None, edit_source=config_source)
    spec.update(width=source['width'], height=source['height'], generation_mode='edit',
                 continuation_method='none', edit_source=config_source, decode_policy='studio-video-edit-v1')
    if boundary:
        spec['edit_boundary'] = budget
        spec['boundary_guides'] = ({'policy':'native-visible-entry-v1',
            'first_frame':budget['start'],'head_asset_id':contexts[0]['id']} if terminal else
            {'policy':'native-visible-entry-exit-motion-v3',
             'first_frame':budget['start'],'last_frame':budget['end']-1,
             'exit_start_frame':budget['end']-22,'exit_frames':22,'exit_asset_id':source['asset_id'],
             'head_asset_id':contexts[0]['id'],'tail_asset_id':contexts[1]['id']})
        if graph['7']['class_type'] == 'H3SLAAttention':
            spec['boundary_guides']['reference_protection'] = 'Heavy Enforcement'
        spec['decode_policy'] = budget['policy']
        config['duration'] = budget['middle_frames']/24
    if snapshot.get('_edit_region'):
        import json
        graph['57']={'class_type':'StudioMaskedReference','inputs':{'images':['50',0],'region_json':json.dumps(snapshot['_edit_region'])}}
        graph['8']['inputs']['ref_videos.ref_video_0']=['57',0]
        graph['9']={'class_type':'StudioMaskedEdit','inputs':{'conditioning':['8',0], 'vae':['3',0], 'images':['50',0], 'region_json':json.dumps(snapshot['_edit_region'])}}
        graph['56']={'class_type':'StudioMaskedComposite','inputs':{'images':['15',0], 'source':['50',0], 'mask':['9',3]}}
        graph['17']['inputs']['images']=['56',0]
        spec['edit_region']=snapshot['_edit_region']
        spec['decode_policy']='studio-spatial-edit-v1'
        if graph.get('7',{}).get('class_type') == 'H3SLAAttention' and any(a.get('reference_role')=='motion' for a in snapshot.get('references',[])):
            graph['7']['inputs']['reference_protection']='Light'
            spec['spatial_reference_protection']='Light'
    spec['timing'].update(sampled_frames=length, sampled_seconds=length/24,
                           delivered_frames=config_source['frames'], delivered_seconds=config_source['duration'])
    for label in spec['input_contract']['labels']:
        if label['kind'] == 'video' and label.get('asset_id') in ([a['id'] for a in contexts] if boundary else [source['asset_id']]):
            label['duration'] = 22/24 if boundary else source['duration']
    from .render_spec import digest_json
    spec.pop('spec_sha256', None)
    spec['spec_sha256'] = digest_json(spec)


def audio_hash(path, root, *, cancelled=None):
    return run_media(['ffmpeg.exe', '-v', 'error', '-i', path, '-map', '0:a:0', '-c:a', 'copy',
                      '-f', 'hash', '-hash', 'sha256', '-'], root=root, cancelled=cancelled).decode().strip()


def preserve_audio(store, project_id, take_id, source, *, cancelled=None):
    check_media_cancel(cancelled)
    folder = store.project_dir(project_id) / 'takes' / identifier(take_id)
    receipt = folder / 'edit-audio.json'
    if receipt.is_file():
        return read_json(receipt)
    original = verify_source(store, project_id, source, cancelled=cancelled)
    video = folder / 'video.mp4'
    output = folder / 'edit-final.mp4'
    args = ['ffmpeg.exe', '-y', '-v', 'error', '-i', video, '-i', original, '-map', '0:v:0']
    args += ['-map', '1:a:0', '-c:a', 'copy'] if source['has_audio'] else ['-an']
    run_media([*args, '-c:v', 'copy', '-map_metadata', '-1', '-movflags', '+faststart', output], root=store.root, cancelled=cancelled)
    info = probe(output, cancelled=cancelled)
    v = next(s for s in info['streams'] if s.get('codec_type') == 'video')
    if int(v.get('nb_frames', 0)) != source['frames'] or (v['width'], v['height']) != (source['width'], source['height']):
        raise StudioError('Исправление не сохранило длительность или размер исходника. Результат не принят.', 409)
    expected = actual = None
    if source['has_audio']:
        expected, actual = audio_hash(original, store.root, cancelled=cancelled), audio_hash(output, store.root, cancelled=cancelled)
        if expected != actual:
            raise StudioError('Проверка точного копирования исходной аудиодорожки не прошла.', 409)
        # Assembly uses PCM; derive it from the preserved original track.
        run_media(['ffmpeg.exe', '-y', '-v', 'error', '-i', original, '-map', '0:a:0', '-af',
                   f"aresample=48000,apad,atrim=end_sample={source['frames']*2000}", '-ar', '48000', '-ac', '2', '-c:a', 'pcm_s16le', folder/'audio.wav'], root=store.root, cancelled=cancelled)
    else:
        run_media(['ffmpeg.exe', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo',
                   '-t', source['duration'], '-c:a', 'pcm_s16le', folder/'audio.wav'], root=store.root, cancelled=cancelled)
    run_media(['ffmpeg.exe', '-v', 'error', '-i', output, '-f', 'null', '-'], root=store.root, cancelled=cancelled)
    check_media_cancel(cancelled)
    output.replace(video)
    result = {'source_take_id': source['take_id'], 'source_sha256': source['sha256'],
              'policy': 'original_audio_stream_copy' if source['has_audio'] else 'original_silence',
              'original_audio_hash': expected, 'output_audio_hash': actual, 'full_decode': True}
    atomic_json(receipt, result)
    return result
