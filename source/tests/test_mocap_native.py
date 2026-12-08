"""Focused numerical and malformed-input checks for the experimental worker."""
from pathlib import Path
import importlib.util
import sys
import os
import tempfile
import numpy as np

base = Path(__file__).resolve().parents[1]
worker = base/'studio/motion/mocap_convert.py'
sys.path.insert(0,str(worker.parent))
spec = importlib.util.spec_from_file_location('mocap_convert', worker)
module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
source = Path(__import__('sys').executable).resolve().parents[2]/'source/kimodo/assets/demo/examples/kimodo-soma-rp/06_root_waypoints/motion.npz'
j, r, fps, _, warnings = module.convert_npz(source)
assert j.shape == (181, 77, 3) and r.shape == (181, 77, 3, 3) and fps == 30
assert np.isfinite(j).all() and len(warnings) == 2
with tempfile.TemporaryDirectory(dir=Path(os.environ['MOCAP_FIXTURES'])) as d:
    p = Path(d)/'native.npz'
    np.savez(p, posed_joints=j, global_rot_mats=r, fps=fps)
    jj, rr, *_ = module.convert_npz(p)
    assert np.array_equal(jj, j) and np.array_equal(rr, r)
    invalid = j.copy(); invalid[0, 0, 0] = np.nan
    np.savez(p, posed_joints=invalid, global_rot_mats=r)
    try: module.convert_npz(p)
    except ValueError: pass
    else: raise AssertionError('NaN was accepted')
    wrong = j.copy(); wrong[:, 1, 0] += 3
    np.savez(p, posed_joints=wrong, global_rot_mats=r)
    try: module.convert_npz(p)
    except ValueError: pass
    else: raise AssertionError('Non-SOMA geometry was accepted')
print('native 30/77, exact 77 round trip, NaN and wrong geometry: OK')
