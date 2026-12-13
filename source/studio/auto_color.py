"""Conservative shadow-drift correction for newly generated MP4s."""
from __future__ import annotations
import json, math, os, subprocess, time, uuid
from pathlib import Path
from .media_inputs import MediaCancelled, check_media_cancel

APP_ROOT = Path(__file__).resolve().parents[1]
BIN = APP_ROOT / 'runtime' / 'bin'
_MARKER = 'studio_auto_color'


def _run(args, cancelled=None, timeout=180):
    check_media_cancel(cancelled)
    with subprocess.Popen([str(BIN / args[0]), *map(str, args[1:])], stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as process:
        deadline = time.monotonic() + timeout
        try:
            while True:
                check_media_cancel(cancelled)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError('auto color timed out')
                try:
                    out, err = process.communicate(timeout=min(.2, remaining))
                    break
                except subprocess.TimeoutExpired:
                    pass
            check_media_cancel(cancelled)
            if process.returncode:
                raise RuntimeError('auto color media processing failed: ' + err.decode('utf-8', 'replace')[-500:])
            return out
        finally:
            if process.poll() is None:
                process.terminate()
                try: process.communicate(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill(); process.communicate()


def _probe(path, cancelled):
    return json.loads(_run(['ffprobe.exe','-v','error','-show_streams','-show_format','-of','json',path], cancelled, 30))


def _video(info):
    streams=[s for s in info['streams'] if s.get('codec_type') == 'video']
    if len(streams)!=1:
        raise ValueError('Expected exactly one video stream')
    return streams[0]


def _samples(path, duration, cancelled, *, end=False, frame_rate=24.):
    fps=min(frame_rate, max(2., 5/duration), 24/duration)
    args=['ffmpeg.exe','-v','error']
    if end:
        args += ['-sseof','-1']
    args += ['-i',path,'-vf',f'fps={fps:.6f},scale=160:90:flags=area,format=yuv444p','-an','-f','rawvideo','-']
    raw=_run(args,cancelled)
    size=160*90*3
    if not raw or len(raw)%size: raise ValueError('Video sample unavailable')
    out=[]
    for start in range(0,len(raw),size):
        frame=raw[start:start+size]
        # Outer frame avoids the central subject. Percentiles protect highlights.
        indices=[y*160+x for y in range(0,90,3) for x in range(0,160,3)
                 if y<20 or y>=75 or x<40 or x>=120]
        values=sorted(frame[i] for i in indices)
        n=160*90
        samples=bytes(frame[i] for i in indices)
        neutral=[i for i in indices if abs(frame[n+i]-128)+abs(frame[2*n+i]-128)<20]
        u=sum(frame[n+i] for i in neutral)/len(neutral) if len(neutral)>30 else 128.
        v=sum(frame[2*n+i] for i in neutral)/len(neutral) if len(neutral)>30 else 128.
        center_indices=[y*160+x for y in range(25,70,3) for x in range(50,110,3)]
        center=sorted(frame[i] for i in center_indices)
        center_u=sum(frame[n+i] for i in center_indices)/len(center_indices)
        center_v=sum(frame[2*n+i] for i in center_indices)/len(center_indices)
        out.append((values[len(values)//4],values[len(values)//2],values[3*len(values)//4],u,v,samples,center[len(center)//2],center_u,center_v))
    return fps,out


def _expr(points):
    # FFmpeg blend T is in seconds; linearly interpolate each bounded strength.
    result=f'{points[-1][1]:.5f}'
    for (t0,v0),(t1,v1) in reversed(list(zip(points,points[1:]))):
        segment=f'{v0:.5f}+({v1-v0:.5f})*(t-{t0:.5f})/{t1-t0:.5f}'
        result=f'if(lt(t,{t1:.5f}),{segment},{result})'
    return f'if(lt(t,{points[0][0]:.5f}),{points[0][1]:.5f},{result})'


def correct_video(path, *, reference=None, cancelled=None):
    """Correct only confirmed shadow drift. Audio packets are stream-copied.

    Returns status corrected/matched/skipped; cancellation raises MediaCancelled.
    A successful output carries a marker atomically with the replacement.
    """
    path=Path(path)
    check_media_cancel(cancelled)
    info=_probe(path,cancelled); stream=_video(info)
    if info.get('format',{}).get('tags',{}).get(_MARKER)=='1':
        return {'status':'matched','reason':'already_corrected'}
    duration=float(info['format']['duration'])
    if not math.isfinite(duration) or duration<=0 or path.suffix.lower() not in ('.mp4','.m4v'):
        return {'status':'skipped','reason':'unsupported_video'}
    if stream.get('codec_name') != 'h264' or stream.get('pix_fmt') != 'yuv420p' or any(x.get('codec_type') not in ('video','audio') for x in info['streams']):
        return {'status':'skipped','reason':'unsupported_streams'}
    from fractions import Fraction
    try: frame_rate=float(Fraction(stream.get('avg_frame_rate') or '24'))
    except (ValueError,ZeroDivisionError): frame_rate=24.
    if not math.isfinite(frame_rate) or frame_rate<=0: frame_rate=24.
    fps, frames=_samples(path,duration,cancelled,frame_rate=frame_rate)
    if len(frames)<3: return {'status':'matched','reason':'too_short_to_measure'}
    anchor=frames[0]
    if reference:
        ref=Path(reference)
        if ref.resolve()==path.resolve(): raise ValueError('reference must differ from target')
        ref_info=_probe(ref,cancelled)
        ref_duration=min(1., float(ref_info['format']['duration']))
        _, ref_frames=_samples(ref,ref_duration,cancelled,end=True)
        # Only use a comparable boundary; dissimilar scenes are not color errors.
        candidate=ref_frames[-1]
        if abs(candidate[2]-anchor[2])<20 and abs(candidate[1]-anchor[1])<20:
            anchor=candidate
    # Re-anchor after cuts and never carry a correction into a different scene.
    anchors=[]; cuts=set(); current_anchor=anchor
    for i, frame in enumerate(frames):
        if i and sum(abs(a-b)>48 for a,b in zip(frames[i-1][5],frame[5]))/len(frame[5]) > .55:
            cuts.add(i); current_anchor=frame
        anchors.append(current_anchor)
    deviations=[a[0]-f[0] for a,f in zip(anchors,frames)]
    shift=max(deviations,key=abs)
    direction=1 if shift>0 else -1
    us=[a[3]-f[3] for a,f in zip(anchors,frames)]
    vs=[a[4]-f[4] for a,f in zip(anchors,frames)]
    chroma_u=max(-10.,min(10.,max(us,key=abs)))
    chroma_v=max(-10.,min(10.,max(vs,key=abs)))
    if abs(chroma_u)<3: chroma_u=0.
    if abs(chroma_v)<3: chroma_v=0.
    points=[]; uniform=[]
    for i, (frame, baseline) in enumerate(zip(frames,anchors)):
        q25,q50,q75,u,v,_,center,center_u,center_v=frame
        drift=max(0., direction*(baseline[0]-q25))
        exposure=min(1., drift/16.) if abs(q75-baseline[2])<22 and direction*(baseline[1]-q50)>5 else 0.
        color=max(max(0.,(baseline[3]-u)*(1 if chroma_u>0 else -1)) if chroma_u else 0., max(0.,(baseline[4]-v)*(1 if chroma_v>0 else -1)) if chroma_v else 0.)/10
        strength=min(1.,max(exposure,color))
        if i in cuts:
            # Return to neutral before changing anchors; avoid interpolating corrections across a cut.
            points.append(((i+.4)/fps,0.))
            strength=0.
        points.append(((i+.5)/fps,strength))
        if exposure>.35:
            uniform.append(abs((baseline[1]-q50)-(baseline[6]-center))<4)
        if color>.35:
            uniform.append(abs((baseline[3]-u)-(baseline[7]-center_u))<2 and abs((baseline[4]-v)-(baseline[8]-center_v))<2)
    if min(frame[0] for frame in frames)>101 and not chroma_u and not chroma_v:
        return {'status':'matched','reason':'highlights_unchanged'}
    if max(v for _,v in points)<.35:
        return {'status':'matched','reason':'no_detected_drift'}
    # Tiny temporal/spatial mask and SIMD merge protect the central subject.
    curve=_expr(points).replace('(t,','(T,').replace('*(t-','*(T-')
    rate=f'{frame_rate:.6f}'
    amount=1.6*direction if abs(shift)>=5 else 0.
    mask="1-min(1,max(0,min(min((X-3)/2,(12-X)/2),min((Y-2)/2,(13-Y)/2))))"
    if uniform and all(uniform): mask='1'
    chroma_mask=mask.replace('X','(X*2)').replace('Y','(Y*2)')
    vf=(f"[0:v]split[a][b];[b]lut=y='if(between(val,16,101),val+({amount:.4f})*(val-16)*(101-val)/85,val)':"
        f"u='clip(val+({chroma_u:.3f}),0,255)':v='clip(val+({chroma_v:.3f}),0,255)'[c];"
        f"color=c=black:s=16x16:r={rate}:d={duration:.6f},geq=lum='255*({curve})*({mask})':cb='255*({curve})*({chroma_mask})':cr='255*({curve})*({chroma_mask})',"
        f"scale={stream['width']}:{stream['height']}:flags=bilinear[mask];[a][c][mask]maskedmerge[v]")
    tmp=path.with_name('.'+path.stem+'.autocolor-'+uuid.uuid4().hex+path.suffix)
    try:
        _run(['ffmpeg.exe','-y','-v','error','-i',path,'-filter_complex',vf,'-map','[v]','-map','0:a?','-map_metadata','0',
              '-c:v','libx264','-preset','ultrafast','-crf','18','-pix_fmt',stream.get('pix_fmt','yuv420p'),
              '-fps_mode','passthrough','-c:a','copy','-movflags','use_metadata_tags', '-metadata',f'{_MARKER}=1',tmp],cancelled)
        out=_probe(tmp,cancelled); outvideo=_video(out)
        if (outvideo.get('width'),outvideo.get('height')) != (stream.get('width'),stream.get('height')) or abs(float(out['format']['duration'])-duration)>.045:
            raise ValueError('Output duration changed: %s -> %s' % (duration, out['format']['duration']))
        source_count=stream.get('nb_frames'); output_count=outvideo.get('nb_frames')
        if source_count and (not output_count or int(source_count)!=int(output_count)):
            raise ValueError('Output frame count changed')
        source_rate=stream.get('avg_frame_rate'); output_rate=outvideo.get('avg_frame_rate')
        if source_rate and source_rate!='0/0' and (not output_rate or output_rate=='0/0' or Fraction(source_rate)!=Fraction(output_rate)):
            raise ValueError('Output frame rate changed')
        source_audio=[s for s in info['streams'] if s.get('codec_type')=='audio']
        result_audio=[s for s in out['streams'] if s.get('codec_type')=='audio']
        if len(source_audio)!=len(result_audio) or any(a.get('codec_name')!=b.get('codec_name') or abs(float(a.get('start_time',0))-float(b.get('start_time',0)))>.045 or abs(float(a.get('duration',duration))-float(b.get('duration',duration)))>.045 for a,b in zip(source_audio,result_audio)):
            raise ValueError('Output audio timing or streams changed')
        if out.get('format',{}).get('tags',{}).get(_MARKER)!='1': raise ValueError('Correction marker missing')
        check_media_cancel(cancelled)
        os.replace(tmp,path)
        return {'status':'corrected','reason':'shadow_drift','samples':len(frames)}
    finally:
        tmp.unlink(missing_ok=True)
