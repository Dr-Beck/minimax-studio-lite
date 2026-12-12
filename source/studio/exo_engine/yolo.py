"""Reproduce fixed-clip YOLO pose selection, with QA-owned configuration."""
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0,str(_Path(__file__).resolve().parent))
from exo_config import resource, work, setup

from pathlib import Path
import argparse
import os
import sys

STAGE=work()
os.environ['YOLO_OFFLINE']='true'
os.environ['YOLO_AUTOINSTALL']='false'


def main(output):
    import cv2
    import numpy as np
    import torch
    if not torch.cuda.is_available() or torch.cuda.device_count()!=1:
        raise RuntimeError('Expose exactly one CUDA device')
    work=os.environ.get('MINIMAX_QA_WORK')
    if not work or not Path(work).is_dir():
        raise RuntimeError('Run under scripts/run_qa.py; MINIMAX_QA_WORK is required')
    os.chdir(work)
    os.environ['YOLO_CONFIG_DIR']=str(Path(work)/'ultralytics')
    from ultralytics import YOLO
    output=output.resolve()
    if not output.is_relative_to(STAGE) or output.suffix.lower()!='.npz':
        raise ValueError('Output must be an NPZ inside stage2')
    if output.exists(): raise FileExistsError(output)
    video=STAGE/'source.mp4';weights=resource('EXO_YOLO')
    if not video.is_file() or not weights.is_file(): raise FileNotFoundError('source.mp4 or yolo11m-pose.pt')
    model=YOLO(str(weights));cap=cv2.VideoCapture(str(video))
    keypoints=[];boxes=[];confidence=[]
    try:
        if (int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))!=(1920,1080):
            raise ValueError('Expected 1920x1080 source')
        if abs(cap.get(cv2.CAP_PROP_FPS)-30)>1e-6: raise ValueError('Expected 30 fps')
        while True:
            ok,img=cap.read()
            if not ok: break
            r=model.predict(img,device='cuda:0',imgsz=960,conf=.15,verbose=False)[0]
            b=r.boxes.xyxy.cpu().numpy();c=r.boxes.conf.cpu().numpy()
            if not len(b) or r.keypoints is None: raise ValueError(f'No pose in frame {len(keypoints)}')
            j=(c*np.prod(b[:,2:]-b[:,:2],axis=1)).argmax()
            keypoints.append(r.keypoints.data[j].cpu().numpy());boxes.append(b[j]);confidence.append(c[j])
            print(f'YOLO {len(keypoints)}/56',flush=True)
    finally:
        cap.release()
    keypoints=np.asarray(keypoints);boxes=np.asarray(boxes);confidence=np.asarray(confidence)
    if keypoints.shape!=(56,17,3) or boxes.shape!=(56,4) or confidence.shape!=(56,) or not all(np.isfinite(v).all() for v in (keypoints,boxes,confidence)):
        raise ValueError(f'Invalid output shapes: {keypoints.shape}, {boxes.shape}, {confidence.shape}')
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('xb') as f:
        np.savez(f,keypoints=keypoints,boxes=boxes,confidence=confidence)
    print(f'Saved {output}',flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,default=STAGE/'yolo.npz')
    main(p.parse_args().output)
