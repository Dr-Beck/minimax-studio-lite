from pathlib import Path
import json, sys
import numpy as np
import torch
from scipy.spatial.transform import Rotation

work = Path(sys.argv[1]); cfg = json.loads((work/'scene.json').read_text(encoding='utf-8'))
with np.load(sys.argv[2], allow_pickle=False) as source:
    base = source['posed_joints'].copy(); rotations = source['global_rot_mats'].copy()
    source_fps = float(source['fps']) if 'fps' in source else 30.0
    imported = bool(source['studio_motion_import']) if 'studio_motion_import' in source else False
if imported:
    from mocap_kimodo_bootstrap import prepare
    prepare()
try:
    from kimodo.skeleton import SOMASkeleton77
    from kimodo.viz.soma_skin import SOMASkin
except ImportError:
    if imported: raise
    # A legacy scene can also render in the optional minimal import environment.
    # Remove partial Kimodo imports before the narrow retry.
    for name in list(sys.modules):
        if name == 'kimodo' or name.startswith('kimodo.'):
            del sys.modules[name]
    from mocap_kimodo_bootstrap import prepare
    prepare()
    from kimodo.skeleton import SOMASkeleton77
    from kimodo.viz.soma_skin import SOMASkin
sk = SOMASkeleton77(); skin = SOMASkin(sk)
names = list(sk.bone_order_names); parents = np.asarray(sk.joint_parents, dtype=int)
if base.ndim != 3 or base.shape[1:] != (len(names), 3) or rotations.shape != (len(base), len(names), 3, 3) or len(base) == 0 or not np.isfinite(source_fps) or source_fps <= 0:
    raise ValueError('Invalid SOMA77 motion arrays or frame rate')
for edit in cfg['pose_edits']:
    if edit['joint'] not in names: raise ValueError('Unknown SOMA joint: '+edit['joint'])
fps=24
if imported:
    from mocap_timing import sample_imported
    base, rotations = sample_imported(base, rotations, source_fps, fps, sk)
    count=len(base)
else:
    count=max(1, int(np.ceil(len(base)*fps/source_fps)))
verts=np.lib.format.open_memmap(work/'verts.npy',mode='w+',dtype='f4',shape=(count,len(skin.bind_vertices),3))
samples=[]
for frame in range(count):
    t=frame/fps; src=frame if imported else min(len(base)-1,round(t*source_fps)); j=base[src].copy(); r=rotations[src].copy()
    for edit in cfg['pose_edits']:
        duration=float(edit['duration']); u=(t-float(edit['time']))/duration
        if abs(u) > .5: continue
        # The requested frame is the maximum; fade smoothly on both sides.
        weight=np.cos(np.pi*u)**2
        q=Rotation.from_euler('xyz',np.asarray(edit['rotation_degrees'])*weight,degrees=True).as_matrix()
        root=names.index(edit['joint']); ids=[]
        for k in range(len(names)):
            p=k; seen=set()
            while p>=0 and p not in seen:
                if p==root: ids.append(k); break
                seen.add(p); p=int(parents[p])
        pivot=j[root].copy(); j[ids]=(j[ids]-pivot)@q.T+pivot+np.asarray(edit.get('translation',[0,0,0]))*weight; r[ids]=q@r[ids]
    verts[frame]=skin.skin(torch.from_numpy(r[None]),torch.from_numpy(j[None]),rot_is_global=True)[0].numpy()
    samples.append(j.tolist())
np.save(work/'faces.npy',skin.faces.numpy() if hasattr(skin.faces,'numpy') else np.asarray(skin.faces))
(work/'pose-samples.json').write_text(json.dumps({
    'fps': fps, 'names': names, 'parents': parents.tolist(), 'joints': samples,
    # The sampled positions already include these edits, in this exact order.
    'applied_pose_edits': cfg['pose_edits'],
}), encoding='utf-8')

