"""Native llama.cpp b11514 input_video transport, with bounded local review copies."""
import base64
from pathlib import Path
from .media_inputs import probe, run_media, INPUT_OPTIONS
from .storage import StudioError


def frame_inputs(root, videos, *, cancelled=None, folder=None):
    """Use the same 2 fps review evidence with image-capable providers."""
    from .storage import uid
    folder=Path(folder) if folder else Path(root)/'runtime/writer-images'/uid()
    folder.mkdir(parents=True, exist_ok=True)
    images=[]
    for index,video in enumerate(videos):
        pattern=folder/(str(index)+'-%03d.jpg')
        run_media(['ffmpeg.exe','-v','error','-nostdin','-i',video['path'],'-vf','fps=2','-q:v','3',pattern],root=root,cancelled=cancelled)
        images.extend({'path':str(path),'label':video['label']+f' · sampled frame at {number/2:.1f}s (relative to this review clip)', 'temporary_frame':True} for number,path in enumerate(sorted(folder.glob(str(index)+'-*.jpg'))))
    return images


def detail_frames(root, source, folder, *, cancelled=None):
    """Four timestamped stills from the source, alongside the temporal overview."""
    duration=float(probe(source, cancelled=cancelled)['format']['duration'])
    if not 0 < duration <= 15.5:
        raise StudioError('Для детального просмотра нужна сцена до 15 секунд.',409)
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    images=[]
    for number, stamp in enumerate((min(.5,duration/8),duration/3,2*duration/3,max(0,duration-.4))):
        frame=folder/f'detail-{number}.jpg'
        run_media(['ffmpeg.exe','-v','error','-nostdin',*INPUT_OPTIONS,'-ss',f'{stamp:.3f}','-i',source,
                   '-frames:v','1','-vf',"scale='min(1536,iw)':'min(1536,ih)':force_original_aspect_ratio=decrease",
                   '-q:v','2','-update','1','-y',frame],root=root,cancelled=cancelled)
        images.append({'path':str(frame),'temporary_frame':True,'timestamp':round(stamp,2),
                       'label':f'Supplementary source-detail view of the same video at {stamp:.2f}s; this is the same moment, not a separate event.'})
    return images


def preview(root, source, destination, *, tail=False, max_seconds=None, cancelled=None):
    info = probe(source, cancelled=cancelled)
    duration = float(info['format']['duration'])
    if max_seconds is not None:
        if tail or not isinstance(max_seconds, (int, float)) or not 0 < max_seconds <= 15.5:
            raise StudioError('Неверный интервал просмотра видеореференса.', 409)
        duration = min(duration, max_seconds)
    if not tail and not 0 < duration <= 15.5:
        raise StudioError('Автопросмотр принимает отдельные сцены до 15 секунд.', 409)
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    start = max(0, duration - 2) if tail else 0
    run_media(['ffmpeg.exe', '-v', 'error', '-nostdin', *INPUT_OPTIONS, '-ss', str(start), '-i', source,
               '-t', '2' if tail else str(duration), '-an', '-vf',
               "scale='min(448,iw)':'min(448,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2,fps=2",
               '-c:v', 'libx264', '-crf', '23', '-pix_fmt', 'yuv420p', '-y', destination],
              root=root, cancelled=cancelled, timeout=120)
    return destination


def reference_preview(root, project_id, asset, workflow, destination, *, cancelled=None):
    """Review the same normalized head window that the frozen H3 workflow consumed."""
    from .source_media import prepared_source
    inputs = next((node['inputs'] for node in workflow.values()
                   if node.get('class_type') == 'StudioReferenceMedia'
                   and node.get('inputs', {}).get('asset_id') == asset['id']), None)
    if not inputs or inputs.get('side') != 'head' or inputs.get('preserve_full'):
        raise StudioError('Не подтверждён участок видеореференса в сохранённом workflow.', 409)
    cache, metadata = prepared_source(root, project_id, asset['id'], inputs['width'], inputs['height'], cancelled=cancelled)
    count = min(inputs['frames'], metadata['frames'])
    count = 17 * ((count - 5) // 17) + 5
    if count < 5:
        raise StudioError('Видеореференс слишком короткий для просмотра.', 409)
    path = preview(root, cache / 'source.mp4', destination, max_seconds=count / 24, cancelled=cancelled)
    return path, {'asset_id': asset['id'], 'source_sha256': metadata['source_sha256'],
                  'start_seconds': 0, 'duration': count / 24, 'frames': count}


def content(text, videos, root, *, images=None):
    from .writer_images import api_content
    root = Path(root).resolve()
    if not isinstance(videos, list) or not 1 <= len(videos) <= 2:
        raise StudioError('Для проверки нужны текущая сцена и, при наличии, конец предыдущей.')
    parts = api_content(text, images, 'chat', root)
    for video in videos:
        path = Path(video['path']).resolve()
        if not path.is_relative_to(root) or path.suffix.lower() != '.mp4' or not path.is_file() or not 0 < path.stat().st_size <= 32 * 1024**2:
            raise StudioError('Неверная локальная копия видео для сценариста.')
        parts.append({'type': 'text', 'text': video['label']})
        parts.append({'type': 'input_video', 'input_video': {'data': base64.b64encode(path.read_bytes()).decode('ascii')}})
    return parts
