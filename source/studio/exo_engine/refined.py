"""Experimental refined egocentric controls from measured 2D joints and Pi3X.

Approximate, not a head-pose estimate or a fitted body. All outputs are isolated
in refined/. The script refuses to replace an existing result directory.
"""
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0,str(_Path(__file__).resolve().parent))
from exo_config import resource, work, setup
from progress_io import publish_progress
from camera_continuity import continue_rotations, ego_to_source, overlap_rotations

from pathlib import Path
from contextlib import ExitStack
import json
import math
import os
import sys
import time

import cv2
import numpy as np
import torch
from scipy.ndimage import gaussian_filter1d

HERE=work()
sys.path.insert(0,str(Path(__file__).resolve().parent))
import render as base

N=56
W,H=1920,1080


def progress(out, payload):
    publish_progress(out/'progress.json', payload)


def interpolate_bounded(values, valid, max_gap=5):
    """Only bridge short gaps; do not extrapolate unsupported motion."""
    out=values.copy();filled=np.zeros(len(valid),bool)
    ids=np.flatnonzero(valid)
    for left,right in zip(ids[:-1],ids[1:]):
        if right-left-1 <= max_gap:
            for i in range(left+1,right):
                f=(i-left)/(right-left);out[i]=(1-f)*values[left]+f*values[right];filled[i]=True
    return out,filled


def tracked_masks(masks, boxes, keypoints):
    """Shift/scale observed masks through at most five missing frames."""
    valid=np.any(masks,axis=(1,2));result=masks.copy(); propagated=[]; hull=[]
    mh,mw=masks.shape[1:]
    for i in range(N):
        if not valid[i]:
            nearby=[j for j in np.flatnonzero(valid) if abs(int(j)-i)<=5]
            if nearby:
                j=min(nearby,key=lambda x:abs(int(x)-i));a=boxes[j].astype(float);b=boxes[i].astype(float)
                aw,ah=a[2]-a[0],a[3]-a[1];bw,bh=b[2]-b[0],b[3]-b[1]
                if min(aw,ah,bw,bh)>1:
                    sx=np.clip(bw/aw,.6,1.6);sy=np.clip(bh/ah,.6,1.6)
                    M=np.float32([[sx,0,(b[0]-sx*a[0])*mw/W],[0,sy,(b[1]-sy*a[1])*mh/H]])
                    result[i]=cv2.warpAffine(masks[j],M,(mw,mh),flags=cv2.INTER_NEAREST)
                    propagated.append(i)
            if not result[i].any():
                pts=keypoints[i];ok=np.isfinite(pts).all(axis=1)&(pts[:,2]>=.3)
                if ok.sum()>=4:
                    xy=(pts[ok,:2]*[mw/W,mh/H]).astype(np.int32)
                    cv2.fillConvexPoly(result[i],cv2.convexHull(xy),1);hull.append(i)
        # Enlarge exclusion around head, including nose and eye region.
        pts=keypoints[i,:5];ok=np.isfinite(pts).all(axis=1)&(pts[:,2]>=.2)
        if ok.any():
            xy=np.mean(pts[ok,:2],axis=0)*[mw/W,mh/H]
            radius=max(4,int(max(0,boxes[i,2]-boxes[i,0])*mw/W*.13))
            cv2.circle(result[i],tuple(np.round(xy).astype(int)),radius,1,-1)
    return result,propagated,hull


def estimate_joints(points, confidence, masks, cameras, intrinsic, keypoints, landmarks, mp_observed):
    h,w=points.shape[1:3]; joints=np.full((N,17,3),np.nan);observed=np.zeros((N,17),bool)
    samples=np.zeros((N,17),int);depth_method=np.full((N,17),'missing',dtype='<U20');anchors=np.full(N,np.nan)
    # Eye/shoulder/elbow/wrist plus hip/knees are all driven by 2D coordinates.
    for i in range(N):
        mask=cv2.resize(masks[i],(w,h),interpolation=cv2.INTER_NEAREST).astype(bool)
        pts=keypoints[i]; torso=pts[[5,6,11,12]]
        good=torso[:,2]>=.3
        if good.sum()<2: continue
        xy=torso[good,:2]*[w/W,h/H]
        x0,y0=np.floor(np.min(xy,axis=0)).astype(int);x1,y1=np.ceil(np.max(xy,axis=0)).astype(int)
        x0=max(0,x0);x1=min(w,x1+1);y0=max(0,y0);y1=min(h,y1+1)
        if x1<=x0 or y1<=y0: continue
        cloud=points[i,y0:y1,x0:x1];c=confidence[i,y0:y1,x0:x1];m=mask[y0:y1,x0:x1]
        z=((cloud-cameras[i,:3,3])@cameras[i,:3,:3])[...,2]
        goodpix=m&np.isfinite(z)&(z>0)&np.isfinite(c)&(c>=.15)
        if goodpix.sum()<4: continue
        anchor=float(np.median(z[goodpix]));anchors[i]=anchor
        kinv=np.linalg.inv(intrinsic[i])
        for j,kp in enumerate(pts):
            if not np.isfinite(kp).all() or kp[2]<.25: continue
            u,v=kp[:2]*[w/W,h/H];x,y=np.round([u,v]).astype(int)
            x0,x1=max(0,x-5),min(w,x+6);y0,y1=max(0,y-5),min(h,y+6)
            if x1<=x0 or y1<=y0: continue
            block=points[i,y0:y1,x0:x1];c=confidence[i,y0:y1,x0:x1];m=mask[y0:y1,x0:x1]
            z=((block-cameras[i,:3,3])@cameras[i,:3,:3])[...,2]
            ok=m&np.isfinite(z)&(z>0)&np.isfinite(c)&(c>=.15)&(np.abs(z-anchor)<=max(.15,.16*anchor))
            count=int(ok.sum());samples[i,j]=count
            if count>=3:
                zj=float(np.median(z[ok]));depth_method[i,j]='local_masked'
            else:
                zj=anchor;depth_method[i,j]='torso_depth_prior'
            ray=kinv@np.array([u,v,1.]);local=ray*(zj/ray[2]);joints[i,j]=cameras[i,:3,:3]@local+cameras[i,:3,3]
            observed[i,j]=True
    filled=np.zeros((N,17),bool)
    for j in range(17):
        joints[:,j],filled[:,j]=interpolate_bounded(joints[:,j],observed[:,j],5)
    # Smooth only supported contiguous runs, without inventing positions across gaps.
    for j in range(17):
        valid=observed[:,j]|filled[:,j];idx=np.flatnonzero(valid)
        for run in np.split(idx,np.where(np.diff(idx)>1)[0]+1):
            if len(run)>1: joints[run,j]=gaussian_filter1d(joints[run,j],1.0,axis=0,mode='nearest')
    return joints,observed,filled,samples,depth_method,anchors


def estimate_cameras(joints, observed, filled, source_poses, down, shared=None):
    valid=observed|filled;eye=np.full((N,3),np.nan);measured=np.zeros(N,bool);method=[]
    # Eye-to-shoulder offsets come only from frames with both supports.
    offsets=[]
    for i in range(N):
        eyes=[j for j in (1,2) if valid[i,j]]
        if eyes and valid[i,5] and valid[i,6]:
            offsets.append(joints[i,eyes].mean(axis=0)-joints[i,[5,6]].mean(axis=0))
    if len(offsets)<3: raise ValueError('Insufficient eye/shoulder observations for head offset')
    offset=np.median(offsets,axis=0)
    for i in range(N):
        eyes=[j for j in (1,2) if valid[i,j]]
        if eyes:
            eye[i]=joints[i,eyes].mean(axis=0);measured[i]=any(observed[i,j] for j in eyes);method.append('eyes' if measured[i] else 'eyes_interpolated')
        elif valid[i,0]:
            eye[i]=joints[i,0];method.append('nose_proxy')
        elif valid[i,5] and valid[i,6]:
            eye[i]=joints[i,[5,6]].mean(axis=0)+offset;method.append('shoulder_offset_proxy')
        else: method.append('missing')
    supported=np.isfinite(eye).all(axis=1);eye,bridge=interpolate_bounded(eye,supported,5)
    for i in np.flatnonzero(bridge): method[i]='short_gap_interpolation'
    if not np.isfinite(eye).all():
        raise ValueError(f'Head trajectory unsupported beyond five frames: {np.flatnonzero(~np.isfinite(eye).all(axis=1)).tolist()}')
    eye=gaussian_filter1d(eye,1.5,axis=0,mode='nearest')
    velocity=gaussian_filter1d(np.gradient(eye,axis=0),3.,axis=0,mode='nearest')
    fallback=source_poses[0,:3,2].copy() if shared is None else shared[0,:,2].copy()
    fallback-=down*np.dot(fallback,down)
    if shared is not None and np.linalg.norm(fallback)<1e-8:
        fallback=np.cross(shared[0,:,0],down)
    fallback=base.normal(fallback)
    directions=[];low=[];shoulder_used=[];hand_aim=[];pitch=[]
    for i in range(N):
        if shared is not None and i < len(shared):
            f=shared[i,:,2]
            horizontal=f-down*np.dot(f,down)
            if np.linalg.norm(horizontal)>1e-8: fallback=base.normal(horizontal)
            directions.append(f)
            continue
        f=velocity[i]-down*np.dot(velocity[i],down)
        if np.linalg.norm(f)<.003: f=fallback;low.append(i)
        else:
            f=base.normal(f)
            if np.dot(f,fallback)<-.3: f=fallback
        if valid[i,5] and valid[i,6]:
            s=joints[i,6]-joints[i,5];s-=down*np.dot(s,down)
            if np.linalg.norm(s)>1e-4:
                cand=base.normal(np.cross(s,down))
                if np.dot(cand,f)<0: cand=-cand
                if np.dot(cand,f)>.35:
                    f=base.normal(.75*f+.25*cand);shoulder_used.append(i)
        fallback=f
        # Baseline downward angle is a stated heuristic, not measured gaze.
        f=base.normal(f+.50*down)
        hands=[j for j in (9,10) if valid[i,j] and observed[i,j]]
        if hands:
            target=joints[i,hands].mean(axis=0)-eye[i]
            horizontal=target-down*np.dot(target,down)
            if np.linalg.norm(horizontal)>.05 and np.dot(horizontal,f)>0 and np.dot(target,down)>.05:
                aim=base.normal(target)
                if np.dot(aim,f)>.45:
                    f=base.normal(.75*f+.25*aim);hand_aim.append(i)
        directions.append(f)
    directions=gaussian_filter1d(np.stack(directions),2.,axis=0,mode='nearest')
    out=np.tile(np.eye(4),(N,1,1))
    out[:,:3,3]=eye
    for i,f in enumerate(directions):
        if shared is not None and i < len(shared):
            continue
        f=base.normal(f);right=base.normal(np.cross(down,f));camera_down=base.normal(np.cross(f,right))
        out[i,:3,:3]=np.stack((right,camera_down,f),axis=1)
        pitch.append(float(math.degrees(math.asin(np.clip(np.dot(f,down),-1,1)))))
    if shared is not None:
        continue_rotations(out[:,:3,:3],shared)
        pitch=np.degrees(np.arcsin(np.clip(out[:,:3,2]@down,-1,1))).tolist()
    return out,method,measured,low,shoulder_used,hand_aim,pitch


def body_proxy(joints, observed, filled, ego, K, hw):
    """Thin arms only, no unobserved fingers or floating head/torso blobs."""
    image=np.full((*hw,3),255,np.uint8);count=0
    valid=observed|filled
    camera=(joints-ego[:3,3])@ego[:3,:3]
    for a,b,radius in ((5,7,.035),(7,9,.027),(6,8,.035),(8,10,.027)):
        if not valid[a] or not valid[b] or not np.isfinite(camera[[a,b]]).all(): continue
        v0,v1=camera[a],camera[b]
        if np.linalg.norm(v0-v1)>1.2: continue
        # Keep the measured portion in front of the near plane; clip a bone
        # crossing the plane instead of discarding its visible hand.
        near=.10
        if max(v0[2],v1[2])<=near: continue
        if v0[2]<near: v0=v0+(v1-v0)*((near-v0[2])/(v1[2]-v0[2]))
        if v1[2]<near: v1=v1+(v0-v1)*((near-v1[2])/(v0[2]-v1[2]))
        p0=K@v0;p1=K@v1;p0=p0[:2]/p0[2];p1=p1[:2]/p1[2]
        thickness=int(np.clip(K[0,0]*radius*2/min(v0[2],v1[2]),2,42))
        if max(np.abs(np.r_[p0,p1]))>5000: continue
        axy=tuple(np.round(p0).astype(int));bxy=tuple(np.round(p1).astype(int))
        cv2.line(image,axy,bxy,(105,105,105),thickness,cv2.LINE_AA)
        cv2.circle(image,bxy,max(1,thickness//2),(125,125,125),-1,cv2.LINE_AA)
        count+=1
    return image,count,int(np.any(image!=255,axis=-1).sum())


def main():
    if not torch.cuda.is_available() or torch.cuda.device_count()!=1:
        raise RuntimeError('Expose exactly one CUDA device')
    scene=HERE/'scene';out=HERE/'refined';out.mkdir(exist_ok=False)
    started=time.monotonic();progress(out,{'status':'running','stage':'loading'})
    points=np.load(scene/'points.npy',mmap_mode='r');depth=np.load(scene/'depth.npy',mmap_mode='r');conf=np.load(scene/'confidence.npy',mmap_mode='r')
    with np.load(scene/'cameras.npz',allow_pickle=False) as a: poses=a['c2w'].copy();source_k=a['intrinsics'].copy()
    with np.load(HERE/'pose.npz',allow_pickle=False) as a:
        landmarks=a['landmarks'].copy();masks=a['masks'].copy();mp_observed=a['mp_observed'].copy()
    with np.load(HERE/'yolo.npz',allow_pickle=False) as a: kp=a['keypoints'].copy();boxes=a['boxes'].copy()
    if points.shape[0]!=N or depth.shape!=points.shape[:-1] or conf.shape!=depth.shape or kp.shape!=(N,17,3):
        raise ValueError('Input arrays are not the fixed 56-frame clip')
    masks,propagated,hull=tracked_masks(masks,boxes,kp)
    joints,observed,filled,samples,methods,anchors=estimate_joints(points,conf,masks,poses,source_k,kp,landmarks,mp_observed)
    down,ground,support=base.fit_ground(points,conf,masks,poses)
    previous=os.environ.get('EXO_PREVIOUS_GEOMETRY')
    shared=overlap_rotations(previous,int(os.environ['EXO_OVERLAP']),poses) if previous else None
    cameras,head_method,measured,low,shoulder_used,hand_aim,pitch=estimate_cameras(joints,observed,filled,poses,down,shared)
    h,w=depth.shape[1:];rgb=base.decode_rgb(HERE/'source.mp4',N,h,w)
    hw,K,rays=base.projection_geometry()
    lattice=base.LatticeRenderer(rays,base.STYLE,'cuda:0');rel=np.linalg.inv(cameras[0])@cameras
    coverage=[];body_pixels=[];arm_segments=[]
    with torch.inference_mode(),ExitStack() as stack:
        writers={name:stack.enter_context(base.video_writer(out/(name+'.mp4'),hw,30,faststart=True)) for name in ('prior','body4d','lattice')}
        for i in range(N):
            mask=cv2.resize(masks[i],(w,h),interpolation=cv2.INTER_NEAREST).astype(bool)
            mask=cv2.dilate(mask.astype(np.uint8),np.ones((7,7),np.uint8)).astype(bool)
            ok=np.isfinite(points[i]).all(-1)&np.isfinite(conf[i])&(conf[i]>=.1)&~base.depth_edges(depth[i],.03)
            prior,covered,_,_=base.render_frame(points[i],rgb[i],depth[i],source_k[i],poses[i],cameras[i],K,hw,ok,mask,1.,radius_source_px=1.5,dist_thresh_px=5.,exclusion_radius=10.,neighbor_filter=True,background=(255.,0.,255.))
            body,count,pixels=body_proxy(joints[i],observed[i],filled[i],cameras[i],K,hw)
            grid=lattice.render(rel[i]);grid=cv2.GaussianBlur(grid,(3,3),sigmaX=.5,sigmaY=.5,borderType=cv2.BORDER_REPLICATE)
            for name,frame in (('prior',prior),('body4d',body),('lattice',grid)):writers[name](frame)
            coverage.append(float(covered.mean()));body_pixels.append(pixels);arm_segments.append(count)
            if i%5==0:progress(out,{'status':'running','stage':'render','frame':i+1,'frames':N,'seconds':round(time.monotonic()-started,2)})
    np.savez_compressed(out/'geometry.npz',ego_c2w=cameras,joints_world=joints,joint_observed=observed,joint_interpolated=filled,
                        depth_samples=samples,depth_method=methods,torso_depth=anchors,head_measured=measured,
                        camera_to_lattice=rel,intrinsics=K,ego_image_hw=hw,ego_to_source=ego_to_source(cameras,poses))
    metrics={'status':'ok','frames':N,'fps':30,'method':'YOLO 2D + mask-constrained Pi3X depth; approximate arms and travel-based view',
             'camera_overlap':len(shared) if shared is not None else 0,
             'eye_measured_frames':int(measured.sum()),'head_method':head_method,'mask_propagated_frames':propagated,
             'mask_hull_fallback_frames':hull,'low_motion_frames':low,'shoulder_direction_frames':shoulder_used,
             'hand_direction_frames':hand_aim,'pitch_degrees':pitch,'ground_plane_support':float(support),
             'projection_coverage':coverage,'body_visible_pixels':body_pixels,'arm_segments':arm_segments,
             'local_joint_depth_samples':int((methods=='local_masked').sum()),'torso_depth_prior_count':int((methods=='torso_depth_prior').sum()),
             'short_gap_joint_interpolations':int(filled.sum()),'seconds':time.monotonic()-started,
             'limitations':['Eye gaze and true head rotation are not measured; pitch and hand-directed gaze are heuristics.',
                 'Pi3X depth on a moving person can be wrong; individual joint depths may use a shared torso-depth prior.',
                 'No contact inference or unseen fingers; proxy arms are shown only when supported and in front of camera.',
                 'Head mask and gap propagation are approximations, not instance segmentation ground truth.']}
    (out/'metrics.json').write_text(json.dumps(metrics,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    progress(out,metrics)


if __name__=='__main__':main()
