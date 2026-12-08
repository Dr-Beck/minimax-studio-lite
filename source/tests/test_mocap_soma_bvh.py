"""Compare T/BONES-SEED SOMA BVH exports against their native source motion."""
import json, os, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
source=Path(__file__).resolve().parents[1]
fixtures=Path(os.environ['MOCAP_FIXTURES'])
with np.load(fixtures/'native77.npz',allow_pickle=False) as motion:
    original_pos=motion['posed_joints'][:20].copy(); original_rot=motion['global_rot_mats'][:20].copy()
with tempfile.TemporaryDirectory(dir=fixtures) as tmp:
    for kind in ('t','seed'):
        out=Path(tmp)/'motion.npz'; metadata=Path(tmp)/'metadata.json'
        subprocess.run([sys.executable,'-B',str(source/'studio/motion/mocap_convert.py'),str(fixtures/f'soma-{kind}.bvh'),'--output',str(out),'--metadata',str(metadata)],check=True)
        with np.load(out,allow_pickle=False) as result:
            pos_err=float(np.max(np.abs(result['posed_joints']-original_pos)))
            rot_err=float(np.max(np.abs(result['global_rot_mats']-original_rot)))
        assert json.loads(metadata.read_text(encoding='utf-8'))['format']=='SOMA BVH'
        assert pos_err < 2e-5 and rot_err < 1e-4, (kind,pos_err,rot_err)
        print(kind,'max position error',pos_err,'max rotation error',rot_err)
