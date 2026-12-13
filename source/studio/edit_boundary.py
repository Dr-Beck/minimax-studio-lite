"""Pinned source context on both sides of a generated replacement window."""
from .media_inputs import run_media, check_media_cancel
from .storage import atomic_json, contained, legal_frames, uid, StudioError
from .take_edit import digest

POLICY = 'studio-edit-two-sided-context-v1'
END_POLICY = 'studio-edit-one-sided-context-v1'
RAW_FRAMES = 24
CONTEXT_FRAMES = 22  # Native H3 video-VAE run; 24 is not a legal run.


def frame_budget(source_frames, policy=POLICY):
    if type(source_frames) is not int or not 48 <= source_frames <= 360:
        raise StudioError('Контекст правки требует участок 2–15 секунд.',409)
    if policy not in (POLICY, END_POLICY):
        raise StudioError('Неизвестный контекст правки.',409)
    tail = CONTEXT_FRAMES if policy == POLICY else 0
    sampled = min(362, legal_frames(source_frames / 24, CONTEXT_FRAMES + tail))
    return {'sampled_frames':sampled,'start':CONTEXT_FRAMES,
            'end':sampled-tail,'middle_frames':sampled-CONTEXT_FRAMES-tail,
            'context_frames':CONTEXT_FRAMES,'raw_context_frames':RAW_FRAMES,
            'source_frames':source_frames,'policy':policy}


def prepare_contexts(store, project, selection, source_path, size, rect, *, cancelled=None, created_files=None):
    """Extract only one second before/after; never feed the selected middle as a reference."""
    width,height = size
    assets = store.project_dir(project['id']) / 'assets'
    assets.mkdir(exist_ok=True)
    source = project['clip_editor']['source']
    origin = source.get('format_start', 0)
    video_start = source.get('video_start', origin) - origin
    total = video_start + source['video_duration']
    terminal = selection['end'] >= total - .000001 and selection['start'] > video_start + .000001
    result = []
    for side in (('before',) if terminal else ('before','after')):
        check_media_cancel(cancelled)
        available = min(1, max(0,selection['start']-video_start)) if side == 'before' else min(1,max(0,total-selection['end']))
        start = max(video_start,selection['start']-1) if side == 'before' else min(selection['end'],max(video_start,total-1/24))
        asset_id = uid()
        output = assets / (asset_id+'.mp4')
        metadata = assets / (asset_id+'.json')
        if created_files is not None:created_files.extend((output,metadata))
        pad_start = 1-available if side == 'before' else 0
        filters = (f'fps=24,scale={rect["width"]}:{rect["height"]},'
                   f'pad={width}:{height}:{rect["x"]}:{rect["y"]},setsar=1,'
                   f'tpad=start_mode=clone:start_duration={pad_start:.9f}:'
                   'stop_mode=clone:stop_duration=1')
        run_media(['ffmpeg.exe','-y','-v','error','-ss',f'{start:.9f}',
                   '-t',f'{max(available,1/24):.9f}','-i',source_path,
                   '-map','0:v:0','-an','-vf',filters,'-frames:v',RAW_FRAMES,
                   '-c:v','libx264','-preset','fast','-crf','16','-pix_fmt','yuv420p',
                   '-map_metadata','-1',output],root=store.root,cancelled=cancelled,timeout=180)
        asset = {'id':asset_id,'filename':output.name,'kind':'video',
                 'name':'Source context '+side,'width':width,'height':height,
                 'duration':1,'frames':RAW_FRAMES,'has_audio':False,
                 'sha256':digest(output,cancelled=cancelled),
                 'description':('Source footage immediately BEFORE the generated middle; preserve this opening context.'
                                if side=='before' else 'Source footage immediately AFTER the generated middle; converge to this ending context.'),
                 'context_side':side,'available_source_seconds':available}
        atomic_json(metadata,asset)
        result.append(asset)
    return {'policy':END_POLICY if terminal else POLICY,'raw_context_frames':RAW_FRAMES,'context_frames':CONTEXT_FRAMES,
            'before':result[0], **({} if terminal else {'after':result[1]})}


def context_assets(snapshot, store=None):
    context = snapshot.get('_edit_boundary_context')
    if not context:return None
    if context.get('policy') not in (POLICY, END_POLICY):raise StudioError('Неизвестный контекст правки.',409)
    assets = [context['before']] + ([context['after']] if context['policy'] == POLICY else [])
    if store is not None:
        for asset in assets:
            from .media_inputs import asset_path
            path = asset_path(store, snapshot['id'], asset)
            if not path.is_file() or digest(path) != asset['sha256']:
                raise StudioError('Контекст стыка изменился или недоступен. Подготовьте участок заново.',409)
    return assets
