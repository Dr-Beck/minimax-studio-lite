"""Attach the selected original audio to a generated point-of-view take."""
from fractions import Fraction
from pathlib import Path
import math
import os
import shutil
import tempfile

from .media_inputs import run_media, probe, check_media_cancel


def _run(args, cancel, timeout=180):
    return run_media(args, timeout=timeout, cancelled=cancel.is_set if cancel else None)


def _number(value):
    return format(value, '.12f').rstrip('0').rstrip('.') or '0'


def _audio_pcm(path, index, cancel, *, start=None, end=None, output='-', timeout=180):
    cmd=['ffmpeg.exe','-v','error','-nostdin']
    if start is not None: cmd+=['-copyts']
    cmd+=['-i',path,'-map',f'0:a:{index}']
    if start is not None:
        cmd+=['-af',f'atrim=start={_number(start)}:end={_number(end)},asetpts=PTS-{_number(start)}/TB']
    cmd+=['-c:a','pcm_s24le','-f','s24le',output]
    return _run(cmd,cancel,timeout)


def _same_pcm(source, result, index, begin, end, cancel, timeout):
    """Compare decoded samples in bounded memory, one track at a time."""
    with tempfile.TemporaryDirectory(prefix='.exo-pcm-',dir=result.parent) as folder:
        ref=Path(folder)/'original.pcm'
        decoded=Path(folder)/'take.pcm'
        _audio_pcm(source,index,cancel,start=begin,end=end,output=ref,timeout=timeout)
        _audio_pcm(result,index,cancel,output=decoded,timeout=timeout)
        if not ref.stat().st_size or ref.stat().st_size != decoded.stat().st_size:
            return False
        with ref.open('rb') as original, decoded.open('rb') as take:
            while block:=original.read(1024*1024):
                check_media_cancel(cancel.is_set if cancel else None)
                if block!=take.read(len(block)):
                    return False
    return True


def _frames(path, cancel, timeout=30):
    import json
    raw=_run(['ffprobe.exe','-v','error','-select_streams','v:0','-count_frames',
              '-show_entries','stream=nb_read_frames','-of','json',path],cancel,timeout)
    return int(json.loads(raw)['streams'][0]['nb_read_frames'])


def finish_take(source: Path, raw: Path, output: Path, start: float, end: float, cancel, *,
                frames=56, width=640, height=640) -> Path:
    """Keep every video frame and preserve each selected source audio track losslessly.

    Source timeline offsets are relative to its first video timestamp. Audio is
    decoded, cut exactly, converted to 24-bit PCM and encoded as ALAC in the MP4. Before
    publishing, decoded output PCM is compared byte-for-byte to the selected
    source interval for every audio track. Existing files are never replaced.
    """
    source=Path(source).resolve();raw=Path(raw).resolve();output=Path(output).resolve()
    if not math.isfinite(start) or not math.isfinite(end) or start<0 or end<=start:
        raise ValueError('Invalid source interval')
    if type(frames) is not int or frames < 56:
        raise ValueError('Invalid generated frame count')
    if output.suffix.lower() not in ('.mp4','.mov') or output in (source,raw):
        raise ValueError('Output must be a new MP4/MOV file')
    if output.exists(): raise FileExistsError(output)
    check_media_cancel(cancel.is_set if cancel else None)
    source_info=probe(source,cancelled=cancel.is_set if cancel else None)
    raw_info=probe(raw,cancelled=cancel.is_set if cancel else None)
    vs=[v for v in source_info['streams'] if v.get('codec_type')=='video' and not v.get('disposition',{}).get('attached_pic')]
    audio=[a for a in source_info['streams'] if a.get('codec_type')=='audio']
    rv=[v for v in raw_info['streams'] if v.get('codec_type')=='video' and not v.get('disposition',{}).get('attached_pic')]
    if not vs or len(rv)!=1 or any(s.get('codec_type')=='audio' for s in raw_info['streams']):
        raise ValueError('Expected source video and a silent generated video')
    timeout=max(180, end*2, frames/10)
    if (int(rv[0]['width']),int(rv[0]['height']))!=(width,height) or _frames(raw,cancel,timeout)!=frames:
        raise ValueError(f'Generated video must contain {frames} frames at {width}x{height}')
    if Fraction(rv[0].get('avg_frame_rate','0/1')) != 30:
        raise ValueError('Generated video must be 30 fps')
    video_start=float(vs[0].get('start_time') or source_info.get('format',{}).get('start_time') or 0.)
    begin=video_start+start;finish=video_start+end;duration=end-start
    source_duration=vs[0].get('duration') or source_info.get('format',{}).get('duration')
    if source_duration is not None and end>float(source_duration)+1e-5:
        raise ValueError('Selected interval exceeds source video')
    output.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(prefix='.exo-take-',suffix=output.suffix,dir=output.parent)
    os.close(fd);temp=Path(name)
    try:
        if frames == 56 and not audio and abs(duration-frames/30)<1e-7:
            shutil.copyfile(raw,temp)
            check_media_cancel(cancel.is_set if cancel else None)
        else:
            cmd=['ffmpeg.exe','-v','error','-nostdin','-y','-i',raw,'-copyts','-i',source]
            # One encoder tick per input frame, including the very last one.
            # An fps filter would resample the tail when the interval is short.
            rate=Fraction(frames*90000,max(1,round(duration*90000))).limit_denominator(1_000_000)
            tick=f'{rate.denominator}/{rate.numerator}'
            vf=f'[0:v:0]settb={tick},setpts=N:strip_fps=1[v]'
            filters=[vf]
            for i in range(len(audio)):
                filters.append(f'[1:a:{i}]atrim=start={_number(begin)}:end={_number(finish)},asetpts=PTS-{_number(begin)}/TB[a{i}]')
            cmd+=['-filter_complex',';'.join(filters),'-map','[v]']
            for i in range(len(audio)): cmd+=['-map',f'[a{i}]']
            cmd+=['-c:v','libx264','-preset','fast','-crf','18','-pix_fmt','yuv420p',
                  '-r:v',str(rate),'-fps_mode:v','cfr','-enc_time_base:v',tick,
                  '-video_track_timescale',str(rate.numerator*math.ceil(90000/rate.numerator)),
                  '-movie_timescale','90000']
            if audio: cmd+=['-c:a','alac','-sample_fmt:a','s32p']
            cmd+=['-movflags','+faststart',temp]
            _run(cmd,cancel,timeout)
        if _frames(temp,cancel,timeout)!=frames: raise ValueError('Video frame count changed')
        out_info=probe(temp,cancelled=cancel.is_set if cancel else None)
        out_video=next(v for v in out_info['streams'] if v.get('codec_type')=='video')
        output_duration=float(out_video.get('duration') or out_info.get('format',{}).get('duration') or 0.)
        if abs(output_duration-duration)>max(2/90000,1e-5):
            raise ValueError(f'Video duration differs: expected {duration}, got {output_duration}')
        out_audio=[a for a in out_info['streams'] if a.get('codec_type')=='audio']
        if len(out_audio)!=len(audio): raise ValueError('Audio track count changed')
        for i,(before,after) in enumerate(zip(audio,out_audio)):
            if int(before['sample_rate'])!=int(after['sample_rate']) or int(before['channels'])!=int(after['channels']):
                raise ValueError(f'Audio format changed on track {i}')
            if not _same_pcm(source,temp,i,begin,finish,cancel,timeout):
                raise ValueError(f'Original audio PCM differs on track {i}')
            sr=int(before['sample_rate']);original_start=float(before.get('start_time') or video_start)
            expected_start=max(0.,original_start-begin)
            actual_start=float(after.get('start_time') or 0.)
            if abs(expected_start-actual_start)>max(2/sr,.002):
                raise ValueError(f'Audio timing differs on track {i}: expected {expected_start}, got {actual_start}')
        check_media_cancel(cancel.is_set if cancel else None)
        os.rename(temp,output)
        return output
    finally:
        temp.unlink(missing_ok=True)
