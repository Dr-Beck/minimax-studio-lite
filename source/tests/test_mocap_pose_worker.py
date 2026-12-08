"""Run the CPU skinning worker on a small imported motion."""
import json, os, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
source=Path(__file__).resolve().parents[1]
fixtures=Path(os.environ['MOCAP_FIXTURES'])
with tempfile.TemporaryDirectory(dir=fixtures) as tmp:
    work=Path(tmp); (work/'scene.json').write_text(json.dumps({'pose_edits':[]}),encoding='utf-8')
    with np.load(fixtures/'native77.npz',allow_pickle=False) as base:
        np.savez(work/'motion.npz',posed_joints=base['posed_joints'][:2],global_rot_mats=base['global_rot_mats'][:2],fps=30,studio_motion_import=np.uint8(1))
    subprocess.run([sys.executable,'-B',str(source/'studio/motion/generic_pose_worker.py'),str(work),str(work/'motion.npz')],check=True)
    poses=json.loads((work/'pose-samples.json').read_text(encoding='utf-8'))
    assert poses['fps']==24 and len(poses['joints'])==2
    print('isolated SOMA skinning worker: OK')
    with np.load(fixtures/'native77.npz',allow_pickle=False) as base:
        np.savez(work/'motion.npz',posed_joints=base['posed_joints'][:2],global_rot_mats=base['global_rot_mats'][:2],fps=60)
    subprocess.run([sys.executable,'-B',str(source/'studio/motion/generic_pose_worker.py'),str(work),str(work/'motion.npz')],check=True)
    legacy=json.loads((work/'pose-samples.json').read_text(encoding='utf-8'))
    assert len(legacy['joints'])==1
    print('legacy nearest-frame path: OK')
    # Simulate the absence of the optional model and visualization stacks.
    # This tests the fallback in the current environment, not a clean install.
    (work/'sitecustomize.py').write_text('''import sys, importlib.abc\nclass Block(importlib.abc.MetaPathFinder):\n def find_spec(self, fullname, path=None, target=None):\n  if fullname.split(".")[0] in {"transformers", "peft", "bitsandbytes", "viser", "soma"}: raise ModuleNotFoundError("simulated missing optional dependency", name=fullname)\nsys.meta_path.insert(0, Block())\n''',encoding='utf-8')
    env=dict(os.environ); env['PYTHONPATH']=str(work)+os.pathsep+env.get('PYTHONPATH','')
    subprocess.run([sys.executable,'-B',str(source/'studio/motion/generic_pose_worker.py'),str(work),str(work/'motion.npz')],check=True,env=env)
    assert len(json.loads((work/'pose-samples.json').read_text(encoding='utf-8'))['joints'])==1
    print('legacy motion with simulated missing optional dependencies: OK')
