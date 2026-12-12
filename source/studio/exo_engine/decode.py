"""Decode one saved stage-2 H3 latent to a separate 56-frame, 30 fps MP4."""
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0,str(_Path(__file__).resolve().parent))
from exo_config import resource, work, setup
from sizes import latent_shape, worker_size

from pathlib import Path
import argparse
import json
import os
import re
import sys
import time
import traceback

STAGE = work()
UPSTREAM = resource('EXO_UPSTREAM')
VAE = resource('EXO_VAE')


def main(args):
    import av
    import numpy as np
    import torch
    from safetensors.torch import load_file
    from musubi_tuner.minimax_h3.component_loader import load_video_vae_decoder
    if not torch.cuda.is_available() or torch.cuda.device_count()!=1:
        raise RuntimeError('Expose exactly one CUDA device')
    torch.set_num_threads(4)
    torch.cuda.reset_peak_memory_stats()
    run=STAGE/'runs'/args.run_id
    receipt=json.loads((run/'progress.json').read_text(encoding='utf-8'))
    if receipt.get('status')!='ok': raise ValueError('H3 run is not complete')
    output=STAGE/args.output
    if output.parent.resolve()!=STAGE.resolve() or output.suffix.lower()!='.mp4':
        raise ValueError('Output must be an MP4 filename directly in stage2')
    if output.exists(): raise FileExistsError(output)
    latent=load_file(str(run/'latents.safetensors'))['latents']
    width,height=worker_size()
    if tuple(latent.shape)!=(1,*latent_shape((width,height))) or not torch.isfinite(latent).all():
        raise ValueError('Invalid generated latent')
    tmp=STAGE/(output.stem+f'.{os.getpid()}.tmp.mp4')
    if tmp.exists(): raise FileExistsError(tmp)
    started=time.monotonic()
    try:
        print(json.dumps({'stage':'loading_decoder','run_id':args.run_id}),flush=True)
        with torch.no_grad():
            decoder=load_video_vae_decoder(VAE,'cuda:0').to('cuda:0').requires_grad_(False).eval()
            pixels=decoder.decode(latent.to('cuda:0'))
            if tuple(pixels.shape)!=(1,3,56,height,width) or not torch.isfinite(pixels).all():
                raise ValueError(f'Invalid decoded pixels: {tuple(pixels.shape)}')
            frames=(pixels[0].permute(1,2,3,0).cpu().numpy()*255).clip(0,255).round().astype(np.uint8)
        with av.open(str(tmp),mode='w',format='mp4',options={'movie_timescale':'15360','movflags':'+faststart'}) as container:
            stream=container.add_stream('libx264',rate=30)
            stream.width=width;stream.height=height;stream.pix_fmt='yuv420p'
            stream.options={'crf':'18','preset':'fast'}
            for i,image in enumerate(frames):
                frame=av.VideoFrame.from_ndarray(image,format='rgb24')
                frame.pts=i
                for packet in stream.encode(frame): container.mux(packet)
            for packet in stream.encode(): container.mux(packet)
        # Verify the completed encoded video before publishing.
        with av.open(str(tmp)) as c:
            st=c.streams.video[0]
            if (st.width,st.height)!=(width,height) or float(st.average_rate)!=30.0 or st.duration*st.time_base*30!=56:
                raise ValueError('Encoded video dimensions or fps differ')
            count=sum(1 for _ in c.decode(video=0))
            if count!=56: raise ValueError(f'Encoded {count} frames, expected 56')
        os.rename(tmp,output)
        result={'status':'ok','run_id':args.run_id,'steps':receipt['steps'],'output':str(output),'frames':56,'fps':30,
                'size':[width,height],'audio':'none','seconds':time.monotonic()-started,
                'peak_allocated_bytes':torch.cuda.max_memory_allocated(),'peak_reserved_bytes':torch.cuda.max_memory_reserved()}
        result_path=run/'decode.json'
        with result_path.open('x',encoding='utf-8') as f: json.dump(result,f,ensure_ascii=False,indent=2)
        print(json.dumps(result,ensure_ascii=False),flush=True)
    finally:
        tmp.unlink(missing_ok=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--run-id',required=True)
    parser.add_argument('--output',default='ego.mp4')
    args=parser.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9_-]+',args.run_id): parser.error('Invalid run-id')
    try: main(args)
    except Exception:
        traceback.print_exc();sys.exit(1)
