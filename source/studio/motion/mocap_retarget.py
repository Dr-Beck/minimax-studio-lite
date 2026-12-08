"""Experimental named human-skeleton retargeting to SOMA77.

Output requires visual review: bone rotations cannot reconstruct source IK contacts.
"""
import re
import numpy as np
import torch
from scipy.spatial.transform import Rotation, Slerp
from scipy.ndimage import gaussian_filter1d


def bvh_read(path):
    if path.stat().st_size > 256*1024*1024: raise ValueError('BVH is too large')
    text = path.read_text(encoding='utf-8-sig')
    if len(text) > 256*1024*1024: raise ValueError('BVH is too large')
    hierarchy, motion = text.split('MOTION', 1)
    tokens = iter(re.findall(r'[^\s{}]+|[{}]', hierarchy))
    if next(tokens) != 'HIERARCHY': raise ValueError('Invalid BVH hierarchy')
    nodes, stack = [], []
    for token in tokens:
        if token in ('ROOT', 'JOINT'):
            name = next(tokens)
            if next(tokens) != '{' or len(stack)>128 or len(nodes)>1024: raise ValueError('Invalid BVH hierarchy')
            nodes.append({'name':name, 'parent':stack[-1] if stack else -1, 'offset':None, 'channels':[]})
            stack.append(len(nodes)-1)
        elif token == 'End':
            if next(tokens) != 'Site' or next(tokens) != '{' or next(tokens) != 'OFFSET': raise ValueError('Invalid end site')
            for _ in range(3): next(tokens)
            if next(tokens) != '}': raise ValueError('Invalid end site')
        elif token == 'OFFSET': nodes[stack[-1]]['offset'] = [float(next(tokens)) for _ in range(3)]
        elif token == 'CHANNELS': nodes[stack[-1]]['channels'] = [next(tokens) for _ in range(int(next(tokens)))]
        elif token == '}': stack.pop()
        else: raise ValueError('Invalid BVH token '+token)
    lines=motion.strip().splitlines(); count=int(lines[0].split(':')[1]); fps=1/float(lines[1].split(':')[1])
    if count<2 or count>100000 or not 0<fps<=1000: raise ValueError('Invalid BVH duration or FPS')
    if count*len(nodes)>2_000_000: raise ValueError('BVH requires more memory than this experimental importer supports')
    values=np.loadtxt(lines[2:],dtype=float,ndmin=2)
    if len(values)!=count or not np.isfinite(values).all(): raise ValueError('Invalid BVH frames')
    positions=np.empty((count,len(nodes),3)); global_rots=np.empty((count,len(nodes),3,3)); rest=np.empty((len(nodes),3)); col=0
    for i,node in enumerate(nodes):
        local=np.broadcast_to(node['offset'],(count,3)).copy(); axes=''; angles=[]
        for channel in node['channels']:
            if channel.endswith('position'): local[:, 'XYZ'.index(channel[0])] += values[:,col]
            elif channel.endswith('rotation'): axes+=channel[0]; angles.append(values[:,col])
            else: raise ValueError('Unsupported BVH channel '+channel)
            col+=1
        rot=Rotation.from_euler(axes,np.stack(angles,axis=1),degrees=True).as_matrix() if axes else np.broadcast_to(np.eye(3),(count,3,3))
        parent=node['parent']; rest[i]=np.asarray(node['offset'])+(rest[parent] if parent>=0 else 0)
        if parent<0: positions[:,i]=local; global_rots[:,i]=rot
        else:
            positions[:,i]=positions[:,parent]+np.einsum('tij,tj->ti',global_rots[:,parent],local)
            global_rots[:,i]=global_rots[:,parent]@rot
    if col != values.shape[1]: raise ValueError('BVH channel count mismatch')
    return [n['name'] for n in nodes], [n['parent'] for n in nodes], rest*.01, positions*.01, global_rots, np.broadcast_to(np.eye(3),(len(nodes),3,3)), fps


def retarget(skeleton, names, rest, positions, rotations, rest_rots, fps=30):
    keys={re.sub(r'[^a-z0-9]','',n.lower()).removeprefix('mixamorig'):i for i,n in reversed(list(enumerate(names)))}
    aliases={'Hips':['hips','hip'], 'Spine1':['spine','abdomen'], 'Spine2':['spine1','chest'],
      'Chest':['spine2','chest'], 'Neck1':['neck'], 'Head':['head']}
    for side,letter in [('Left','l'),('Right','r')]:
        aliases.update({side+'Shoulder':[side.lower()+'shoulder',letter+'collar'],side+'Arm':[side.lower()+'arm',letter+'shldr'],
          side+'ForeArm':[side.lower()+'forearm',letter+'forearm'],side+'Hand':[side.lower()+'hand',letter+'hand'],
          side+'Leg':[side.lower()+'upleg',letter+'thigh'],side+'Shin':[side.lower()+'leg',letter+'shin'],
          side+'Foot':[side.lower()+'foot',letter+'foot'],side+'ToeBase':[side.lower()+'toebase']})
    mapping={t:next((keys[n] for n in candidates if n in keys),None) for t,candidates in aliases.items()}
    required=['Hips','LeftArm','RightArm','LeftForeArm','RightForeArm','LeftLeg','RightLeg','LeftShin','RightShin']
    if any(mapping[k] is None for k in required): raise ValueError('Unrecognized human skeleton; required joints not found')
    neutral=skeleton.neutral_joints.numpy(); target_names=skeleton.bone_order_names; hip=mapping['Hips']
    si=[mapping[k] for k in ['LeftLeg','LeftShin','LeftFoot']]
    if any(x is None for x in si): raise ValueError('Cannot determine source leg length')
    ti=[target_names.index(k) for k in ['LeftLeg','LeftShin','LeftFoot']]
    source_len=np.linalg.norm(rest[si[1]]-rest[si[0]])+np.linalg.norm(rest[si[2]]-rest[si[1]])
    target_len=np.linalg.norm(neutral[ti[1]]-neutral[ti[0]])+np.linalg.norm(neutral[ti[2]]-neutral[ti[1]])
    if source_len<1e-5: raise ValueError('Source leg length is zero')
    root=(positions[:,hip]-rest[hip])*(target_len/source_len)+neutral[skeleton.root_idx]
    # Source world height is measured from its floor; subtracting the bind-pose
    # hip height here would bury FBX characters by approximately one metre.
    root[:,1] = positions[:,hip,1]*(target_len/source_len)
    count=len(positions); global_target=np.tile(np.eye(3,dtype=np.float32),(count,len(target_names),1,1))
    parents=skeleton.joint_parents.tolist()
    for i,name in enumerate(target_names):
        src=mapping.get(name)
        if src is not None: global_target[:,i]=rotations[:,src]@rest_rots[src].T
        elif parents[i]>=0: global_target[:,i]=global_target[:,parents[i]]
    # Align each recorded limb segment to its observed world-space direction.
    # This compensates for different source A/T rest poses while retaining the
    # source rotation's twist as far as a single segment permits.
    for side in ('Left','Right'):
        for a,b in [('Shoulder','Arm'),('Arm','ForeArm'),('ForeArm','Hand'),('Leg','Shin'),('Shin','Foot')]:
            an,bn=side+a,side+b; sa,sb=mapping.get(an),mapping.get(bn)
            if sa is None or sb is None: continue
            ia,ib=target_names.index(an),target_names.index(bn)
            v=np.einsum('tij,j->ti',global_target[:,ia],neutral[ib]-neutral[ia]); w=positions[:,sb]-positions[:,sa]
            vnorm=np.linalg.norm(v,axis=1); wnorm=np.linalg.norm(w,axis=1)
            valid=(vnorm>1e-8)&(wnorm>1e-8)
            v[valid]/=vnorm[valid,None]; w[valid]/=wnorm[valid,None]
            cross=np.cross(v,w); dot=np.sum(v*w,axis=1); quat=np.column_stack([cross,1+dot])
            opposite=valid & (dot < -0.99999)
            if opposite.any():
                axis=np.cross(v[opposite],np.array([1.,0.,0.])); bad=np.linalg.norm(axis,axis=1)<1e-5
                axis[bad]=np.cross(v[opposite][bad],np.array([0.,1.,0.]))
                axis/=np.linalg.norm(axis,axis=1)[:,None]; quat[opposite,:3]=axis; quat[opposite,3]=0
            quat[~valid]=[0,0,0,1]
            global_target[:,ia]=Rotation.from_quat(quat).as_matrix()@global_target[:,ia]
    local=global_target.copy()
    for i,parent in enumerate(parents):
        if parent>=0: local[:,i]=np.swapaxes(global_target[:,parent],-1,-2)@global_target[:,i]
    global_out, posed, _=skeleton.fk(torch.from_numpy(local),torch.from_numpy(root.astype('f4')))
    # Estimate floor clearance relative to the source's lowest recorded foot.
    # Follow the source's vertical foot motion (including jumps), compensating
    # for different target foot shape and proportions, with a smooth offset.
    source_feet=[mapping.get('LeftFoot'),mapping.get('RightFoot')]
    target_feet=[target_names.index(n) for n in ('LeftFoot','LeftToeBase','LeftToeEnd','RightFoot','RightToeBase','RightToeEnd')]
    if all(i is not None for i in source_feet) and np.min(positions[:,source_feet,1]) >= -0.03:
        target_low=posed[:,target_feet,1].min(dim=1).values.numpy()
        if target_low.min() < -0.03:
            source_low=positions[:,source_feet,1].min(axis=1)
            desired=(source_low-source_low.min())*(target_len/source_len)
            correction=gaussian_filter1d(desired-target_low, sigma=max(1.,fps*.01), mode='nearest')
            correction=np.maximum(correction,-target_low)
            posed[:,:,1] += torch.from_numpy(correction.astype('f4'))[:,None]
    return posed.numpy(), global_out.numpy()
