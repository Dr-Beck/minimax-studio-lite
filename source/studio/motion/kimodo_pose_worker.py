from pathlib import Path
import json, sys
cfg=json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
shift=float(cfg["event_time"])-5.5
pose=cfg["pose"]
import numpy as np,torch
from scipy.spatial.transform import Rotation as R
from kimodo.skeleton import SOMASkeleton77
from kimodo.viz.soma_skin import SOMASkin
p=Path(sys.argv[1]).resolve().parent; sk=SOMASkeleton77();s=SOMASkin(sk);names=list(sk.bone_order_names);idx=names.index
m=np.load(p/'selected.npz');base=m['posed_joints'];rots=m['global_rot_mats']
def norm(v):return v/max(np.linalg.norm(v),1e-9)
def align(a,b):
 a,b=norm(a),norm(b);v=np.cross(a,b);return R.from_rotvec(norm(v)*np.arctan2(np.linalg.norm(v),a@b)).as_matrix()
def ease(t,a,b):
 u=np.clip((t-a)/(b-a),0,1);return u*u*(3-2*u)
def mix(a,b,k):return a+(b-a)*k
def partial(mat,k):return R.from_rotvec(R.from_matrix(mat).as_rotvec()*k).as_matrix()
# Measure the pad on the actual distal skin, with the flexion side facing the glass.
rest=s.bind_rig_transform.numpy()
bind=rest[:,:3,3]
dist=idx('LeftHandIndex4')
tip=idx('LeftHandIndexEnd')
axis_bind=norm(bind[tip]-bind[dist])
early=norm(bind[idx('LeftHandIndex3')]-bind[idx('LeftHandIndex2')])
palmar=norm(axis_bind-early*(early@axis_bind))
palmar=norm(palmar-axis_bind*(axis_bind@palmar))
def basis(axis,normal):
 x=norm(axis); z=norm(normal-x*(x@normal))
 return np.stack([x,np.cross(z,x),z],axis=1)
indices=s.lbs_indices.numpy(); weights=s.lbs_weights.numpy()
distal=np.flatnonzero(np.sum(weights*np.isin(indices,[dist,tip]),axis=1)>.55)
surface=s.bind_vertices.numpy()[distal]
local_surface=(surface-bind[dist])@rest[dist,:3,:3]
def contact_patch(j,r,screen):
 rot=r[dist]@rest[dist,:3,:3].T
 direction=screen@norm([-.97,-.16,.14])
 goal=basis(direction,screen[:,2])@basis(rot@axis_bind,rot@palmar).T
 points=j[dist]+local_surface@r[dist].T
 leading=np.argmax((points-j[dist])@goal.T@screen[:,2])
 return goal,points[leading]
# Construct the hand coordinate system from the knuckles and wrist.
w=idx('LeftHand')
mcp=lambda f: idx('LeftHand'+f+'2')
long=norm(bind[mcp('Middle')]-bind[w])
across=bind[mcp('Index')]-bind[mcp('Pinky')]
inner=norm(np.cross(long,across))
# For this left SOMA bind pose the palm faces medially towards the torso.
assert inner[0]<-.6
rest_palm=basis(long,inner)
def tap_pose(j,r,screen,weight):
 goal=basis(screen@norm([-.70,.66,.25]),screen[:,2])@rest_palm.T@R.from_euler('y', float(pose['palm_roll_degrees']), degrees=True).as_matrix()
 wrist0=j[w].copy()
 hand=[k for k,n in enumerate(names) if n.startswith('LeftHand')]
 target_j=wrist0+(bind-bind[w])@goal.T
 target_r=goal@rest[:,:3,:3]
 def turn(chain,axis,normal):
  k=chain[0]; initial=goal@norm(bind[chain[1]]-bind[k])
  change=basis(axis,normal)@basis(initial,goal@inner).T
  target_j[chain]=target_j[k]+(target_j[chain]-target_j[k])@change.T
  target_r[k]=change@target_r[k]
 # Give each phalanx its own pitch; preserve the roll of the palm.
 chain=[idx('LeftHandIndex'+sfx) for sfx in ('2','3','4','End')]
 for n,pitch in enumerate((.33,.45,.24)):
  k=chain[n]; direction=screen@norm([-.70,.66,pitch])
  delta=direction*np.linalg.norm(bind[chain[n+1]]-bind[k])
  target_j[chain[n+1:]]+=target_j[k]+delta-target_j[chain[n+1]]
  init=norm(bind[chain[n+1]]-bind[k])
  rot=basis(direction,screen[:,2])@basis(init,inner).T
  target_r[k]=rot@rest[k,:3,:3]
 target_r[tip]=rot@rest[tip,:3,:3]
 # Fold resting fingers towards the palmar surface.
 for f in ('Middle','Ring','Pinky'):
  cs=[idx('LeftHand'+f+suffix) for suffix in ('2','3','4','End')]
  for n,angle in enumerate((22,32,17)):
   k=cs[n]; ax=norm(np.cross(target_j[cs[n+1]]-target_j[k],goal@inner))
   q=R.from_rotvec(ax*np.deg2rad(angle)).as_matrix()
   target_j[cs[n:]]=target_j[k]+(target_j[cs[n:]]-target_j[k])@q.T
   target_r[cs[n:]]=q@target_r[cs[n:]]
 pts=target_j[dist]+local_surface@target_r[dist].T
 pad=pts[np.argmax((pts-target_j[dist])@screen[:,2])]
 for k in hand:
  j[k]=mix(j[k],target_j[k],weight)
  r[k]=partial(target_r[k]@r[k].T,weight)@r[k]
 return pad-wrist0
vertices=np.lib.format.open_memmap(p/'verts.npy',mode='w+',dtype='f4',shape=(max(175,int(np.ceil((float(cfg["event_time"])+1.0)*24))),len(s.bind_vertices),3))
centers=[];tilts=[];saved_j=[];saved_r=[]
for i in range(len(vertices)):
 t=i/24;fr=min(len(base)-1,round(t*30));j=base[fr].copy();r=rots[fr].copy(); orig=j.copy()
 def swing(ids,pivot,rot):
  for q in ids:j[q]=pivot+rot@(j[q]-pivot);r[q]=rot@r[q]
 lift=ease(t,1.05,2.68);head=ease(t,.17,1.44);a=ease(t,3.9+shift,5.28+shift)*(1-ease(t,5.64+shift,6.38+shift))
 center=mix(np.array([-.22,1.025,.26]),np.array([-.09,1.355,.40]),lift)+(j[idx('Chest')]-base[0,idx('Chest')])*.72*lift
 tilt=.08+.22*lift; tiltmat=R.from_euler('x',tilt).as_matrix()
 eyes=(j[idx('LeftEye')]+j[idx('RightEye')])/2
 ray=norm(center-eyes);face=r[idx('Head')]@np.array([0.,0.,1.])
 rot=partial(align(face,ray),head*float(pose["gaze_strength"]))
 neck=idx('Neck1');ids=list(range(neck,idx('RightEye')+1))
 for q in ids:
  amount=.28 if names[q]=='Neck1' else .62 if names[q]=='Neck2' else 1.
  part=partial(rot,amount);j[q]=orig[neck]+part@(orig[q]-orig[neck]);r[q]=part@r[q]
 for side in ['Right','Left']:
  A,B,C=[idx(side+x) for x in ['Arm','ForeArm','Hand']]
  fingers=[k for k,n in enumerate(names) if n.startswith(side+'Hand')];end=idx(side+'HandIndexEnd')
  finger=j[end]-j[C]
  if side=='Right':
   wrist=center+tiltmat@np.array([-.056,-.074,.030])
   grip=ease(t,.19,.92)
   before=orig[C]+np.array([-.075,-.045,-.095])*(1-grip)
   wrist=mix(before,wrist,grip)
   desired=partial(align(finger,tiltmat@np.array([.30,.85,.46])),grip)
  else:
   press=ease(t,5.27+shift,5.5+shift)*(1-ease(t,5.54+shift,5.85+shift))
   contact=center+tiltmat@np.array([0.,0.,-.0065-.018*(1-press)+float(pose["contact_offset"])])
   offset=tap_pose(j,r,tiltmat,a)
   desired=np.eye(3)
   wrist=mix(j[C],contact-offset,a)
  sh=j[A].copy();el=j[B].copy();wr=j[C].copy();axis=norm(wrist-sh);l1=np.linalg.norm(el-sh);l2=np.linalg.norm(wr-el);d=min(l1+l2-.0001,np.linalg.norm(wrist-sh));wrist=sh+d*axis
  mid=(l1*l1-l2*l2+d*d)/(2*d);pole=(el-sh) if side=='Left' else np.array([-.55,-.65,-.15]);pole=norm(pole-axis*(pole@axis))
  target_elbow=sh+axis*mid+pole*np.sqrt(max(0,l1*l1-mid*mid));upper=align(el-sh,target_elbow-sh);lower=align(wr-el,wrist-target_elbow)
  r[A]=upper@r[A];r[B]=lower@r[B];j[B]=target_elbow
  swing(fingers,wr,desired)
  j[fingers]+=wrist-wr
  if side=='Right':
   thumb=[k for k in fingers if names[k].startswith('RightHandThumb')]
   start=thumb[0];dest=center+tiltmat@np.array([-.039,-.037,-.006])
   swing(thumb,j[start].copy(),partial(align(j[thumb[-1]]-j[start],dest-j[start]),grip))
   for fingername in ('Index','Middle','Ring','Pinky'):
    chain=[k for k in fingers if names[k].startswith('RightHand'+fingername)]
    for n,k in enumerate(chain[1:-1],start=1):
     inward=norm(center+tiltmat@np.array([.020,-.013,.016])-j[k])
     fold=partial(align(j[chain[-1]]-j[k],inward),.65*grip)
     swing(chain[n:],j[k].copy(),fold)
 saved_j.append(j);saved_r.append(r);centers.append(center);tilts.append(tilt)
 vertices[i]=s.skin(torch.from_numpy(r[None]),torch.from_numpy(j[None]),rot_is_global=True)[0].numpy()
np.savez(p/'track.npz',centers=centers,tilts=tilts,posed_joints=saved_j,global_rot_mats=saved_r)




