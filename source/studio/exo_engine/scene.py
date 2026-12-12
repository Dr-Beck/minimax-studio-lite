"""Reproduce Pi3X for the fixed 56-frame stage-2 clip; never overwrite a run."""
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0,str(_Path(__file__).resolve().parent))
from exo_config import resource, work, setup

from pathlib import Path
from types import SimpleNamespace
import argparse
import functools
import json
import os
import sys
import time

STAGE = work()
UP = resource('EXO_UPSTREAM')
os.environ['XFORMERS_DISABLED'] = '1'


def main(output):
    import torch
    import torch._dynamo
    import torch.nn.attention as attention
    from torch.nn.attention import SDPBackend, sdpa_kernel
    if not torch.cuda.is_available() or torch.cuda.device_count()!=1:
        raise RuntimeError('Expose exactly one CUDA device')
    @functools.wraps(sdpa_kernel)
    def windows_sdpa(backends, *args, **kwargs):
        if backends == SDPBackend.FLASH_ATTENTION:
            backends = [SDPBackend.EFFICIENT_ATTENTION, SDPBackend.CUDNN_ATTENTION]
        return sdpa_kernel(backends, *args, **kwargs)
    attention.sdpa_kernel = windows_sdpa
    from EgoX.datasets.davis.pi3x import inference
    output = output.resolve()
    if not output.is_relative_to(STAGE) or output == STAGE:
        raise ValueError('Output must be a new directory inside stage2')
    source = STAGE/'source.mp4'
    if not source.is_file(): raise FileNotFoundError(source)
    checkpoint = resource('EXO_PI3X')
    if not checkpoint.is_dir(): raise FileNotFoundError(checkpoint)
    output.mkdir(parents=True, exist_ok=False)
    free, total = torch.cuda.mem_get_info(0)
    compact = min(free,total) < 16*1024**3
    args = SimpleNamespace(checkpoint=checkpoint,device='cuda:0',pixel_limit=255000,head_chunk_size=1 if compact else 8,
                           confidence_threshold=.1,max_cloud_points=500000)
    info = dict(num_frames=56,fps=30,width=1920,height=1080)
    started=time.monotonic()
    resources=inference.Resources(args)
    if compact:
        # This pipeline supplies only RGB (with_prior=False). Skip the empty
        # pose interaction mask, which otherwise expands to 4.9 GiB for these
        # 56 frames, and keep the unused prior encoders off the GPU.
        resources.initialize()
        resources.model.use_multimodal=False
        for key in ('depth_encoder','ray_embed','pose_inject_blk'):
            module=getattr(resources.model,key,None)
            if module is not None: module.cpu()
        torch.cuda.empty_cache()
    # Under a tight VRAM budget avoid keeping two copies of every parameter.
    # The scene resolution and number of frames are unchanged.
    with torch.autocast('cuda',enabled=False,cache_enabled=not compact):
        stats=inference.infer(args,source,output,resources,info)
    stats['head_chunk_size']=args.head_chunk_size
    old=Path.cwd()
    try:
        os.chdir(output)
        inference.export(args,source,Path('.'))
        checks={**stats,**inference.verify(Path('.'),info)}
    finally:
        os.chdir(old)
    checks.update(status='ok',seconds=time.monotonic()-started,gpu=torch.cuda.get_device_name(0))
    with (output/'complete.json').open('x',encoding='utf-8') as f:
        json.dump(checks,f,ensure_ascii=False,indent=2)
    print(json.dumps(checks,ensure_ascii=False),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--output-dir',type=Path,default=STAGE/'scene')
    main(p.parse_args().output_dir)
