"""Source-pinned geometric correction before upscaling/compositing a clip edit."""
from pathlib import Path
import json

from .storage import StudioError, atomic_json, read_json
from .take_edit import verify_source, digest
from .media_inputs import run_media, check_media_cancel, probe


def aligned_patch(store, project_id, take_id, *, cancelled=None):
    folder=store.project_dir(project_id)/'takes'/take_id
    patch=folder/'video.mp4'
    request=read_json(folder/'request.json',{})
    if request.get('config',{}).get('render_spec',{}).get('edit_region'):
        return patch, {'status':'aligned','reason':'Spatial edit: source pixels outside mask are already preserved.'}
    source=request.get('config',{}).get('edit_source')
    if not source:
        return patch, {'status':'uncertain','reason':'У старого дубля нет закреплённого видеореференса для выравнивания.'}
    reference=verify_source(store,project_id,source,cancelled=cancelled)
    spec={'schema':2,'reference_sha256':source['sha256'],'patch_sha256':digest(patch,cancelled=cancelled),
          'timeline_alignment':'normalized-endpoints-v1'}
    receipt=folder/'geometry.json'; output=folder/'video-aligned.mkv'
    previous=read_json(receipt,{})
    if previous.get('spec')==spec:
        if previous.get('status') in ('aligned','uncertain'):
            return patch,previous
        if previous.get('status')=='corrected' and output.is_file() and digest(output,cancelled=cancelled)==previous.get('output_sha256'):
            return output,previous
    settings=read_json(store.root/'data/settings.json',{})
    python=(store.root/settings.get('python_path','../python_embeded/python.exe')).resolve()
    if not python.is_file():raise StudioError('Не найден Python MiniMax для проверки геометрии вставки.',409)
    partial=folder/'video-aligned.partial.mkv'
    partial.unlink(missing_ok=True)
    try:
        raw=run_media([python,'-B',Path(__file__).with_name('geometry_worker.py'),reference,patch,partial],
            root=store.root,timeout=180,cancelled=cancelled)
        result=json.loads(raw)
        if result.get('status') not in ('corrected','aligned','uncertain'):
            raise StudioError('Проверка геометрии не вернула результат.',409)
        # Bind publication to the exact immutable inputs inspected by the worker.
        verify_source(store,project_id,source,cancelled=cancelled)
        if digest(patch,cancelled=cancelled)!=spec['patch_sha256']:
            raise StudioError('Вставка изменилась во время выравнивания.',409)
        if result['status']=='corrected':
            info=probe(partial,cancelled=cancelled)
            video=next(s for s in info['streams'] if s.get('codec_type')=='video')
            if (video['width'],video['height'])!=(source['width'],source['height']) or result['frames']!=source['frames']:
                raise StudioError('Выравнивание изменило размер или число кадров.',409)
            check_media_cancel(cancelled)
            partial.replace(output)
            result['output_sha256']=digest(output,cancelled=cancelled)
        result['spec']=spec
        atomic_json(receipt,result)
        return (output if result['status']=='corrected' else patch),result
    finally:
        partial.unlink(missing_ok=True)
