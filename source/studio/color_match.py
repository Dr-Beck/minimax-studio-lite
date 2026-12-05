"""Analyze immutable clip/source previews and cache a validated color correction."""
from pathlib import Path
from fractions import Fraction
import json
import shutil
import uuid

from .storage import StudioError,atomic_json,read_json
from .media_inputs import run_media,probe,check_media_cancel,MediaCancelled
from .take_edit import digest
from .color_pipeline import display_rgb_filter,matched_output_filter


def enabled(value):
    if type(value) is not bool:raise StudioError('Автокоррекция цвета должна быть включена или выключена.')
    return value


def match_color(store,folder,original,material,replacement,*,rtx_rgb=False,rect=None,cancelled=None):
    request=read_json(folder/'request.json',{})
    if request.get('config',{}).get('render_spec',{}).get('edit_region'):
        return {'status':'matched','reason':'Spatial edit preserves source pixels; global color changes would alter protected content.'},None
    if not enabled(replacement.get('auto_color',False)):
        return {'status':'disabled'},None
    check_media_cancel(cancelled)
    source=replacement['source'];selection=replacement['selection']
    spec={'schema':1,'source_sha256':source['sha256'],'patch_sha256':digest(material,cancelled=cancelled),
          'selection':selection,'rtx_rgb':rtx_rgb,'rect':rect}
    receipt=folder/'color-match.json';cached=read_json(receipt,{})
    sv=next(s for s in probe(original,cancelled=cancelled)['streams'] if s['codec_type']=='video')
    metadata=probe(material,cancelled=cancelled)
    pv=next(s for s in metadata['streams'] if s['codec_type']=='video')
    if cached.get('spec')==spec and cached.get('status') in ('corrected','matched','skipped'):
        return cached,(matched_output_filter(pv,sv,cached['parameters'],rtx_rgb=rtx_rgb) if cached['status']=='corrected' else None)
    settings=read_json(store.root/'data/settings.json',{})
    python=(store.root/settings.get('python_path','../python_embeded/python.exe')).resolve()
    if not python.is_file():
        return {'status':'skipped','reason':'Не найден модуль анализа цвета MiniMax.'},None
    temporary=folder/('color-analysis-'+uuid.uuid4().hex)
    temporary.mkdir()
    try:
        duration=float(metadata['format']['duration']);fps=float(Fraction(pv['avg_frame_rate']))
        count=int(pv.get('nb_frames') or round(duration*fps))
        if not 7<=count<=720 or not 0<duration<=32:raise StudioError('Неподдерживаемая длина вставки для автокоррекции.')
        # Match the accepted experiment: sample the interior of the clip.
        indices=sorted(set(round((count-1)*fraction) for fraction in (.03125,.125,.25,.375,.5,.625,.75,.875,.96875)))
        factor=min(1,1024/max(source['width'],source['height']))
        width=max(16,round(source['width']*factor/2)*2);height=max(16,round(source['height']*factor/2)*2)
        resize=f'scale={width}:{height}:flags=area'
        crop='' if not rect else f'crop={rect["width"]}:{rect["height"]}:{rect["x"]}:{rect["y"]},'
        choose='+'.join(f'eq(n\\,{i})' for i in indices)
        raw=run_media(['ffmpeg.exe','-v','error','-i',material,'-vf',
            'select='+choose+','+crop+display_rgb_filter(pv,rtx_rgb=rtx_rgb)+','+resize,
            '-fps_mode','passthrough','-pix_fmt','rgb24','-f','rawvideo','pipe:1'],root=store.root,cancelled=cancelled)
        expected=len(indices)*width*height*3
        if len(raw)!=expected:raise StudioError('Недостаточно кадров вставки для автокоррекции.')
        (temporary/'patch.rgb').write_bytes(raw)
        with (temporary/'source.rgb').open('wb') as handle:
            for index in indices:
                stamp=selection['start']+index/fps*selection['duration']/duration
                raw=run_media(['ffmpeg.exe','-v','error','-ss',f'{stamp:.9f}','-i',original,'-frames:v','1',
                    '-vf',display_rgb_filter(sv)+','+resize,'-pix_fmt','rgb24','-f','rawvideo','pipe:1'],
                    root=store.root,cancelled=cancelled)
                if len(raw)!=width*height*3:raise StudioError('Недостаточно исходных кадров для автокоррекции.')
                handle.write(raw)
        atomic_json(temporary/'input.json',{'size':[width,height],'count':len(indices)})
        result=json.loads(run_media([python,'-B',Path(__file__).with_name('color_match_worker.py'),temporary],root=store.root,timeout=90,cancelled=cancelled))
        if result.get('status') not in ('corrected','matched','skipped'):raise StudioError('Не удалось проверить поправку цвета.')
        output_filter=matched_output_filter(pv,sv,result['parameters'],rtx_rgb=rtx_rgb) if result['status']=='corrected' else None
    except MediaCancelled:
        raise
    except (StudioError,ValueError,KeyError,TypeError):
        return {'status':'skipped','reason':'Анализ цвета не завершён. Вставка сохранена без автокоррекции.'},None
    finally:
        assert temporary.resolve().parent==folder.resolve()
        shutil.rmtree(temporary)
    check_media_cancel(cancelled)
    if digest(original,cancelled=cancelled)!=source['sha256'] or digest(material,cancelled=cancelled)!=spec['patch_sha256']:
        raise StudioError('Исходник или вставка изменились во время проверки цвета.',409)
    result={**result,'spec':spec}
    atomic_json(receipt,result)
    return result,output_filter
