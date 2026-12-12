"""Local multi-person detections for one normalized Exo2Ego clip, never a global model."""
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0,str(_Path(__file__).resolve().parent))
from exo_config import resource, work, setup

from pathlib import Path
import json
import os
import sys
import numpy as np

STAGE=Path(__file__).resolve().parent



def assign(history, detections, frame):
    # Associate by projected centre, overlap and scale. Never silently splice two long gaps.
    from scipy.optimize import linear_sum_assignment
    active=[t for t in history if frame-t[-1][0]<=6]
    if not active or not detections:
        history.extend([[det] for det in detections])
        return
    costs=np.full((len(active),len(detections)),100.)
    for i,track in enumerate(active):
        index,box,_,_=track[-1]
        if len(track)>1:
            prev,old,_,_=track[-2]
            velocity=((box[:2]+box[2:])-(old[:2]+old[2:]))/(2*(index-prev))
            box=box+np.tile(velocity,2)*(frame-index)
        area=np.prod(box[2:]-box[:2])
        for j,(_,b,_,_) in enumerate(detections):
            other=np.prod(b[2:]-b[:2])
            intersection=np.prod(np.maximum(0,np.minimum(b[2:],box[2:])-np.maximum(b[:2],box[:2])))
            iou=intersection/max(1.,area+other-intersection)
            delta=np.linalg.norm((b[2:]+b[:2]-box[2:]-box[:2])/2)/max(1.,np.sqrt(area))
            if delta<.9 or iou>.1:
                costs[i,j]=1-iou+.6*delta+.15*abs(np.log(max(1.,area)/max(1.,other)))
    rows,cols=linear_sum_assignment(costs)
    used=set()
    for i,j in zip(rows,cols):
        if costs[i,j]<1.5:
            active[i].append(detections[j])
            used.add(j)
    history.extend([[det] for j,det in enumerate(detections) if j not in used])


def export(tracks,work,params):
    result=[]
    frame_count=params.get('frames',56)
    left,top,w,h=params['rect']
    ordered=sorted(tracks,key=lambda t:(len(t),np.mean([p[2] for p in t])),reverse=True)
    for t in ordered:
        if len(t)<3:continue
        indexes=np.array([p[0] for p in t])
        known=set(indexes.tolist())
        def interp(values):
            tensor=np.array(values)
            flat=tensor.reshape(len(values),-1)
            filled=np.stack([np.interp(np.arange(frame_count),indexes,row) for row in flat.T],axis=1)
            return filled.reshape(frame_count,*tensor.shape[1:]).astype(np.float32)
        boxes=interp([p[1] for p in t])
        conf=interp([p[2] for p in t])
        kp=interp([p[3] for p in t])
        rows=[]
        for i,b in enumerate(boxes):
            x1,y1,x2,y2=np.clip((b-[left,top,left,top])/[w,h,w,h],0,1).tolist()
            visible=indexes[0]<=i<=indexes[-1] and x2>x1 and y2>y1
            rows.append({'box':[x1,y1,x2-x1,y2-y1] if visible else None,
                         'confidence':float(conf[i]) if i in known else 0.,'inferred':i not in known})
        identity='hero-'+str(len(result))
        valid=(indexes[0]<=3 and indexes[-1]>=frame_count-4 and np.diff(indexes).max()<=6)
        # All windows use the same timeline and actor assignment, including
        # frames shared by two windows. No fresh selection after a cut.
        if valid:
            for start in params.get('windows',[0]):
                block=slice(start,start+56)
                name=identity+(f'-{start}' if start else '')+'.npz'
                np.savez(work/name,keypoints=kp[block],boxes=boxes[block],confidence=conf[block])
        result.append({'id':identity,'box':rows[0]['box'] or rows[indexes[0]]['box'],
           'confidence':float(np.mean(conf)) if valid else 0.,'track_complete':bool(valid),
           'tracks':{'start':params['start'],'fps':frame_count/(params['end']-params['start']),'frames':rows}})
    (work/'people.json').write_text(json.dumps(result,allow_nan=False),encoding='utf-8')


def main():
    import cv2,torch
    from ultralytics import YOLO
    work=Path(sys.argv[1])
    cfg=json.loads((work/'selection.json').read_text(encoding='utf-8'))
    use_gpu=torch.cuda.is_available() and torch.cuda.device_count()==1 and torch.cuda.mem_get_info(0)[0]>3*1024**3
    cv2.setNumThreads(1)
    torch.set_num_threads(3)
    model=YOLO(str(resource('EXO_YOLO')))
    cap=cv2.VideoCapture(str(work/'source.mp4'))
    tracks=[]
    try:
        for i in range(cfg.get('frames',56)):
            ok,img=cap.read()
            if not ok: raise ValueError(f'No input frame {i}')
            r=model.predict(img,device='cuda:0' if use_gpu else 'cpu',imgsz=960,conf=.15,verbose=False)[0]
            detections=[]
            if r.keypoints is not None:
                for box,conf,kp in zip(r.boxes.xyxy.cpu().numpy(),r.boxes.conf.cpu().numpy(),r.keypoints.data.cpu().numpy()):
                    if np.isfinite(kp).all() and np.isfinite(box).all() and np.prod(box[2:]-box[:2])>1:
                        detections.append((i,box.copy(),float(conf),kp.copy()))
            assign(tracks,detections,i)
    finally:
        cap.release()
    export(tracks,work,cfg)

if __name__=='__main__':main()
