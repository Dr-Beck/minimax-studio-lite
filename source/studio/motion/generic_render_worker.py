from pathlib import Path
import json, math, sys
import av, moderngl as gl, numpy as np, trimesh
from PIL import Image
from camera_tracking import default_hip_frame, follow_offset
P=Path(sys.argv[1]); cfg=json.loads((P/'scene.json').read_text(encoding='utf-8')); pose=json.loads((P/'pose-samples.json').read_text(encoding='utf-8'))
joints=np.asarray(pose['joints']); names=pose['names']; vertices=np.load(P/'verts.npy',mmap_mode='r'); faces=np.load(P/'faces.npy')
W,H=cfg.get('preview_size', [960,540]); FPS=24
ctx=gl.create_standalone_context(); fb=ctx.simple_framebuffer((W,H)); fb.use(); ctx.enable(gl.DEPTH_TEST)
prog=ctx.program(vertex_shader='''#version 330
in vec3 pos; uniform mat4 vp; out vec3 world; void main(){world=pos;gl_Position=vp*vec4(pos,1);}''',fragment_shader='''#version 330
in vec3 world; uniform vec3 base; out vec4 c; void main(){vec3 n=normalize(cross(dFdx(world),dFdy(world)));float l=.58+.42*abs(dot(n,normalize(vec3(-.5,.85,.65))));c=vec4(base*l,1);}''')
def mesh(v,f):
 b=ctx.buffer(np.asarray(v,dtype='f4').tobytes()); ib=ctx.buffer(np.asarray(f,dtype='i4').tobytes());return ctx.vertex_array(prog,[(b,'3f','pos')],index_buffer=ib),b
def box(size,center,yaw=0):
 m=trimesh.creation.box(extents=size); angle=math.radians(yaw); rot=np.array([[math.cos(angle),0,math.sin(angle)],[0,1,0],[-math.sin(angle),0,math.cos(angle)]]);return mesh(m.vertices@rot.T+center,m.faces)
def unit(v): return v/max(np.linalg.norm(v),1e-9)
def view(eye,target):
 f=unit(target-eye); up=np.array([0.,1.,0.]) if abs(f[1])<.999 else np.array([0.,0.,-1.]); right=unit(np.cross(f,up)); m=np.eye(4);m[:3,:3]=np.stack([right,np.cross(right,f),-f]);m[:3,3]=-m[:3,:3]@eye; return m
allpts=joints.reshape(-1,3); lo=allpts.min(axis=0); hi=allpts.max(axis=0); center=(lo+hi)/2; center[1]=max(.8,center[1]); extent=max(2.,float(np.max(hi-lo))); distance=max(2.,float(np.max(np.ptp(joints,axis=1))))*2.2
prop=cfg['prop']; pos=np.array(prop.get('position',[0,0,0]),float); yaw=float(prop.get('yaw_degrees',0)); height=float(prop.get('seat_height',0))
if prop.get('type')=='chair' and prop.get('anchor','auto')=='auto':
 last=joints[-1]; hip=last[names.index('Hips')]; pos+=np.array([hip[0],0,hip[2]])
 try:
  knees=(last[names.index('LeftShin')]+last[names.index('RightShin')])/2
  front=knees-hip; front[1]=0
  if np.linalg.norm(front)<.03:
   across=last[names.index('RightShoulder')]-last[names.index('LeftShoulder')]
   front=np.array([-across[2],0,across[0]])
  yaw+=math.degrees(math.atan2(front[0],front[2]))
 except ValueError: pass
 if height<=0: height=max(.18,float(hip[1])-.09)
if height<=0: height=.45
stage=[(box([max(8,extent*4),.06,max(8,extent*4)],[center[0],-.04,center[2]]),(.28,.32,.35))]
if prop.get('type')=='chair':
 a=math.radians(yaw); rot=np.array([[math.cos(a),0,math.sin(a)],[0,1,0],[-math.sin(a),0,math.cos(a)]])
 def chairpart(size,off): return box(size,pos+rot@np.array(off),yaw)
 stage.append((chairpart([.52,.06,.60],[0,height,0]),(.55,.34,.17)))
 for x in (-.19,.19):
  for z in (-.19,.19): stage.append((chairpart([.055,height,.055],[x,height/2,z]),(.4,.24,.13)))
 stage.append((chairpart([.48,.5,.06],[0,height+.25,-.31]),(.55,.34,.17)))
actor=mesh(vertices[0],faces); f=1/math.tan(math.radians(38)/2); projection=np.array([[f/(W/H),0,0,0],[0,f,0,0],[0,0,-1.0001,-.100005],[0,0,-1,0]])
outputs={}; streams={}; samples={'fps':FPS,'width':W,'height':H,'names':names,'prop':{'position':pos.tolist(),'yaw_degrees':yaw,'seat_height':height},'frames':[]}
for name in ('main','side'):
 outputs[name]=av.open(str(P/(name+'.mp4')),'w'); s=outputs[name].add_stream('libx264',rate=FPS);s.width=W;s.height=H;s.pix_fmt='yuv420p';s.options={'crf':'19','preset':'veryfast'};streams[name]=s
for i,verts in enumerate(vertices):
 t=i/FPS; actor[1].write(np.asarray(verts,dtype='f4').tobytes()); row={}
 for name in ('main','side'):
  hip_frame=default_hip_frame(name,cfg.get('camera_follow'),cfg['camera_points'],i)
  target=joints[hip_frame,names.index('Hips')]+np.array([0.,.25,0.]); eye=target+np.array([2.5,1.35,4.0]) if name=='main' else target+np.array([distance,distance*.18,0])
  points=cfg['camera_points'] if name=='main' else []
  if points:
   left=points[0];right=points[-1]
   for n,p in enumerate(points):
    if p['time']>=t: right=p;left=points[max(0,n-1)];break
   u=np.clip((t-left['time'])/(right['time']-left['time']),0,1) if right['time']!=left['time'] else 0;u=u*u*(3-2*u)
   eye=np.array(left['eye'],dtype=float)*(1-u)+np.array(right['eye'],dtype=float)*u;target=np.array(left['target'],dtype=float)*(1-u)+np.array(right['target'],dtype=float)*u
   if cfg.get('camera_follow',False):
    delta=follow_offset(joints[0,names.index('Hips')],joints[i,names.index('Hips')]); eye+=delta; target+=delta
  vp=projection@view(eye,target);prog['vp'].write(vp.astype('f4').T.tobytes());fb.clear(.1,.13,.16,1,depth=1)
  for obj,color in stage+[(actor,(.78,.80,.78))]: prog['base'].value=color;obj[0].render()
  pix=np.frombuffer(fb.read(components=3,alignment=1),dtype=np.uint8).reshape(H,W,3)[::-1].copy();frame=av.VideoFrame.from_ndarray(pix,format='rgb24')
  for packet in streams[name].encode(frame): outputs[name].mux(packet)
  if i==0: Image.fromarray(pix).save(P/(name+'.png'))
  projected=np.column_stack([joints[i],np.ones(len(names))])@vp.T; w=projected[:,3]; xy=projected[:,:2]/np.where(abs(w[:,None])>1e-9,w[:,None],1)
  row[name]={'eye':eye.tolist(),'target':target.tolist(),'joints':[[float((x+1)*W/2),float((1-y)*H/2),bool(z>0)] for (x,y),z in zip(xy,w)]}
 samples['frames'].append(row)
for name in outputs:
 for packet in streams[name].encode(): outputs[name].mux(packet)
 outputs[name].close()
(P/'camera-samples.json').write_text(json.dumps(samples),encoding='utf-8')



