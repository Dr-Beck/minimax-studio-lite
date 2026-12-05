"""Per-frame, source-relative exposure correction; CPU only."""
import json
import subprocess
import sys
from pathlib import Path
import numpy as np

def direct_analysis(source,patch):
    if source.shape!=patch.shape or source.ndim!=4:raise ValueError('Preview geometry mismatch')
    offsets=[];validation=[]
    for ref,gen in zip(source,patch):
        h,w=ref.shape[:2];pairs=[]
        for row in range(6):
            for col in range(8):
                a=ref[row*h//6:(row+1)*h//6,col*w//8:(col+1)*w//8].astype(float)/255
                b=gen[row*h//6:(row+1)*h//6,col*w//8:(col+1)*w//8].astype(float)/255
                gray_a=a.mean(2).ravel();gray_b=b.mean(2).ravel()
                if min(gray_a.std(),gray_b.std())<.015:continue
                if np.corrcoef(gray_a,gray_b)[0,1]<.95:continue
                valid=(a.min(2)>.04)&(a.max(2)<.94)&(b.min(2)>.04)&(b.max(2)<.94)
                if valid.mean()<.6:continue
                diff=(a-b)[valid]
                delta=np.median(diff,axis=0)
                if np.ptp(delta)>.025:continue # color shifts belong to static RGB matching
                pairs.append((row*8+col,float(np.median(delta))))
        train=[v for i,v in pairs if i%2==0];held=[v for i,v in pairs if i%2]
        if min(len(train),len(held))<6:
            offsets.append(None);validation.append([]);continue
        value=float(np.median(train))
        if np.median(np.abs(np.array(train)-value))>.008:
            offsets.append(None);validation.append([]);continue
        offsets.append(value);validation.append(held)
    good=[v for v in offsets if v is not None]
    if len(good)<max(3,len(offsets)*.7):
        return {'status':'skipped','reason':'Недостаточно совпадающих деталей для покадровой коррекции.','supported_frames':len(good),'frames':len(offsets)}
    baseline=float(np.median(good));corrections=[]
    for value,held in zip(offsets,validation):
        correction=0 if value is None else value-baseline
        before=np.mean(np.abs(np.array(held)-baseline)) if held else 0
        after=np.mean(np.abs(np.array(held)-baseline-correction)) if held else 0
        if abs(correction)<1/255 or abs(correction)>96/255 or after>=before*.6:correction=0
        corrections.append(float(correction))
    count=sum(abs(v)>0 for v in corrections)
    return {'status':'corrected' if count else 'matched','offsets':corrections,'corrected_frames':count,
            'supported_frames':len(good),'frames':len(offsets),'maximum_change_8bit':max(map(abs,corrections))*255,
            'reason':'Покадровая яркость сравнивается с исходником; постоянный цвет корректируется отдельно.'}


def exposure_pair(reference, frame):
    """Independent spatial votes; reject motion/cuts rather than relax all matches."""
    h,w=reference.shape[:2];votes=[]
    for row in range(6):
        for col in range(8):
            a=reference[row*h//6:(row+1)*h//6,col*w//8:(col+1)*w//8].astype(float)/255
            b=frame[row*h//6:(row+1)*h//6,col*w//8:(col+1)*w//8].astype(float)/255
            ga=a.mean(2).ravel();gb=b.mean(2).ravel()
            if min(ga.std(),gb.std())<.01 or np.corrcoef(ga,gb)[0,1]<.8:continue
            valid=(a.min(2)>.04)&(a.max(2)<.94)&(b.min(2)>.04)&(b.max(2)<.94)
            if valid.mean()<.4:continue
            channels=np.median((a-b)[valid],axis=0)
            votes.append((row*8+col,float(np.median(channels))))
    train=np.array([v for i,v in votes if i%2==0]);held=np.array([v for i,v in votes if i%2])
    if min(len(train),len(held))<4 or len(votes)<12:return None
    value=float(np.median(train));deviation=float(np.median(abs(train-value)))
    if deviation>4/255 or abs(np.median(held)-value)>4/255:return None
    return value


def adjacent_analysis(source,patch):
    """Source-relative exposure changes survive altered actor geometry.

    Integrate only validated adjacent comparisons, with endpoint drift removed.
    Real source flashes cancel; constant grading is retained. Never bridge a cut.
    """
    curve=[0.];edges=[]
    for i in range(1,len(patch)):
        generated=exposure_pair(patch[i-1],patch[i]);original=exposure_pair(source[i-1],source[i])
        if generated is None or original is None:
            return {'status':'skipped','reason':'Переход содержит несопоставимые соседние кадры; автоматическая поправка не доказана.'}
        edges.append(generated-original);curve.append(curve[-1]+edges[-1])
    curve=np.array(curve);curve-=np.linspace(curve[0],curve[-1],len(curve))
    # Strong corrections require the same held-out spatial evidence as small ones.
    # The bound is a diagnostics envelope, never a silent per-frame truncation.
    if np.max(abs(curve))>96/255:
        return {'status':'skipped','reason':'Оценка экспозиции неоднозначна; сохранён материал и диагностика.','maximum_change_8bit':float(np.max(abs(curve))*255)}
    curve[abs(curve)<2/255]=0
    count=int(np.count_nonzero(curve))
    return {'status':'corrected' if count else 'matched','offsets':curve.tolist(),
            'corrected_frames':count,'supported_frames':len(patch),'frames':len(patch),
            'maximum_change_8bit':float(np.max(abs(curve))*255),'method':'source-relative-adjacent-v1',
            'reason':'Скачки проверены по соседним кадрам вставки и исходника, с независимыми пространственными выборками.'}


def analyze(source,patch):
    direct=direct_analysis(source,patch)
    if direct['status']=='skipped':
        result=adjacent_analysis(source,patch)
        result['direct_supported_frames']=direct.get('supported_frames',0)
        return result
    return direct


def read_exact(stream,size):
    chunks=[];remaining=size
    while remaining:
        block=stream.read(remaining)
        if not block:raise ValueError('Short decoded frame')
        chunks.append(block);remaining-=len(block)
    return b''.join(chunks)

def main():
    folder=Path(sys.argv[1]);c=json.loads((folder/'input.json').read_text('utf-8'))
    w,h=c['preview_size'];count=c['count']
    if not 1<=count<=720 or max(w,h)>512:raise ValueError('Unbounded preview')
    arrays=[np.fromfile(folder/name,dtype=np.uint8).reshape(count,h,w,3) for name in ('source.rgb','patch.rgb')]
    report=analyze(*arrays)
    if report['status']=='corrected':
        width,height=c['size'];size=width*height*3
        decoder=[c['ffmpeg'],'-v','error','-i',c['material'],'-map','0:v:0','-an','-pix_fmt','rgb24','-f','rawvideo','pipe:1']
        encoder=[c['ffmpeg'],'-y','-v','error','-f','rawvideo','-pix_fmt','rgb24','-s',f'{width}x{height}','-r',str(c['fps']),'-i','pipe:0','-i',c['material'],'-map','0:v:0','-map','1:a?','-c:a','copy','-c:v','ffv1','-pix_fmt','gbrp',c['output']]
        flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
        with (folder/'decode.log').open('wb') as de,(folder/'encode.log').open('wb') as en:
            d=subprocess.Popen(decoder,stdout=subprocess.PIPE,stderr=de,creationflags=flags)
            e=subprocess.Popen(encoder,stdin=subprocess.PIPE,stderr=en,creationflags=flags)
            try:
                for delta in report['offsets']:
                    raw=read_exact(d.stdout,size)
                    if delta:raw=np.clip(np.frombuffer(raw,dtype=np.uint8).astype(np.float32)+delta*255,0,255).round().astype(np.uint8).tobytes()
                    e.stdin.write(raw)
                e.stdin.close();d.stdout.close()
                if d.wait(timeout=60) or e.wait(timeout=60):raise RuntimeError('Temporal encoding failed')
            finally:
                for p in (d,e):
                    if p.poll() is None:p.kill()
                    p.wait()
    print(json.dumps(report,ensure_ascii=True))

if __name__=='__main__':main()
