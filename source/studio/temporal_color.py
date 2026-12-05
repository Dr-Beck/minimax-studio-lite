"""Shared temporal exposure pass for GUI and agent clip assembly."""
import json
import tempfile
from fractions import Fraction
from pathlib import Path
from .storage import read_json,atomic_json,StudioError
from .media_inputs import probe,run_media,MediaCancelled,APP_ROOT
from .take_edit import digest

def stabilize(store,folder,original,material,replacement,*,cancelled=None):
    if not replacement.get('auto_color'):return material,{'status':'disabled'}
    request=read_json(folder/'request.json',{})
    if request.get('config',{}).get('render_spec',{}).get('edit_region'):
        return material,{'status':'protected','reason':'Вне области правки используются исходные пиксели. Общая коррекция яркости к ним не применяется.'}
    info=probe(material,cancelled=cancelled);v=next(s for s in info['streams'] if s['codec_type']=='video')
    fps=float(Fraction(v['avg_frame_rate']));count=int(v.get('nb_frames') or round(float(info['format']['duration'])*fps))
    spec={'schema':2,'patch_sha256':digest(material,cancelled=cancelled),'source_sha256':replacement['source']['sha256'],'selection':replacement['selection']}
    receipt=folder/'temporal-color.json';output=folder/'video-temporal.mkv';cached=read_json(receipt,{})
    if cached.get('spec')==spec and (cached.get('status')!='corrected' or output.is_file()):
        return (output if cached.get('status')=='corrected' else material),cached
    if not 3<=count<=720:return material,{'status':'skipped','reason':'Не удалось определить покадровую шкалу вставки.'}
    settings=read_json(store.root/'data/settings.json',{})
    python=(store.root/settings.get('python_path','../python_embeded/python.exe')).resolve()
    if not python.is_file():return material,{'status':'skipped','reason':'Не найден модуль анализа яркости.'}
    w=256;h=max(16,round(int(v['height'])*w/int(v['width'])))
    if h>512:w=round(w*512/h);h=512
    temp=store.root/'runtime/tmp';temp.mkdir(parents=True,exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(prefix='temporal-color-',dir=temp) as td:
            td=Path(td);selection=replacement['selection'];rate=count/selection['duration']
            run_media(['ffmpeg.exe','-y','-v','error','-ss',selection['start'],'-i',original,'-t',selection['duration'],'-vf',f'fps={rate},scale={w}:{h}:flags=area','-frames:v',count,'-pix_fmt','rgb24','-f','rawvideo',td/'source.rgb'],root=store.root,cancelled=cancelled)
            run_media(['ffmpeg.exe','-y','-v','error','-i',material,'-vf',f'scale={w}:{h}:flags=area','-frames:v',count,'-pix_fmt','rgb24','-f','rawvideo',td/'patch.rgb'],root=store.root,cancelled=cancelled)
            atomic_json(td/'input.json',{'preview_size':[w,h],'count':count,'size':[v['width'],v['height']],'fps':fps,'material':str(material),'output':str(output),'ffmpeg':str(APP_ROOT/'runtime/bin/ffmpeg.exe')})
            result=json.loads(run_media([python,'-B',Path(__file__).with_name('temporal_color_worker.py'),td],root=store.root,timeout=300,cancelled=cancelled))
        result={**result,'spec':spec};atomic_json(receipt,result)
        return (output if result['status']=='corrected' else material),result
    except MediaCancelled:raise
    except (StudioError,ValueError,OSError) as exc:
        return material,{'status':'skipped','reason':'Покадровая коррекция недоступна; сохранена исходная вставка. '+str(exc)}
