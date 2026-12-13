"""Color only inside a spatial edit mask; retain base pixels elsewhere."""
from pathlib import Path
import shutil
from fractions import Fraction
from .storage import read_json, StudioError
from .media_inputs import probe, run_media, check_media_cancel, MediaCancelled
from .screen_geometry import polygon_expression


def apply_masked_color(store, folder, original, material, replacement, *, cancelled=None):
    request=read_json(folder/'request.json',{})
    region=request.get('config',{}).get('render_spec',{}).get('edit_region')
    if not region:
        return material, None
    info=probe(material,cancelled=cancelled)
    video=next(s for s in info['streams'] if s['codec_type']=='video')
    fps=float(Fraction(video['avg_frame_rate']))
    duration=float(info['format']['duration'])
    ratio=float(replacement['selection']['duration'])/duration
    temporary=folder/'masked-color-input.partial.mp4'
    output=folder/'masked-color.mkv'
    partial=folder/'masked-color.partial.mkv'
    try:
        conversion='copy'
        if Path(material).suffix.lower() in ('.mp4','.m4v'):
            shutil.copyfile(material,temporary)
        else:
            try:
                run_media(['ffmpeg.exe','-y','-v','error','-i',material,'-map','0:v:0','-an','-c:v','copy',temporary],
                          root=store.root,timeout=1800,cancelled=cancelled)
                conversion='remux'
            except MediaCancelled:
                raise
            except StudioError:
                # FFV1 cannot be muxed in MP4; keep this unavoidable temporary
                # conversion lossless, and merge only the corrected mask back.
                run_media(['ffmpeg.exe','-y','-v','error','-i',material,'-an','-c:v','libx264','-preset','fast',
                           '-crf','0','-fps_mode','passthrough',temporary],root=store.root,timeout=1800,cancelled=cancelled)
                conversion='lossless_encode'
        from .auto_color import correct_video
        result=correct_video(temporary,reference=None,cancelled=cancelled)
        result={**result,'input_preparation':conversion}
        if result.get('status')!='corrected':
            return material,{**result,'scope':'edit_region'}
        polygon=polygon_expression(region['keyframes'],f'(N/({fps/ratio}))')
        mask=f"geq=lum='255*({polygon})':cb='255*({polygon})':cr='255*({polygon})'"
        # Erode inward so chroma subsampling cannot affect pixels outside the region.
        graph=f"[0:v]split[base][m];[m]{mask},erosion,erosion[mask];[1:v]format=yuv420p[corrected];[base][corrected][mask]maskedmerge[out]"
        run_media(['ffmpeg.exe','-y','-v','error','-i',material,'-i',temporary,'-filter_complex',graph,
                   '-map','[out]','-an','-c:v','ffv1','-fps_mode','passthrough',partial],root=store.root,timeout=1800,cancelled=cancelled)
        check_media_cancel(cancelled);partial.replace(output)
        return output,{**result,'scope':'edit_region'}
    finally:
        temporary.unlink(missing_ok=True);partial.unlink(missing_ok=True)


def correct_masked_take(store, folder, spec, *, cancelled=None):
    """Correct a direct spatial edit, retaining the already-preserved audio."""
    video=folder/'video.mp4'
    info=probe(video,cancelled=cancelled)
    if info.get('format',{}).get('tags',{}).get('studio_masked_color')=='1':
        return {'status':'matched','reason':'already_corrected','scope':'edit_region'}
    result_path,result=apply_masked_color(store,folder,video,video,
        {'selection':{'duration':spec['edit_source']['duration']}},cancelled=cancelled)
    if not result or result.get('status')!='corrected':
        return result or {'status':'skipped','reason':'missing_edit_region'}
    partial=folder/'masked-color-final.partial.mp4'
    try:
        run_media(['ffmpeg.exe','-y','-v','error','-i',result_path,'-i',video,'-map','0:v:0','-map','1:a?',
                   '-map_metadata','1','-c:v','libx264','-preset','fast','-crf','0','-fps_mode','passthrough',
                   '-c:a','copy','-movflags','+use_metadata_tags','-metadata','studio_masked_color=1',partial],
                  root=store.root,timeout=1800,cancelled=cancelled)
        out=probe(partial,cancelled=cancelled)
        oldv=next(s for s in info['streams'] if s.get('codec_type')=='video')
        newv=next(s for s in out['streams'] if s.get('codec_type')=='video')
        if ((oldv['width'],oldv['height'],oldv.get('nb_frames')) != (newv['width'],newv['height'],newv.get('nb_frames'))
                or out.get('format',{}).get('tags',{}).get('studio_masked_color')!='1'):
            raise StudioError('Не удалось подтвердить параметры масочной цветокоррекции.',409)
        check_media_cancel(cancelled);partial.replace(video)
        return result
    finally:
        partial.unlink(missing_ok=True)
