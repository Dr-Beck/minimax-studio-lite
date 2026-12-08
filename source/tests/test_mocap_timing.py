from pathlib import Path
import sys, numpy as np, torch
from scipy.spatial.transform import Rotation
base=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(base/'studio/motion'),str(Path(sys.executable).resolve().parents[2]/'source')]
from mocap_kimodo_bootstrap import prepare
prepare()
from mocap_timing import sample_imported
from kimodo.skeleton.registry import build_skeleton
sk=build_skeleton(77)
for fps in (30000/1001,60):
    n=72; times=np.arange(n)/fps
    local=np.tile(np.eye(3,dtype='f4'),(n,77,1,1))
    local[:,0]=Rotation.from_euler('y',(times*30)[:,None],degrees=True).as_matrix()
    root=np.stack([times,1+times*.25,times*0],axis=1).astype('f4')
    g,p,_=sk.fk(torch.from_numpy(local),torch.from_numpy(root)); p=p.numpy(); g=g.numpy()
    out,rot=sample_imported(p,g,fps,24,sk)
    output_times=np.minimum(np.arange(len(out))/24,times[-1])
    assert 0 <= (len(out)-1)/24-times[-1] < 1/24+1e-8
    assert np.allclose(out[:,0,0],output_times,atol=1e-6)
    assert np.allclose(rot[:,0],Rotation.from_euler('y',(output_times*30)[:,None],degrees=True).as_matrix(),atol=1e-5)
    assert np.array_equal(out[0],p[0]) and np.array_equal(out[-1],p[-1])
    print(f'{fps:.8f} -> 24: {n} source, {len(out)} output, duration {times[-1]:.6f}s, last frame preserved')
