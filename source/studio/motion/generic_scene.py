"""General SOMA77 motion preview, independent of the phone scene."""
import copy, json, math, os, tempfile, uuid
from pathlib import Path
from .kimodo_scene import _run

def default_scene():
    return {'camera_points': [], 'camera_follow': None, 'prop': {'type':'none','anchor':'auto','position':[0,0,0], 'yaw_degrees':0, 'seat_height':0}, 'pose_edits': []}

def validate_scene(config):
    result=default_scene()
    for key in result:
        if key in config: result[key]=copy.deepcopy(config[key])
    def number(x):
        if isinstance(x,bool) or not isinstance(x,(int,float)) or not math.isfinite(x): raise ValueError('Expected finite number')
    def vec(x):
        if not isinstance(x,list) or len(x)!=3: raise ValueError('Expected three coordinates')
        for v in x: number(v)
    if result['camera_follow'] is not None and type(result['camera_follow']) is not bool: raise ValueError('camera_follow must be boolean')
    p=result['prop']
    if p.get('type') not in ('none','chair') or p.get('anchor','auto') not in ('auto','manual'): raise ValueError('Unknown prop or anchor')
    vec(p.get('position',[0,0,0])); number(p.get('yaw_degrees',0)); number(p.get('seat_height',0))
    if p.get('seat_height',0)<0: raise ValueError('Seat height must be nonnegative')
    last=-1
    for c in result['camera_points']:
        number(c['time']); vec(c['eye']); vec(c['target'])
        if c['time']<=last or c['eye']==c['target']: raise ValueError('Camera times must increase and eye must differ from target')
        last=c['time']
    for e in result['pose_edits']:
        if not isinstance(e.get('joint'),str) or not e['joint']: raise ValueError('Joint name required')
        number(e['time']); number(e['duration']); vec(e['rotation_degrees'])
        if 'translation' in e: vec(e['translation'])
        if e['time']<0 or e['duration']<=0: raise ValueError('Invalid pose edit interval')
    return result

def render_motion(motion_path, scene_config, output_dir, kimodo_python, *, kimodo_root=None, renderer_python=None, preview_size=None, cancelled=None):
    cfg=validate_scene(scene_config); cfg['preview_size'] = list(preview_size or (960, 540)); motion=Path(motion_path).resolve(); output=Path(output_dir).resolve(); python=Path(kimodo_python).resolve()
    root=Path(kimodo_root).resolve() if kimodo_root else python.parents[2]
    renderer=Path(renderer_python).resolve() if renderer_python else root/'mcp-env'/'Scripts'/'python.exe'
    for path in (motion,python,renderer):
        if not path.is_file(): raise FileNotFoundError(path)
    output.mkdir(parents=True,exist_ok=True); worker=Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory(prefix='.motion-preview-',dir=output) as tmp:
        work=Path(tmp); (work/'scene.json').write_text(json.dumps(cfg,ensure_ascii=False),encoding='utf-8')
        _run([str(python),'-B',str(worker/'generic_pose_worker.py'),str(work),str(motion)],root,cancelled)
        _run([str(renderer),'-B',str(worker/'generic_render_worker.py'),str(work)],root,cancelled)
        token=uuid.uuid4().hex[:12]; result={}
        for key,name in [('main','main.mp4'),('side','side.mp4'),('main_still','main.png'),('side_still','side.png'),('pose_samples','pose-samples.json'),('camera_samples','camera-samples.json')]:
            dest=output/(Path(name).stem+'-'+token+Path(name).suffix); os.replace(work/name,dest); result[key]=str(dest)
    return result
