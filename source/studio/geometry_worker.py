"""CPU-only registration in the existing renderer Python (OpenCV/PyAV).

Only a small, constant axis scale/translation supported across the entire
reference clip is corrected. Local object motion and ambiguous fits are rejected.
"""
from pathlib import Path
import json
import sys

import av
import cv2
import numpy as np


def correspondences(reference, generated):
    detector = cv2.SIFT_create(nfeatures=8000)
    a = cv2.cvtColor(reference, cv2.COLOR_RGB2GRAY)
    b = cv2.cvtColor(generated, cv2.COLOR_RGB2GRAY)
    ka, da = detector.detectAndCompute(a, None)
    kb, db = detector.detectAndCompute(b, None)
    if da is None or db is None or len(db) < 2:
        return None
    pairs = cv2.BFMatcher().knnMatch(da, db, k=2)
    good = [m for m, n in pairs if m.distance < .7*n.distance]
    if len(good) < 80:
        return None
    a = np.float32([ka[m.queryIdx].pt for m in good])
    b = np.float32([kb[m.trainIdx].pt for m in good])
    matrix, keep = cv2.estimateAffine2D(a, b, method=cv2.RANSAC,
        ransacReprojThreshold=2, maxIters=10000, confidence=.999)
    if matrix is None:
        return None
    keep = keep.ravel().astype(bool)
    if keep.sum() < 80 or keep.mean() < .65 or max(abs(matrix[0,1]),abs(matrix[1,0])) > .002:
        return None
    a, b = a[keep], b[keep]
    height, width = reference.shape[:2]
    cells = np.minimum((a/np.array([width,height])*4).astype(int),3)
    if len(set(map(tuple,cells))) < 9 or np.ptp(a[:,0]) < width*.65 or np.ptp(a[:,1]) < height*.65:
        return None
    # Fit only axis scale and translation; never rotate/shear someone's face.
    sx, tx = np.linalg.lstsq(np.c_[a[:,0],np.ones(len(a))],b[:,0],rcond=None)[0]
    sy, ty = np.linalg.lstsq(np.c_[a[:,1],np.ones(len(a))],b[:,1],rcond=None)[0]
    return np.array([[sx,0,tx],[0,sy,ty]]), a, b


def decide(pairs, width, height):
    if len(pairs) < 5 or any(pair is None for pair in pairs):
        return {'status':'uncertain','reason':'Недостаточно устойчивых общих деталей во всём участке.'}
    corners = np.array([[0,0,1],[width-1,0,1],[0,height-1,1],[width-1,height-1,1]],dtype=float)
    matrices = np.stack([p[0] for p in pairs])
    matrix = np.median(matrices,axis=0)
    drift = max(float(np.linalg.norm(corners@(m-matrix).T,axis=1).max()) for m in matrices)
    displacement = float(np.linalg.norm(corners@matrix.T-corners[:,:2],axis=1).max())
    scale = matrix[[0,1],[0,1]]
    limit = max(width,height)/1024
    metrics = {'matrix_source_to_generated':matrix.tolist(),'scale_x':float(scale[0]),'scale_y':float(scale[1]),
        'maximum_corner_shift_px':displacement,'variation_px':drift,'sample_count':len(pairs),
        'minimum_matches':min(len(p[1]) for p in pairs)}
    if drift > 1.5*limit or np.max(abs(scale-1)) > .03 or abs(matrix[0,2]) > width*.02 or abs(matrix[1,2]) > height*.02:
        return {**metrics,'status':'uncertain','reason':'Изменение композиции не является небольшим постоянным масштабированием.'}
    before=[]; after=[]
    for _,a,b in pairs:
        before.append(float(np.median(np.linalg.norm(a-b,axis=1))))
        after.append(float(np.median(np.linalg.norm(np.c_[a,np.ones(len(a))]@matrix.T-b,axis=1))))
    metrics.update(error_before_px=before,error_after_px=after)
    if displacement <= .75*limit:
        return {**metrics,'status':'aligned','reason':'Значимого постоянного геометрического сдвига нет.'}
    if abs(scale[0]/scale[1]-1) < .003 or min(abs(scale-1)) > .003:
        return {**metrics,'status':'uncertain','reason':'Не подтверждено сжатие одной оси; возможное движение камеры оставлено без коррекции.'}
    if max(after) > 1.0*limit or np.median(after) > .7*np.median(before):
        return {**metrics,'status':'uncertain','reason':'Выравнивание не даёт достаточно надёжного совпадения.'}
    return {**metrics,'status':'corrected','reason':'Масштаб вставки выровнен по исходному фрагменту.'}


def sample_frames(path, indices):
    result={}
    with av.open(str(path)) as container:
        stream=container.streams.video[0]
        if not 2 <= stream.width <= 2048 or not 2 <= stream.height <= 2048:
            raise ValueError('Geometry registration is limited to the short H3 canvas')
        for index,frame in enumerate(container.decode(stream)):
            if index in indices:result[index]=frame.to_ndarray(format='rgb24')
            if index >= max(indices):break
    if len(result)!=len(indices):raise ValueError('Missing reference frames')
    return result


def render(reference, generated, output, matrix, count, reference_count=None):
    """New lossless derivative; raw take, original audio and references are untouched."""
    with av.open(str(reference)) as rc, av.open(str(generated)) as gc, av.open(str(output),'w') as out:
        source=gc.streams.video[0]; refs=rc.decode(video=0)
        video=out.add_stream('ffv1',rate=source.average_rate)
        video.width,video.height,video.pix_fmt=source.width,source.height,'yuv444p'
        video.time_base=source.time_base
        video.codec_context.colorspace=1
        video.codec_context.color_primaries=1
        video.codec_context.color_trc=1
        video.codec_context.color_range=1
        audio={s.index:out.add_stream_from_template(s) for s in gc.streams.audio}
        mask=cv2.warpAffine(np.ones((source.height,source.width),np.float32),matrix,
            (source.width,source.height),flags=cv2.INTER_LINEAR|cv2.WARP_INVERSE_MAP,
            borderMode=cv2.BORDER_CONSTANT)
        valid=mask>=.999
        frames=0
        reference_count = reference_count or count
        reference_index = -1
        original = None
        for packet in gc.demux():
            if packet.stream.type=='audio':
                if packet.dts is not None:
                    packet.stream=audio[packet.stream.index];out.mux(packet)
                continue
            if packet.stream.index!=source.index:continue
            for frame in packet.decode():
                wanted=round(frames*(reference_count-1)/(count-1))
                while reference_index < wanted:
                    original=next(refs).to_ndarray(format='rgb24')
                    reference_index+=1
                rgb=frame.to_ndarray(format='rgb24')
                corrected=cv2.warpAffine(rgb,matrix,(source.width,source.height),
                    flags=cv2.INTER_CUBIC|cv2.WARP_INVERSE_MAP,borderMode=cv2.BORDER_REPLICATE)
                corrected[~valid]=original[~valid]
                changed=av.VideoFrame.from_ndarray(corrected,format='rgb24').reformat(
                    format='yuv444p',dst_colorspace=av.video.reformatter.Colorspace.ITU709)
                changed.pts=frame.pts;changed.time_base=frame.time_base
                for p in video.encode(changed):out.mux(p)
                frames+=1
        for p in video.encode():out.mux(p)
        if frames!=count:raise ValueError('Geometry derivative changed the frame count')


def run(reference, generated, output):
    cv2.setNumThreads(2)
    cv2.setRNGSeed(20260916)
    with av.open(str(generated)) as c:
        s=c.streams.video[0];width,height=s.width,s.height
        if not 2 <= width <= 2048 or not 2 <= height <= 2048:
            raise ValueError('Geometry registration is limited to the short H3 canvas')
        count=0
        for _ in c.decode(s):
            count+=1
            if count>362:raise ValueError('Expected a bounded H3 take')
    if not 48 <= count <= 362:raise ValueError('Expected a bounded H3 take')
    with av.open(str(reference)) as c:
        reference_count=sum(1 for _ in c.decode(video=0))
    if not 48 <= reference_count <= 362:raise ValueError('Expected a bounded source reference')
    indices=sorted(set(int(i) for i in np.linspace(0,count-1,7)))
    mapping={i:round(i*(reference_count-1)/(count-1)) for i in indices}
    a=sample_frames(reference,set(mapping.values())); b=sample_frames(generated,indices)
    if any(a[mapping[i]].shape!=b[i].shape for i in indices):raise ValueError('Reference and H3 sizes differ')
    result=decide([correspondences(a[mapping[i]],b[i]) for i in indices],width,height)
    result.update(frames=count,width=width,height=height,sampled_frames=indices,
                  source_frames=reference_count,reference_frame_map=mapping)
    if result['status']=='corrected':render(reference,generated,output,np.array(result['matrix_source_to_generated']),count,reference_count)
    return result


if __name__=='__main__':
    result=run(*map(Path,sys.argv[1:4]))
    print(json.dumps(result,ensure_ascii=True))
