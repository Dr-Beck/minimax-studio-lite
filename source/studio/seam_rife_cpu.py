"""Isolated CPU RIFE worker; invoked explicitly, never on a render path."""
import argparse
import importlib.util
import os
import sys
import types
from pathlib import Path

os.environ['CUDA_VISIBLE_DEVICES']='-1'


def main():
    parser=argparse.ArgumentParser()
    for name in ('comfy','weights','first','last','output'):parser.add_argument('--'+name,required=True)
    parser.add_argument('--frames',type=int,required=True)
    parser.add_argument('--side',choices=('intro','outro'),required=True)
    args=parser.parse_args()
    import numpy as np
    from PIL import Image
    import torch
    import torch.nn as nn
    import torch.nn.functional as F
    from safetensors.torch import load_file
    torch.set_num_threads(min(4,os.cpu_count() or 1))
    # IFNet uses comfy.ops for layer constructors; the isolated CPU worker
    # uses equivalent torch layers and never initializes Comfy's GPU manager.
    comfy=types.ModuleType('comfy');ops=types.ModuleType('comfy.ops');ops.disable_weight_init=nn
    comfy.ops=ops;sys.modules['comfy']=comfy;sys.modules['comfy.ops']=ops
    source=Path(args.comfy)/'comfy_extras/frame_interpolation_models/ifnet.py'
    spec=importlib.util.spec_from_file_location('studio_rife_cpu_ifnet',source)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    weights=load_file(args.weights,device='cpu');clean={}
    for key,value in weights.items():
        for prefix in ('module.','flownet.'):
            if key.startswith(prefix):key=key[len(prefix):]
        for i in range(5):
            if key.startswith(f'block{i}.'):key=f'blocks.{i}.'+key[len(f'block{i}.'):];break
        if not key.startswith(('teacher.','caltime.')):clean[key]=value
    head,channels=module.detect_rife_config(clean)
    model=module.IFNet(head_ch=head,channels=channels,operations=nn).eval().float();model.load_state_dict(clean)
    if any(p.device.type!='cpu' for p in model.parameters()):raise ValueError('RIFE device is not CPU')
    first=np.asarray(Image.open(args.first).convert('RGB')).copy();last=np.asarray(Image.open(args.last).convert('RGB')).copy()
    if first.shape!=last.shape:raise ValueError('Boundary dimensions differ')
    h,w=first.shape[:2];pad_h=(-h)%64;pad_w=(-w)%64
    def tensor(a):return F.pad(torch.from_numpy(a).permute(2,0,1).unsqueeze(0).float()/255,(0,pad_w,0,pad_h),mode='reflect')
    a,b=tensor(first),tensor(last);output=Path(args.output);output.mkdir(parents=True,exist_ok=True)
    offset=1 if args.side=='outro' else 0
    if offset:Image.fromarray(first).save(output/'00.png')
    with torch.inference_mode():
        features={'img0':model.extract_features(a),'img1':model.extract_features(b)}
        for i in range(1,args.frames):
            image=model(a,b,timestep=i/args.frames,cache=features)[0,:,:h,:w].permute(1,2,0).clamp(0,1).mul(255).byte().numpy()
            Image.fromarray(image).save(output/f'{i-1+offset:02d}.png')
        if not offset:Image.fromarray(last).save(output/f'{args.frames-1:02d}.png')


if __name__=='__main__':main()
