"""Encode only the verified IDR island around a selected H3 edit."""
from __future__ import annotations

from fractions import Fraction
from pathlib import Path

from .media_inputs import probe, run_media
from .storage import StudioError, uid


def _color_args(stream):
    return [item for key,flag in [('color_space','-colorspace'),
                                   ('color_primaries','-color_primaries'),
                                   ('color_transfer','-color_trc'),('color_range','-color_range')]
            for item in ([flag,stream[key]] if stream.get(key) not in (None,'unknown','unspecified') else [])]


def _encoder_args(plan):
    config=plan.get('avc_encoder')
    if not config:return ['-x264-params','open-gop=0']
    return ['-profile:v',config['profile'],'-level:v',config['level'],
            '-x264-params',f'open-gop=0:sps-id={config["sps_id"]}']


def preflight_matching_encoder(root, source, plan, *, cancelled=None):
    """Validate independent SPS/PPS before H3, without changing source packets."""
    import av
    from .avc_config import encoder_config, merge
    root,source = Path(root),Path(source)
    info = probe(source,cancelled=cancelled)
    video = next(s for s in info['streams'] if s.get('codec_type')=='video')
    with av.open(source) as original:
        original_config=original.streams.video[0].codec_context.extradata
    plan['avc_encoder']=encoder_config(original_config)
    # With independent parameter IDs, QP need not imitate the camera or an
    # earlier island. Use a quality setting for this small encoded region.
    plan['island_crf']=18
    candidate = plan['island_crf']
    fps = Fraction(video['avg_frame_rate'])
    keyint = max(24,round(float(fps)*(plan.get('idr_spacing_seconds') or 10)))
    temporary = root/'runtime/tests';temporary.mkdir(parents=True,exist_ok=True)
    trial = temporary/('splice-preflight-'+uid()+'.mp4')
    try:
        run_media(['ffmpeg.exe','-y','-v','error','-f','lavfi','-i',
                   f'color=c=red:s={video["width"]}x{video["height"]}:r={video["avg_frame_rate"]}',
                   '-t','1','-c:v','libx264','-preset','medium','-crf',str(candidate),
                   '-pix_fmt','yuv420p','-g',str(keyint),'-keyint_min',str(keyint),
                   '-sc_threshold','0','-bf',str(int(video.get('has_b_frames') or 0)),
                   *_encoder_args(plan),*_color_args(video),trial],root=root,
                  timeout=180,cancelled=cancelled)
        with av.open(source) as original, av.open(trial) as encoded:
            merge(original.streams.video[0].codec_context.extradata,encoded.streams.video[0].codec_context.extradata)
    finally:
        trial.unlink(missing_ok=True)
    if not plan.get('timestamp_mode'):
        plan['algorithm']='H264 independent SPS/PPS + IDR boundary v2'
    return {'compatible_avcc':True,'trial_seconds':1,'avc_encoder':plan['avc_encoder']}


def boundary_fades(selection, source_duration, patch_duration, fade, tail_padding=0):
    """Blend only where an unchanged neighbour actually exists."""
    filters=[]
    if selection['start']>0.000001:
        filters.append(f'fade=t=in:st=0:d={fade:.9f}:alpha=1')
    if selection['end']<source_duration-0.000001:
        at=max(0,patch_duration-fade-tail_padding)
        filters.append(f'fade=t=out:st={at:.9f}:d={fade:.9f}:alpha=1')
    return ''.join(f+',' for f in filters)


def encode_island(root, source, patch, output, selection, plan, *, cancelled=None, rtx_rgb=True, color_filter=None):
    root,source,patch,output = map(Path,(root,source,patch,output))
    source_info,patch_info = probe(source,cancelled=cancelled),probe(patch,cancelled=cancelled)
    sv = next(s for s in source_info['streams'] if s.get('codec_type')=='video')
    pv = next(s for s in patch_info['streams'] if s.get('codec_type')=='video')
    if sv.get('codec_name')!='h264' or sv.get('pix_fmt')!='yuv420p' or sv.get('field_order') not in (None,'progressive','unknown'):
        raise StudioError('Этому исходнику пока недоступна точная H.264-сборка.',409)
    if (int(sv['width']),int(sv['height'])) != (int(pv['width']),int(pv['height'])):
        raise StudioError('RTX-вставка должна иметь точный размер исходника.',409)
    patch_duration = float(patch_info['format']['duration'])
    if patch_duration <= 0:raise StudioError('RTX-вставка не имеет длительности.',409)
    fps = Fraction(sv['avg_frame_rate'])
    boundary = plan.get('timestamp_mode') == 'source_slots_bf0'
    if fps <= 0 or (not boundary and fps != Fraction(sv['r_frame_rate'])):
        raise StudioError('Для точной сборки нужен постоянный fps.',409)
    # A selection can begin in an audio-only lead before the first video IDR.
    # There is no picture to change until that IDR, so start at the first frame.
    start = max(0,selection['start']-plan['left'])
    end = selection['end']-plan['left']
    if not 0 <= start < end <= plan['encoded_seconds'] + .000001:
        raise StudioError('План стыков не покрывает правку.',409)
    span = plan['encoded_seconds']
    if boundary and not 0 < span <= 45:
        raise StudioError('Участок границы превышает лимит кодирования 45 секунд.',409)
    ratio = selection['duration']/patch_duration
    if color_filter:
        color = color_filter
    elif rtx_rgb:
        # VSR returns gamma-2.2 RGB. Undo the input transfer conversion before
        # mixing with the camera's signal; matrix/range conversion alone darkens it.
        from .color_pipeline import rtx_output_filter
        color = rtx_output_filter(sv)
    else:
        color = 'format=yuv420p'
    # The former smart path hard-cut the H3 frame, unlike the short-video path.
    # Blend with unchanged neighbours, never back to old content at file edges.
    fade=min(.20,selection['duration']*.04)/ratio
    patch_fps=Fraction(pv.get('avg_frame_rate') or '24')
    # overlay's EOF and 24 -> source-fps resampling can drop the final patch
    # sample; keep a two-frame source-only tail instead of a residual hard cut.
    # Selection times are relative to the container timeline.  A delayed video
    # stream ends at start + duration, independently of any longer audio.
    origin = float(source_info['format'].get('start_time') or 0)
    video_start = float(sv.get('start_time') or 0) - origin
    video_end = video_start + float(sv.get('duration') or source_info['format']['duration'])
    fade_selection = {**selection, 'start': max(0, selection['start'] - video_start),
                      'end': selection['end'] - video_start}
    fades=boundary_fades(fade_selection,video_end-video_start,patch_duration,fade,2/float(patch_fps))
    graph = (f'[0:v:0]setpts=PTS-STARTPTS[base];[1:v:0]setpts=PTS-STARTPTS,{color},format=yuva420p,'
             f'{fades}'
             f'setpts=PTS*{ratio:.12f}+{start:.9f}/TB[new];'
             f"[base][new]overlay=0:0:eof_action=pass:enable='gte(t,{start-0.000001:.9f})*lt(t,{end-0.000001:.9f})'[out]")
    keyint = max(24,round(float(fps)*(plan.get('idr_spacing_seconds') or min(10,span))))
    candidate = plan.get('island_crf',plan.get('source_crf_candidate'))
    if candidate is None:
        raise StudioError('Не удалось подобрать совместимые H.264-параметры до кодирования участка.',409)
    # Distinct SPS/PPS IDs are checked by splice_mux; no full transcode fallback.
    args = ['ffmpeg.exe','-y','-v','error','-ss',f'{plan["left"]:.9f}','-t',f'{span:.9f}',
            '-i',source,'-i',patch,'-filter_complex',graph,'-map','[out]','-an',
            '-c:v','libx264','-preset','medium','-crf',str(candidate),'-pix_fmt','yuv420p',
            '-g',str(keyint),'-keyint_min',str(keyint),'-sc_threshold','0',
            '-bf',str(0 if boundary else int(sv.get('has_b_frames') or 0)),*_encoder_args(plan),
            *_color_args(sv),'-fps_mode','passthrough',
            *(['-enc_time_base',f'{plan["time_base"][0]}:{plan["time_base"][1]}',
               '-video_track_timescale',str(plan['time_base'][1])] if boundary else []),
            '-frames:v',str(len(plan['presentation_pts']) if boundary else round(span*float(fps))),output]
    output.parent.mkdir(parents=True,exist_ok=True)
    run_media(args,root=root,timeout=max(180,span*20),cancelled=cancelled)
    video = next(s for s in probe(output,cancelled=cancelled)['streams'] if s.get('codec_type')=='video')
    expected = len(plan['presentation_pts']) if boundary else round(span*float(fps))
    if int(video.get('nb_frames') or 0) != expected:
        output.unlink(missing_ok=True)
        raise StudioError('Кодируемая область изменила число кадров.',409)
    if boundary:
        import av
        tb = Fraction(*plan['time_base'])
        with av.open(output) as c:
            times = [p.pts*p.time_base for p in c.demux(video=0) if p.dts is not None]
        if times != [(p-plan['left_pts'])*tb for p in plan['presentation_pts']]:
            output.unlink(missing_ok=True)
            raise StudioError('Кодировщик изменил метки показа исходных кадров.',409)
    return {'encoded_frames':int(video['nb_frames']), 'encoded_seconds':span,
            'boundary_blend_seconds':fade*ratio,'rgb_transfer':'gamma2.2_to_source' if rtx_rgb else 'source'}
