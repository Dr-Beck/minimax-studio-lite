"""Sub-frame sampling of imported SOMA animation without matrix interpolation."""
import numpy as np
import torch
from scipy.spatial.transform import Rotation, Slerp


def sample_imported(positions, rotations, source_fps, output_fps, skeleton):
    n=len(positions); duration=(n-1)/source_fps
    count=max(1,int(np.ceil(duration*output_fps-1e-10))+1)
    times=np.minimum(np.arange(count)/output_fps,duration)
    return sample_at(positions, rotations, source_fps, times, skeleton)


def sample_at(positions, rotations, source_fps, times, skeleton):
    n=len(positions)
    times=np.asarray(times,dtype=float)
    if n==1: return positions.copy(), rotations.copy()
    source_times=np.arange(n)/source_fps
    local=rotations.copy()
    for i,parent in enumerate(skeleton.joint_parents.tolist()):
        if parent>=0: local[:,i]=np.swapaxes(rotations[:,parent],-1,-2)@rotations[:,i]
    sampled=np.stack([Slerp(source_times,Rotation.from_matrix(local[:,i]))(times).as_matrix() for i in range(local.shape[1])],axis=1).astype('f4')
    roots=np.stack([np.interp(times,source_times,positions[:,skeleton.root_idx,i]) for i in range(3)],axis=1).astype('f4')
    gr,p,_=skeleton.fk(torch.from_numpy(sampled),torch.from_numpy(roots)); p=p.numpy(); gr=gr.numpy()
    # Keep stored values exactly at coincident source frames.
    indices=np.rint(times*source_fps).astype(int); exact=np.abs(times*source_fps-indices)<1e-7
    p[exact]=positions[indices[exact]]; gr[exact]=rotations[indices[exact]]
    return p,gr
