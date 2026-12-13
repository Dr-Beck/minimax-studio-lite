"""Optional face post-pass with durable receipts; never resubmit the primary scene."""
import copy
import os
import time
import uuid

from .storage import StudioError, atomic_json, read_json, uid, now, identifier
from .media_inputs import check_media_cancel, probe, run_media, MediaCancelled
from .take_edit import digest, audio_hash

MODEL_SHA256 = '717923c19b3f4bbf5250b728f1fa6b2cb72a33aed1d236ea9caf0e21ad943e5f'
NODES = {'StudioFaceLoad','StudioFacePad','StudioFaceSave','H3FaceTrackCrop','H3FaceStitch','H3InjectVideoLatent','H3PerFrameDenoise','StudioUnloadTextEncoder'}
PROMPT = '''subject_definitions:
<Picture 1> is the facial identity reference for <Subject 1>, the person whose face is being refined. Preserve their real facial proportions, age, eyes, teeth, skin texture and any facial hair.

summary:
[reference generation] Referenced facial identity.

retention_analysis:
<Picture 1>: attribute_transfer - transfer the same person's facial identity, eye shape, nose, cheeks, mouth and skin tone to the moving face. Do not turn the reference photograph into a static video.
<Subject 1>: fully_preserved - maintain the person and the existing pose and expression changes. Keep both eyes anatomically coherent and consistent through time.
The existing sequence supplies motion, framing, mouth timing and camera behaviour. Keep these unchanged; correct only unstable or blurred facial features.

detailed_description:
[Shot 1] The same person remains in the existing close framing under the same light. Preserve small head turns, blinks, gaze changes and mouth openings at their original time. Irises, eyelids, eyebrows, nose, lips and teeth remain stable and belong to the single person in <Picture 1>. Preserve realistic asymmetry, skin pores, wrinkles and any facial hair. Do not invent a new expression, change age, enlarge eyes, remove facial hair, smooth the skin into wax, freeze the mouth, add teeth where they are not visible or introduce new head motion. Maintain the original facial outline, lighting direction and colour. Keep background and shoulders unchanged; only the tracked face will be composited back. The first and last moments retain their original poses and motion rather than becoming a portrait hold.

overall_soundscape:
No new sound. The existing audio is copied unchanged outside this face-only refinement.

non_diegetic_music:
None.'''


def enabled(value):
    if type(value) is not bool:
        raise StudioError('faceRefine должен быть включён или выключен.')
    return value


def preflight(service, info=None):
    root = service.store.root
    model = root/'runtime/face_refine/models/face_yolov8m.pt'
    if not model.is_file() or digest(model) != MODEL_SHA256:
        raise StudioError('Не найден проверенный детектор faceRefine. Восстановите комплект Studio.')
    info = service.engine.preflight() if info is None else info
    missing = NODES-info.keys()
    if missing:
        raise StudioError('Движок ещё не подключил faceRefine. Перезапустите Studio после обновления. Отсутствуют: '+', '.join(sorted(missing)))
    return info


def optional_preflight(service, config, info):
    """Unavailable postprocessing must not prevent the primary video."""
    if not config.get('face_refine'):
        return
    try:
        preflight(service, info)
    except (StudioError, OSError) as exc:
        message = 'Улучшение лица недоступно: ' + str(exc) + ' Основное видео будет создано.'
        config.update(face_refine=False, face_refine_skipped={'status': 'skipped', 'message': message})
        config.setdefault('warnings', []).append(message)


def graph(service, project_id, take_id, info):
    from .render_spec import FILMMAKER_PROFILE
    from .discovery import find_model
    profile = copy.deepcopy(FILMMAKER_PROFILE)
    settings = service.settings.get()
    comfy = (service.store.root/settings['comfy_path']).resolve()
    from .h3_models import effective_model, selected_vae
    from .generation_options import scene_profile
    profile = scene_profile({}, model=effective_model(comfy, settings, 'ref2va', studio_root=service.store.root), settings=settings)
    if not profile.get('author_preset'):
        profile['video_vae'] = selected_vae(comfy, settings.get('h3_video_vae', ''), studio_root=service.store.root)
        profile['encoder'] = settings.get('text_encoder') or profile['encoder']
    for key,category in [('model','diffusion_models'),('encoder','text_encoders'),('video_vae','vae'),('audio_vae','vae'),('lora','loras')]:
        if key == 'lora' and profile[key] is None: continue
        found = find_model(comfy,category,profile[key], studio_root=service.store.root)
        if not found: raise StudioError('Для faceRefine не найдена модель: '+profile[key])
        profile[key] = found
    target = service.store.project_dir(project_id)/'takes'/take_id
    original = read_json(target/'workflow.json',{})
    result = {}
    def node(key,kind,**values): result[key] = {'class_type':kind,'inputs':values}
    def defaults(kind):
        values = {}
        for key,spec in info[kind]['input']['required'].items():
            if len(spec)>1 and 'default' in spec[1]: values[key] = spec[1]['default']
            elif isinstance(spec[0],list): values[key] = spec[0][0]
        return values
    node('1','UNETLoader',unet_name=profile['model'],weight_dtype='default')
    node('2','StudioH3CLIPLoader',clip_name=profile['encoder'],device=settings.get('h3_encoder_device', 'default'))
    if settings.get('h3_encoder_device', 'default') != 'cpu':
        node('2','StudioH3CLIPLoader',clip_name=profile['encoder'])
    node('3','VAELoader',vae_name=profile['video_vae'])
    node('4','VAELoader',vae_name=profile['audio_vae'])
    from .gpu_policy import resolve, route_loaders
    route_loaders(result, resolve(settings) if settings.get('gpu_execution') else None)
    if profile['lora']:
        node('5','LoraLoaderModelOnly',model=['1',0],lora_name=profile['lora'],strength_model=1.)
    node('6','MiniMaxH3SigmaShift',model=['5' if profile['lora'] else '1',0],shift_video=profile['shift_video'],shift_audio=profile['shift_audio'])
    if profile.get('attention') == 'comfy_kitchen':
        node('7', 'ModelAttentionBackend', model=['6', 0], attention='comfy kitchen attention')
        model = ['7', 0]
    elif original.get('7',{}).get('class_type') == 'H3SLAAttention':
        result['7'] = copy.deepcopy(original['7']); result['7']['inputs']['model'] = ['6',0]
        model = ['7',0]
    else: model = ['6',0]
    node('11','RandomNoise',noise_seed=original.get('11',{}).get('inputs',{}).get('noise_seed',42))
    node('12','KSamplerSelect',sampler_name='euler')
    node('100','StudioFaceLoad',project_id=project_id,take_id=take_id)
    track = defaults('H3FaceTrackCrop')
    track.update(images=['100',0],detector='face_yolov8m.pt',crop_factor=3.,canvas_width=768,canvas_height=768,
                 canvas_mode='manual',identity_track=False,select='largest_face',cut_detection='none',fallback_detector='none',generate_preview=False)
    node('110','H3FaceTrackCrop',**track)
    node('114','StudioFacePad',images=['110',0],length=['100',2],conditioning=['74',0])
    node('8','MiniMaxH3ReferenceToVideo',clip=['2',0],vae=['3',0],audio_vae=['4',0],prompt=PROMPT,
         width=['110',4],height=['110',5],length=['100',2],ref_image_size='match',**{'ref_images.ref_image_0':['100',1]})
    node('120','H3InjectVideoLatent',av_latent=['8',1],images=['114',0],vae=['3',0])
    strength = defaults('H3PerFrameDenoise')
    strength.update(model=model,av_latent=['120',0],transform=['110',1],denoise_multiplier_small_face=1.,denoise_multiplier_large_face=.6)
    node('121','H3PerFrameDenoise',**strength)
    node('74','StudioUnloadTextEncoder',conditioning=['8',0],clip=['2',0],model=model)
    node('10','BasicGuider',model=['121',2],conditioning=['74',0])
    node('13','BasicScheduler',model=['121',2],scheduler='simple',steps=profile['steps'],denoise=.4)
    node('14','SamplerCustomAdvanced',noise=['11',0],guider=['10',0],sampler=['12',0],sigmas=['13',0],latent_image=['121',0])
    node('15','VAEDecode',samples=['14',0],vae=['3',0])
    stitch = defaults('H3FaceStitch')
    stitch.update(base_images=['100',0],refined_crops=['15',0],transform=['110',1],paste_region='face_only',mask_dilation=24,feather=24,colour_match=1.,blend=1.)
    node('130','H3FaceStitch',**stitch)
    node('140','StudioFaceSave',images=['130',0],tracking=['110',3],injection=['120',1],denoise=['121',1],project_id=project_id,take_id=take_id)
    if profile.get('author_preset'):
        from .dasiwa_profile import configure_graph
        # FaceRefine keeps its per-frame denoise scheduler, a distinct recipe.
        configure_graph(result, profile, scheduler=False)
    return result


def run(service, job):
    """Called only for a new, unaccepted take, after the primary scene is durable."""
    timing_started = time.monotonic()
    target = service.store.project_dir(job['project_id'])/'takes'/job['take_id']
    request = read_json(target/'request.json',{})
    if not request.get('config',{}).get('face_refine'): return None
    cancelled = lambda: service.cancel_events[job['id']].is_set() or service.closing.is_set()
    def check_cancel():
        if cancelled() and job.get('submitted'):
            prompt_id = job['prompt_id']
            service.engine.call('/queue',{'delete':[prompt_id]})
            service.engine.call('/interrupt',{'prompt_id':prompt_id})
            deadline = time.monotonic()+15
            while True:
                queue = service.engine.call('/queue')
                if not any(row[1] == prompt_id for row in queue.get('queue_running',[])+queue.get('queue_pending',[])):
                    job['submitted'] = False
                    service.persist_job(job)
                    break
                if time.monotonic() >= deadline:
                    raise StudioError('Остановка faceRefine ещё не подтверждена. Проверьте задание; повтор не отправлен.')
                time.sleep(.25)
        check_media_cancel(cancelled)
    receipt_path = target/'face-refine.json'
    receipt = read_json(receipt_path,{})
    timing_fresh = not receipt
    if receipt.get('status') in ('completed','no_face','skipped'):
        if not (target/'video.mp4').is_file():
            raise StudioError('Сохранённый результат faceRefine не найден.')
        return receipt
    check_cancel()
    if receipt.get('status') == 'failed' and job.pop('face_retry_requested',False):
        # Only explicit retry of a confirmed terminal failure can submit again.
        # Unknown submissions stay attached to their original prompt id.
        atomic_json(target/('face-failed-'+receipt['prompt_id']+'.json'),receipt)
        receipt = {}
    original = target/'video-before-face.mp4'
    video = target/'video.mp4'
    # Crash recovery between the two exclusive renames below.
    if receipt.get('status') == 'publishing':
        backup = original if original.exists() else video
        if receipt.get('source_sha256') and digest(backup,cancelled=cancelled) != receipt['source_sha256']:
            raise StudioError('Исходный дубль изменился во время сохранения faceRefine.')
        if not original.exists(): os.rename(video,original)
        if not video.exists(): os.rename(target/'face-ready.mp4',video)
        if digest(video,cancelled=cancelled) != receipt['output_sha256']:
            raise StudioError('Результат faceRefine изменился во время сохранения.')
        receipt['status'] = 'completed'; atomic_json(receipt_path,receipt)
        return receipt
    prefix = f"Участок {job.get('face_segment_index', 0)+1}/{job['face_segment_count']}: " if job.get('face_film') else ''
    job.update(engine_prompt_completed=True,phase='face_refine',stage=prefix+'Рефайн лица',message=prefix+'Ищем лицо и уточняем детали',progress=None)
    service.persist_job(job)
    if not receipt or receipt.get('status') == 'prepared':
        from .face_reference import freeze
        try:
            reference = freeze(service.store, job['project_id'], job['take_id'], cancelled=cancelled)
        except MediaCancelled:
            raise
        except (StudioError, OSError) as exc:
            # Optional postprocessing must not discard a completed primary render.
            receipt = {'status':'skipped', 'message':'Доработка лица пропущена: '+str(exc), 'recipe':'studio-face-refine-v2'}
            atomic_json(receipt_path, receipt)
            return receipt
        info = preflight(service)
        # A recovered submitted prompt must never be resubmitted or delayed by
        # a new download; only prepare weights before the first face graph.
        from .required_vae import ensure_for_face
        ensure_for_face(service, job)
        check_cancel()
        face_execution = None
        if job.get('execution_profile'):
            face_execution = service.engine.attest_execution(job['execution_profile'])
        workflow = graph(service,job['project_id'],job['take_id'],info)
        atomic_json(target/'face-workflow.json',workflow)
        receipt = {'status':'prepared','prompt_id':str(uuid.uuid4()),'source_sha256':digest(video,cancelled=cancelled),'recipe':'studio-face-refine-v2','reference_source':reference}
        if face_execution:
            receipt['execution_profile'] = face_execution
            job['face_execution_profile'] = face_execution
        atomic_json(receipt_path,receipt)
        job.update(prompt_id=receipt['prompt_id'],client_id=service.client_id,submitted=False,progress_graph=workflow)
        service.persist_job(job)
        check_cancel()
        receipt['status'] = 'submitting'; atomic_json(receipt_path,receipt)
        job['submitted'] = True; service.persist_job(job)
        response = service.engine.call('/prompt',{'prompt':workflow,'prompt_id':receipt['prompt_id'],'client_id':service.client_id},timeout=30)
        if response.get('prompt_id') != receipt['prompt_id']:
            raise StudioError('Движок не подтвердил номер задания faceRefine. Повторная отправка отключена.')
        receipt['status'] = 'submitted'; atomic_json(receipt_path,receipt)
    else:
        job.update(prompt_id=receipt['prompt_id'],submitted=True,progress_graph=read_json(target/'face-workflow.json',{}))
        if receipt.get('execution_profile'):
            job['face_execution_profile'] = receipt['execution_profile']
        service.persist_job(job)
    missing_since = None
    # The output node writes its receipt before Comfy finishes the prompt.
    # Wait for terminal engine history even when the file already exists.
    while True:
        check_cancel()
        if receipt.get('execution_profile'):
            service.engine.attest_execution(receipt['execution_profile'], instance_id=receipt['execution_profile']['instance_id'])
        entry = service.engine.call('/history/'+receipt['prompt_id']).get(receipt['prompt_id'])
        if entry:
            if entry.get('status',{}).get('status_str') != 'success':
                from .user_errors import render_failure
                import json
                details_text = json.dumps(entry)
                reasons = {'STUDIO_FACE_REFERENCE_MULTIPLE':'В референсе найдено несколько лиц. В готовом дубле нажмите «Уточнить лицо» и выберите область одного портрета.',
                           'STUDIO_FACE_REFERENCE_NOT_FOUND':'В референсе лицо не найдено. Выберите более чёткое фото или другую область.',
                           'STUDIO_FACE_MULTIPLE_SUBJECTS':'В ролике несколько лиц; автоматическая подмена личности не выполнялась.'}
                reason = next((text for code,text in reasons.items() if code in details_text), None)
                if reason:
                    receipt.update(status='skipped',message='Доработка лица пропущена. '+reason+' Исходный ролик сохранён.')
                    atomic_json(receipt_path,receipt)
                    job.update(submitted=False,phase='finalizing'); service.persist_job(job)
                    return receipt
                if 'STUDIO_FACE_NOT_FOUND' in json.dumps(entry):
                    receipt.update(status='no_face',message='Лицо не найдено. Видео сохранено без изменений.')
                    atomic_json(receipt_path,receipt)
                    job.update(submitted=False,phase='finalizing'); service.persist_job(job)
                    return receipt
                message,details = render_failure(entry)
                # History confirms a terminal failure: publish the already complete
                # primary clip instead of hiding it behind optional postprocessing.
                receipt.update(status='skipped',error=message,details=details,
                               message='Рефайн лица не выполнен. Основное видео сохранено без доработки. '+message)
                atomic_json(receipt_path,receipt)
                job.update(submitted=False,phase='finalizing'); service.persist_job(job)
                return receipt
            if not (target/'face-engine-result.json').is_file():
                raise StudioError('Движок не сохранил результат faceRefine.')
            break
        queue = service.engine.call('/queue')
        active = any(row[1] == receipt['prompt_id'] for row in queue.get('queue_running',[])+queue.get('queue_pending',[]))
        missing_since = None if active else (missing_since or time.monotonic())
        if missing_since and time.monotonic()-missing_since > 12:
            raise StudioError('Задание faceRefine не найдено. Автоповтор отключён, чтобы не запустить его дважды.')
        service.closing.wait(1)
    job.update(submitted=False,phase='finalizing',stage='Сохраняем лицо и исходный звук',message='Сохраняем лицо и исходный звук',progress=None)
    service.persist_job(job)
    check_cancel()
    if digest(video,cancelled=cancelled) != receipt['source_sha256']:
        raise StudioError('Исходный дубль изменился во время faceRefine. Сохранение остановлено.')
    info = probe(video,cancelled=cancelled)
    has_audio = any(s.get('codec_type') == 'audio' for s in info['streams'])
    ready = target/'face-ready.mp4'
    run_media(['ffmpeg.exe','-y','-v','error','-i',target/'face-silent.mp4','-i',video,'-map','0:v:0',
               '-map','1:a?','-c','copy','-movflags','+faststart',ready],root=service.store.root,cancelled=cancelled)
    before = next(s for s in info['streams'] if s.get('codec_type') == 'video')
    after = next(s for s in probe(ready,cancelled=cancelled)['streams'] if s.get('codec_type') == 'video')
    if any(before.get(k) != after.get(k) for k in ('width','height','nb_frames','avg_frame_rate')):
        raise StudioError('FaceRefine изменил размер или длительность. Результат не опубликован.')
    sound = audio_hash(video,service.store.root,cancelled=cancelled) if has_audio else None
    if has_audio and sound != audio_hash(ready,service.store.root,cancelled=cancelled):
        raise StudioError('FaceRefine не сохранил исходный звук. Результат не опубликован.')
    run_media(['ffmpeg.exe','-v','error','-i',ready,'-f','null','-'],root=service.store.root,cancelled=cancelled)
    receipt.update(status='publishing',output_sha256=digest(ready,cancelled=cancelled),audio_sha256=sound,
                   full_decode=True,report=read_json(target/'face-engine-result.json',{}))
    check_media_cancel(cancelled)
    atomic_json(receipt_path,receipt)
    os.rename(video,original)  # This new take's raw H3 output remains available forever.
    os.rename(ready,video)
    # A resumed pass may include arbitrary downtime; never use it as a sample.
    profile = receipt.get('execution_profile') or {}
    frames = (receipt.get('report') or {}).get('frames')
    if timing_fresh and profile.get('primary_uuid') and type(frames) is int:
        receipt['timing_sample'] = {'seconds': round(time.monotonic()-timing_started, 3),
                                    'gpu_uuid': profile['primary_uuid'], 'width': before.get('width'),
                                    'height': before.get('height'), 'frames': frames}
    receipt['status'] = 'completed'; atomic_json(receipt_path,receipt)
    return receipt


def start(service,project_id,index,payload):
    with service.store.lock:
        project = service.checked(project_id,payload)
        if project.get('workspace') == 'audio' or not 0 <= index < len(project['scenes']):
            raise StudioError('Выберите сцену с видео.',404)
        source_id = identifier(payload.get('take_id'))
        source = next((t for t in project['scenes'][index]['takes'] if t['id'] == source_id),None)
        if not source or source.get('status') != 'completed':
            raise StudioError('Выберите готовый ролик из истории.',409)
        from .face_reference import select, validate_region
        selected = payload.get('face_reference_id')
        selected_asset = payload.get('face_reference_asset_id')
        region = validate_region(payload.get('face_reference_region'))
        if region and (not selected or selected == 'video' or not selected_asset):
            raise StudioError('Для области лица выберите конкретное фото.')
        if selected_asset:
            identifier(selected_asset)
        request = read_json(service.store.project_dir(project_id)/'takes'/source_id/'request.json', {})
        select(request, selected)
        if any(j['status'] in ('queued','running','cancelling') and (j['kind']=='render' or j.get('video_edit')) for j in service.jobs.values()):
            raise StudioError('Дождитесь текущей генерации.',409)
        preflight(service)
        take_id = uid()
        take = {k:copy.deepcopy(source[k]) for k in ('quality','seed','attention','config','prompt','stale') if k in source}
        take.update(id=take_id,status='queued',created_at=now(),face_source_take_id=source_id)
        take.setdefault('config',{})['face_refine'] = True
        project['scenes'][index]['takes'].append(take)
        return service.launch(project,'render',lambda job: clone_and_run(service,job),index,
                               {'take_id':take_id,'face_source_take_id':source_id,'face_reference_id':selected,'face_reference_asset_id':selected_asset,'face_reference_region':region,'face_only':True,'submitted':False,
                               'message':'Рефайн лица выбранного ролика; сцена не генерируется заново'})


def clone_and_run(service,job):
    base = service.store.project_dir(job['project_id'])/'takes'
    source,target = base/job['face_source_take_id'],base/job['take_id']
    target.mkdir(exist_ok=True)
    cancelled = lambda: service.cancel_events[job['id']].is_set() or service.closing.is_set()
    from .results import publish_copy
    for name in ('video.mp4','audio.wav','context.safetensors','complete.json','workflow.json'):
        check_media_cancel(cancelled)
        if (source/name).is_file(): publish_copy(source/name,target/name,cancelled=cancelled)
    if not (target/'audio.wav').is_file():
        # Old/imported historical takes may only contain their MP4. They do
        # not need a latent checkpoint to refine a face or export the result.
        info = probe(target/'video.mp4',cancelled=cancelled)
        video_info = next(s for s in info['streams'] if s.get('codec_type') == 'video')
        frames = int(video_info.get('nb_frames') or 0)
        if not 5 <= frames <= 362:
            raise StudioError('В этом дубле нет точной кадровой длины для faceRefine.')
        audio_input = ['-i',target/'video.mp4'] if any(s.get('codec_type') == 'audio' for s in info['streams']) else ['-f','lavfi','-i','anullsrc=r=48000:cl=stereo']
        run_media(['ffmpeg.exe','-y','-v','error',*audio_input,'-vn','-af',
                   f'aresample=48000,apad,atrim=end_sample={frames*2000}',
                   '-ar','48000','-ac','2','-c:a','pcm_s16le',target/'audio.wav'],root=service.store.root,cancelled=cancelled)
    request = read_json(source/'request.json',{})
    request.setdefault('config',{})['face_refine'] = True
    request['config']['face_reference_id'] = job.get('face_reference_id')
    request['config']['face_reference_asset_id'] = job.get('face_reference_asset_id')
    request['config']['face_reference_region'] = job.get('face_reference_region')
    request['face_source_take_id'] = job['face_source_take_id']
    atomic_json(target/'request.json',request)
    job.update(engine_prompt_completed=True,submitted=False)
    service.persist_job(job)
    service.complete_take(job)
