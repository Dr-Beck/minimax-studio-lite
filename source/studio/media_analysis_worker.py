"""Bounded CPU media measurements; no ASR or subjective quality claims."""
import json,sys,hashlib,subprocess,math
from fractions import Fraction
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from studio.media_inputs import probe,run_media

def frame_rate(value):
    try:
        rate=float(Fraction(value))
    except (TypeError,ValueError,ZeroDivisionError,OverflowError):
        return None
    return rate if math.isfinite(rate) and rate>0 else None

def analyze(path,kind='all'):
    info=probe(path);video=next((s for s in info['streams'] if s['codec_type']=='video'),None)
    result={'path':str(path),'probe':info,'visual_review_performed':False,'listening_performed':False}
    if video and kind in ('all','frames','brightness'):
        fps=frame_rate(video.get('avg_frame_rate')) or frame_rate(video.get('r_frame_rate')) or 24.0;duration=float(info['format']['duration'])
        # Stream previews, not a whole-film RGB allocation. Full native fps up to 60.
        rate=min(60,fps);w=128;h=max(16,round(video['height']*w/video['width']))
        cmd=[str(ROOT/'runtime/bin/ffmpeg.exe'),'-v','error','-i',str(path),'-an','-vf',f'fps={rate},scale={w}:{h}:flags=area','-pix_fmt','rgb24','-f','rawvideo','pipe:1']
        rows=[];size=w*h*3
        with subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) as process:
            try:
                while True:
                    data=process.stdout.read(size)
                    if not data:break
                    if len(data)!=size:raise ValueError('Short frame')
                    y=np.frombuffer(data,np.uint8).reshape(h,w,3).mean(2)
                    rows.append([round(len(rows)/rate,6),round(float(np.median(y)),3),round(float(np.mean(y)),3),round(float(np.percentile(y,10)),3)])
                if process.wait(timeout=60):raise ValueError('Frame decode failed')
            finally:
                if process.poll() is None:process.kill();process.wait()
        # All frame measurements are in the saved report; tool payload stays compact.
        result['brightness']={'sample_fps':rate,'columns':['seconds','median','mean','p10'],'frames':rows,'maximum_adjacent_median_delta':max((abs(b[1]-a[1]) for a,b in zip(rows,rows[1:])),default=0)}
    if kind in ('all','audio'):
        tracks=[]
        for index,s in enumerate(a for a in info['streams'] if a['codec_type']=='audio'):
            packet=run_media(['ffmpeg.exe','-v','error','-i',path,'-map',f'0:a:{index}','-c:a','copy','-f','hash','-hash','sha256','pipe:1'],root=ROOT).decode().strip()
            cmd=[str(ROOT/'runtime/bin/ffmpeg.exe'),'-v','error','-i',str(path),'-map',f'0:a:{index}','-ac','1','-ar','8000','-f','s16le','pipe:1']
            sha=hashlib.sha256();samples=0;squared=0.
            with subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) as process:
                try:
                    while True:
                        block=process.stdout.read(262144)
                        if not block:break
                        sha.update(block);waveform=np.frombuffer(block,'<i2').astype(float)/32768
                        samples+=len(waveform);squared+=float(np.dot(waveform,waveform))
                    if process.wait(timeout=60):raise ValueError('Audio decode failed')
                finally:
                    if process.poll() is None:process.kill();process.wait()
            tracks.append({'index':index,'packet_hash':packet,'decoded_pcm_sha256':sha.hexdigest(),'pcm_duration':samples/8000,'rms_db':float(20*np.log10(max(1e-12,np.sqrt(squared/samples)))) if samples else None})
        result['audio']=tracks
    return result
if __name__=='__main__':print(json.dumps(analyze(Path(sys.argv[1]),sys.argv[2]),ensure_ascii=True))
