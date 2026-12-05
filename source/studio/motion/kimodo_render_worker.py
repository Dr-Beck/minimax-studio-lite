from pathlib import Path
import json
cfg=json.loads(Path(__import__("sys").argv[1]).read_text(encoding="utf-8"))
actor_path=__import__("sys").argv[2]
side=__import__("sys").argv[3] == "side"
video=__import__("sys").argv[4] if len(__import__("sys").argv)>4 else None
import sys, math
import av, cv2, moderngl as gl, numpy as np
from scipy.spatial.transform import Rotation
import trimesh
from PIL import Image
P=Path(sys.argv[1]).resolve().parent
W,H=cfg.get('preview_size', [1280,720]); FPS=24
TAP=float(cfg["event_time"])
def vec(*v):return np.array(v,dtype=float)
def unit(x):return x/max(1e-9,np.linalg.norm(x))
def blend(x,y,a):return x*(1-a)+y*a
def ease(t,a,b):
    u=np.clip((t-a)/(b-a),0.,1.);return u*u*(3-2*u)
def align(a,b):
    a,b=unit(a),unit(b);v=np.cross(a,b);return Rotation.from_rotvec(unit(v)*math.atan2(np.linalg.norm(v),a@b)).as_matrix()
ctx=gl.create_standalone_context()
fb=ctx.simple_framebuffer((W,H));fb.use();ctx.enable(gl.DEPTH_TEST)
vs="""#version 330
in vec3 pos;in vec2 uv;uniform mat4 vp;out vec2 st;out vec3 world;
void main(){world=pos;st=uv;gl_Position=vp*vec4(pos,1);}"""
fs="""#version 330
in vec2 st;in vec3 world;uniform vec3 base;uniform int texmode;uniform sampler2D picture;out vec4 c;
void main(){if(texmode==1){c=texture(picture,st);return;}vec3 n=normalize(cross(dFdx(world),dFdy(world)));float l=.54+.46*max(dot(n,normalize(vec3(-.5,.85,.65))),0.);c=vec4(base*l,1.);}"""
prog=ctx.program(vertex_shader=vs,fragment_shader=fs)
def mesh(vertices,faces,uv=None):
    buf=ctx.buffer(np.column_stack((vertices,np.zeros((len(vertices),2)) if uv is None else uv)).astype('f4').tobytes())
    ib=ctx.buffer(np.array(faces,dtype='i4').tobytes())
    return ctx.vertex_array(prog,[(buf,'3f 2f','pos','uv')],index_buffer=ib),buf
def draw(m,c,mode=0):prog['base'].value=c;prog['texmode'].value=mode;m[0].render()
actor=np.load(actor_path); v=actor['vertices']; j=actor['joints']; names=list(actor['names']); actor_mesh=mesh(v,actor['faces'])
def grouped(side):
    ids=[names.index(side+x) for x in ('Arm','ForeArm','Hand')]
    groups=[[ids[0]],[ids[1]],[k for k,n in enumerate(names) if n.startswith(side+'Hand')]]
    weights=np.stack([np.sum(actor['weights']*np.isin(actor['indices'],g),axis=1) for g in groups])
    return ids,weights
arms={s:grouped(s) for s in ['Left','Right']}
def move_hand(verts,side,wrist,hand_rotation):
    (a,b,c),weights=arms[side]; sh,el,wr=j[[a,b,c]]
    line=unit(wrist-sh); d=np.linalg.norm(wrist-sh); l1=np.linalg.norm(el-sh);l2=np.linalg.norm(wr-el)
    mid=(l1*l1-l2*l2+d*d)/(2*d); pole=vec(.55 if side=='Left' else -.55,-.65,-.15);axis=unit(pole-line*(line@pole))
    elbow=sh+mid*line+np.sqrt(max(0,l1*l1-mid*mid))*axis
    for w,old,new,r in zip(weights,[sh,el,wr],[sh,elbow,wrist],[align(el-sh,elbow-sh),align(wr-el,wrist-elbow),hand_rotation]):
        verts+=w[:,None]*((v-old)@r.T+new-v)
def box(size,center):
    m=trimesh.creation.box(extents=size);return mesh(m.vertices+center,m.faces)
stage=[(box([14,.08,15],[0,-.045,-1]),(.24,.30,.34))]
for z in [1.15,-1.6,-4.4,3.6]:
    for x in [-2.05,2.05]:stage.append((box([.11,3.1,.14],[x,1.54,z]),(.26,.55,.57)))
    stage.append((box([4.2,.11,.14],[0,3.04,z]),(.26,.55,.57)))
for n in range(-6,7):
    stage.extend([(box([.009,.003,13],[n*.7,.001,-1]),(.36,.42,.46)),(box([12,.003,.009],[0,.001,n*.7]),(.36,.42,.46))])
stage.extend([
    (box([.46,.023,.33],[-.24,.905,.31]),(.30,.25,.19)),
    (box([.065,.90,.065],[-.31,.45,.34]),(.25,.22,.18)),
    (box([.12,.023,.088],[-.22,.928,.266]),(.16,.18,.20)),
    (box([.072,.10,.012],[-.22,.975,.282]),(.16,.18,.20)),
])
screen_w=.079;screen_h=.157
body=trimesh.creation.box(extents=[screen_w+.014,screen_h+.014,.012]);phone=mesh(body.vertices,body.faces)
corners=np.array([[screen_w/2,screen_h/2,0],[-screen_w/2,screen_h/2,0],[-screen_w/2,-screen_h/2,0],[screen_w/2,-screen_h/2,0]])
uv=np.array([[0,0],[1,0],[1,1],[0,1]])
screen=mesh(corners,[[0,1,2],[0,2,3]],uv)
def update(m,points,uv=None):
    m[1].write(np.column_stack((points,np.zeros((len(points),2)) if uv is None else uv)).astype('f4').tobytes())
if video:
    source=av.open(video); stream=source.streams.video[0]; it=source.decode(stream); current=next(it); upcoming=next(it,None); start=float(current.time)
    def source_frame(seconds):
        global current,upcoming
        while upcoming is not None and float(upcoming.time)-start<=seconds+1e-6: current,upcoming=upcoming,next(it,None)
        return current.reformat(width=W,height=H,format='rgb24').to_ndarray()
else:
    def source_frame(seconds):
        return np.full((H,W,3), (75,85,90), dtype='uint8')
poster=source_frame(0).copy()
cv2.circle(poster,(640,360),106,(24,30,36),-1,cv2.LINE_AA)
cv2.circle(poster,(640,360),102,(244,243,235),7,cv2.LINE_AA)
cv2.fillConvexPoly(poster,np.array([[616,304],[616,416],[697,360]]),(248,248,245),cv2.LINE_AA)
portrait_w,portrait_h=640,1272
portrait=np.full((portrait_h,portrait_w,3),(25,30,36),dtype='uint8')
band_h=360;top=(portrait_h-band_h)//2
texture=ctx.texture((portrait_w,portrait_h),3);texture.use()
posed=np.load(P/'verts.npy',mmap_mode='r');track=np.load(P/'track.npz')
fovy=math.radians(32);f=1/math.tan(fovy/2)
pers=np.array([[f/(W/H),0,0,0],[0,f,0,0],[0,0,-1.001,-.012],[0,0,-1,0]])
def view(eye,at):
    forward = unit(at - eye)
    up = vec(0, 0, -1) if abs(forward[1]) > .999 else vec(0, 1, 0)
    right = unit(np.cross(forward, up))
    rotation = np.stack([right, np.cross(right, forward), -forward])
    matrix = np.eye(4)
    matrix[:3, :3] = rotation
    matrix[:3, 3] = -rotation @ eye
    return matrix
out=av.open(str(P/('side.mp4' if side else 'main.mp4')),'w');st=out.add_stream('libx264',rate=FPS);st.width=W;st.height=H;st.pix_fmt='yuv420p';st.options={'crf':'17','preset':'veryfast'}
end_time=max([TAP+1.75]+[float(p['time'])+(TAP if p.get('anchor')=='play' else 0) for p in cfg['camera_points']])
camera_samples=[]
for i in range(math.ceil(end_time*FPS)):
    t=i/FPS; frame=min(i,len(posed)-1)
    raised=center=track['centers'][frame];tilt=Rotation.from_euler('x',track['tilts'][frame]).as_matrix()
    update(actor_mesh,posed[frame])
    update(phone,body.vertices@tilt.T+center);update(screen,(corners+vec(0,0,-.0065))@tilt.T+center,uv)
    orb=ease(t,1.55,4.65);ang=math.radians(12+199*orb);rad=blend(2.12,.88,orb)
    orbit_sign=-1 if cfg['orbit_side']=='left' else 1
    eye=vec(orbit_sign*rad*math.sin(ang),blend(1.45,1.62,orb),rad*math.cos(ang))
    eye[0]+=orbit_sign*.55*orb
    target=blend(vec(0,1.32,.10),raised,orb)
    near=ease(t,TAP-1.56,TAP-.70)
    eye=blend(eye,raised+vec(-.065,.055,-.265),near);target=blend(target,raised,near)
    fill=ease(t,TAP+.14,TAP+1.75);final_eye=raised+tilt@vec(0,0,-.0065-screen_w*f/(2*W/H)+.0002)
    eye=blend(eye,final_eye,fill);target=blend(target,raised+tilt@vec(0,0,-.0065),fill)

    points = [{**p, 'time': float(p['time'])+(TAP if p.get('anchor')=='play' else 0)} for p in cfg['camera_points']]
    if points:
        if t <= points[0]['time']: left = right = points[0]
        elif t >= points[-1]['time']: left = right = points[-1]
        else:
            right = next(p for p in points if p['time'] >= t)
            left = points[points.index(right)-1]
        alpha = 0 if left is right else (t-left['time'])/(right['time']-left['time'])
        alpha = alpha*alpha*(3-2*alpha)
        eye = blend(np.array(left['eye'],float), np.array(right['eye'],float), alpha)
        target = blend(np.array(left['target'],float), np.array(right['target'],float), alpha)
    if side:
        close = ease(t, TAP - 2.7, TAP - 1.0)
        eye = blend(vec(1.6, 1.48, .85), raised + tilt @ vec(.19, .035, -.15), close)
        target = blend(vec(0, 1.25, .20), raised + tilt @ vec(.015, -.01, -.015), close)
    else:
        camera_samples.append({'time':t,'eye':eye.tolist(),'target':target.tolist()})
    if video and i>=round((TAP+1.75)*FPS): image=source_frame(t-TAP)
    else:
        portrait[top:top+band_h]=cv2.resize(poster if t<TAP else source_frame(t-TAP),(portrait_w,band_h)); texture.write(portrait.tobytes())
        prog['vp'].write((pers@view(eye,target)).T.astype('f4').tobytes());fb.clear(.13,.18,.23,1,depth=1)
        for m,c in stage:draw(m,c)
        draw(actor_mesh,(.89,.65,.42));draw(phone,(.115,.135,.15));draw(screen,(1,1,1),1)
        image=np.frombuffer(fb.read(components=3,alignment=1),dtype='u1').reshape(H,W,3)[::-1].copy()
    if i in [0,48,84,112,129,132,150,173,174,223]:Image.fromarray(image).resize((384,216)).save(P/f'qc-{i:03}.jpg')
    if i == max(0, round(TAP*FPS)-1):
        Image.fromarray(image).save(P/('side-still.png' if side else 'main-still.png'))
    for pkt in st.encode(av.VideoFrame.from_ndarray(image,format='rgb24')):out.mux(pkt)
for pkt in st.encode():out.mux(pkt)
out.close()
if not side:
    (P/'camera-samples.json').write_text(json.dumps(camera_samples,ensure_ascii=False),encoding='utf-8')


