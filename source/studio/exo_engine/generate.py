"""Run the real stage-2 H3 sampler. No source media is overwritten."""
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0,str(_Path(__file__).resolve().parent))
from exo_config import resource, work, setup

from pathlib import Path
import argparse
import json
import os
import re
import sys
import time
import traceback
from contextlib import nullcontext

STAGE = work()
UPSTREAM = resource('EXO_UPSTREAM')
CACHE = STAGE / 'cache'
BASE = resource('EXO_BASE')
EGO = resource('EXO_EGO')


def progress(path, state):
    value = json.dumps(state, ensure_ascii=False, indent=2)
    temp = path.with_suffix('.tmp')
    temp.write_text(value, encoding='utf-8')
    os.replace(temp, path)
    print(value, flush=True)


def install_chunked_attention(chunk_size, backend_state=None):
    """Equivalent radius mask built per query chunk; no NxN persistent mask."""
    import torch
    import torch.nn.functional as F
    from torch.nn.attention import SDPBackend, sdpa_kernel
    import musubi_tuner.minimax_h3.model as model
    import musubi_tuner.minimax_h3.same_frame_body_attention as attention
    from streaming_attention import online_attention
    backend_state = backend_state if backend_state is not None else {}
    fused_ok = None

    class ChunkMask:
        def __init__(self, rgb, control, frame, base, radius):
            self.rgb, self.control, self.frame, self.base, self.radius = rgb, control, frame, base, radius

    def make_mask(position_ids, target_video_indices, token_ranges, attention_mask, batch_size,
                  backend='sdpa', control_window_radius=None):
        if backend != 'sdpa' or batch_size != 1 or control_window_radius != 1:
            raise ValueError('Chunked mode only supports batch 1, SDPA and radius 1')
        rgb, control, frame = attention.control_frame_metadata(position_ids, target_video_indices, token_ranges, control_window_radius)
        n = len(frame)
        if attention_mask is None:
            base = torch.ones((1, 1, n), dtype=torch.bool, device=frame.device)
        else:
            base = attention_mask.to(frame.device)
            if base.ndim == 2:
                base = base[None]
            if base.dtype != torch.bool or base.shape not in ((1, 1, n), (1, n, n)):
                raise ValueError(f'Unsupported base attention mask: {base.shape}')
        return ChunkMask(rgb, control, frame, base, control_window_radius)

    def run_attention(query, key, value, mask):
        nonlocal fused_ok
        if not isinstance(mask, ChunkMask):
            return original_attention(query, key, value, mask)
        q = query.transpose(1, 2)
        k, v = key.transpose(1, 2), value.transpose(1, 2)
        output = torch.empty_like(q)
        n = query.shape[1]
        for start in range(0, n, chunk_size):
            end = min(start + chunk_size, n)
            allowed = (~mask.rgb[start:end, None] | ~mask.control[None, :] |
                       ((mask.frame[start:end, None] - mask.frame[None, :]).abs() <= mask.radius))
            allowed &= mask.base[0, 0 if mask.base.shape[1] == 1 else slice(start, end)]
            valid = allowed.any(dim=-1, keepdim=True)
            allowed[:, 0] |= ~valid[:, 0]
            if fused_ok is not False:
                try:
                    with sdpa_kernel([SDPBackend.CUDNN_ATTENTION, SDPBackend.EFFICIENT_ATTENTION, SDPBackend.FLASH_ATTENTION], set_priority=True):
                        out = F.scaled_dot_product_attention(q[:, :, start:end], k, v, attn_mask=allowed[None, None])
                    fused_ok = True
                    backend_state['attention_kernel'] = 'fused_sdpa'
                except RuntimeError as exc:
                    message=str(exc).lower()
                    if 'out of memory' in message: raise
                    # Fused backend availability depends on the build, GPU and
                    # mask geometry. Never silently fall through to SDPA math.
                    if not any(term in message for term in ('no available kernel','no viable backend','not available','not supported','no suitable kernel')):
                        raise
                    fused_ok = False
                    backend_state['attention_kernel'] = 'online_fp32_fallback'
                    backend_state['attention_fallback_reason'] = str(exc)[:300]
            if fused_ok is False:
                out = online_attention(q[:, :, start:end], k, v, allowed)
            output[:, :, start:end].copy_(torch.where(valid[None, None], out, 0.0))
        return output.transpose(1, 2).flatten(2, 3)

    original_attention = model.same_frame_body_attention
    model.SameFrameBodySDPAMask = ChunkMask
    model.make_same_frame_body_mask = make_mask
    model.same_frame_body_attention = run_attention


def main(args, run):
    import torch
    from safetensors.torch import load_file, save_file
    from musubi_tuner.minimax_h3.cache import logical_cache_key
    from musubi_tuner.minimax_h3.packing import patchify_video_latents
    from musubi_tuner.minimax_h3.model_loader import load_transformer, infer_transformer_config
    from musubi_tuner.minimax_h3.integration import _NativeTrainingBackend
    from musubi_tuner.minimax_h3.inference import DataWardStepper, shifted_flow_schedule
    from musubi_tuner.networks import lora_minimax_h3
    from musubi_tuner.modules import convrot_int8_kernels
    import musubi_tuner.minimax_h3.same_frame_body_attention as attention
    # Use H3's native torch._int_mm path, as in the reference run. Portable
    # Triton can be present without a usable compiler or Unicode cache path.
    # This change is scoped to the isolated sampler, never the main engine.
    convrot_int8_kernels.HAS_TRITON = False
    if not torch.cuda.is_available() or torch.cuda.device_count() != 1:
        raise RuntimeError('Expose exactly one CUDA device')
    torch.set_num_threads(4)
    device = torch.device('cuda:0')
    # A fresh portable PyTorch worker can enumerate a GPU before its allocator
    # is initialized. Resolve the visible device before touching its counters.
    torch.cuda.set_device(device)
    torch.cuda.init()
    torch.cuda.reset_peak_memory_stats()
    attention._compiled_create_mask = attention.create_mask
    backend_state = {}
    if args.attention == 'auto':
        from memory_strategy import dense_fits
        free, total = torch.cuda.mem_get_info(0)
        args.attention = 'dense' if dense_fits(total, free) else 'chunked'
    if args.attention == 'chunked':
        install_chunked_attention(args.chunk_size, backend_state)
    text = {logical_cache_key(k): v for k, v in load_file(str(CACHE/'qwen.safetensors')).items()}
    tags, hidden = text['mmh3_token_tags'], text['mmh3_hidden_states']
    if hidden.ndim != 2 or hidden.shape != (tags.numel(), 5120) or not torch.isfinite(hidden).all():
        raise ValueError('Invalid Qwen features')
    shapes = {'prior': (24,17,40,40), 'exo': (24,17,32,56), 'body4d': (24,17,20,20), 'lattice': (24,17,20,20)}
    refs = {}
    for role, shape in shapes.items():
        path = CACHE / (role+'.safetensors')
        receipt = json.loads((CACHE/(role+'.json')).read_text(encoding='utf-8'))
        source = STAGE/'source.mp4' if role == 'exo' else STAGE/'renders'/(role+'.mp4')
        stat = source.stat()
        if receipt.get('status') != 'ok' or receipt.get('source_bytes') != stat.st_size or receipt.get('source_mtime_ns') != stat.st_mtime_ns:
            raise ValueError(f'Stale or invalid cache: {role}')
        refs[role] = load_file(str(path))['latents']
        if tuple(refs[role].shape) != shape or refs[role].dtype != torch.bfloat16 or not torch.isfinite(refs[role]).all():
            raise ValueError(f'Invalid latent cache: {role}')
    receipt = json.loads((CACHE/'qwen.json').read_text(encoding='utf-8'))
    st = (STAGE/'source.mp4').stat()
    if receipt.get('status') != 'ok' or receipt.get('source_bytes') != st.st_size or receipt.get('source_mtime_ns') != st.st_mtime_ns:
        raise ValueError('Stale Qwen cache')
    batch = {k:[v] for k,v in text.items()}
    batch.update({k:[v] for k,v in dict(mmh3_attention_mask=torch.ones(tags.shape,dtype=torch.bool),
        mmh3_body_present=torch.tensor(True), mmh3_body_latents=refs['body4d'], mmh3_lattice_latents=refs['lattice'],
        mmh3_conditioning_task=torch.tensor(3), mmh3_aligned_guide_count=torch.tensor(1),
        mmh3_reference_temporal_contract=torch.tensor(1), mmh3_reference_kinds=torch.tensor([1,1]),
        mmh3_reference_video_shapes=torch.tensor([refs[r].shape[1:] for r in ('prior','exo')]),
        mmh3_reference_audio_lengths=torch.zeros(2,dtype=torch.long), mmh3_reference_aligned_to_target=torch.tensor([True,False]),
        mmh3_reference_video_rows=torch.cat([patchify_video_latents(refs[r][None],(1,2,2))[0] for r in ('prior','exo')]),
        mmh3_reference_audio_rows=torch.empty(0,32,dtype=torch.bfloat16)).items()})
    begin=time.monotonic()
    state={'status':'running','stage':'loading_h3','step':0,'steps':args.steps,'attention':args.attention,'chunk_size':args.chunk_size if args.attention=='chunked' else None,'seed':args.seed,'shift':12,'gpu':torch.cuda.get_device_name(0),'turbo':args.turbo}
    progress(run/'progress.json',state)
    def snapshot(label):
        free_now,total_now=torch.cuda.mem_get_info(0)
        state.setdefault('memory',{})[label]={'allocated':torch.cuda.memory_allocated(0),
            'reserved':torch.cuda.memory_reserved(0),'peak_allocated':torch.cuda.max_memory_allocated(0),
            'free':free_now,'total':total_now}
        progress(run/'progress.json',state)
    with torch.no_grad():
        free_bytes, total_bytes = torch.cuda.mem_get_info(0)
        num_blocks=infer_transformer_config(BASE).num_layers
        from memory_strategy import choose_blocks
        capacity=total_bytes if args.attention=='dense' else min(total_bytes,free_bytes,45*1024**3)
        blocks_to_swap=choose_blocks(capacity,num_blocks,args.blocks_to_swap)
        state.update(blocks_to_swap=blocks_to_swap,free_gpu_bytes=free_bytes,total_gpu_bytes=total_bytes)
        progress(run/'progress.json',state)
        load_options={'loading_device':device}
        if blocks_to_swap:
            load_options={'loading_device':'cpu','target_device':device,'blocks_to_swap':blocks_to_swap,
                          'block_swap_h2d_only':True}
        transformer=load_transformer(BASE,mode='ref2va',attention_mode='torch',int8_convrot=True,**load_options)
        transformer.requires_grad_(False).eval()
        snapshot('after_load')
        if args.attention == 'chunked':
            from row_chunking import chunk_int8_projections
            state['chunked_int8_projections']=chunk_int8_projections(transformer,args.row_chunk)
        if blocks_to_swap:
            from musubi_tuner.modules.custom_offloading_utils import BlockSwapConfig
            swap=BlockSwapConfig(device=device,supports_backward=False,h2d_only=True,
                                 use_pinned_memory=False,ring_size=2,granularity='block')
            transformer.enable_block_swap(blocks_to_swap,swap)
            transformer.move_to_device_except_swap_blocks(device)
            transformer.switch_block_swap_for_inference()
        snapshot('after_swap')
        transformer.enable_varlen_padding(); transformer.enable_rgb_control_window(1,backend='sdpa')
        weights=load_file(str(EGO))
        network=lora_minimax_h3.create_arch_network_from_weights(.8,weights,unet=transformer,for_inference=True)
        network.apply_to(None,transformer,apply_text_encoder=False,apply_unet=True);network.load_state_dict(weights,strict=True)
        network.to(device=device,dtype=torch.bfloat16).requires_grad_(False).eval()
        for adapter in network.unet_loras: adapter.bank_multipliers=(.8,1.,1.)
        del weights
        dmd=None
        if args.turbo:
            from rgb_turbo import RGBTurbo
            dmd_weights=load_file(str(resource('EXO_TURBO')))
            turbo_storage='cpu' if args.attention == 'chunked' else device
            dmd=RGBTurbo(transformer,dmd_weights,1.,turbo_storage)
            del dmd_weights
            if args.attention == 'chunked':
                dmd.bound(args.row_chunk,model=transformer,execution_device=device)
                state['turbo_storage']='cpu_per_block'
            else:
                state['turbo_storage']='gpu'
        if args.attention == 'chunked':
            from row_chunking import chunk_feed_forward
            state['chunked_mlp_blocks']=chunk_feed_forward(transformer,args.row_chunk,dmd)
            state['row_chunk']=args.row_chunk
        snapshot('after_adapters')
        # Hooks report the first step only; no synchronization is introduced.
        first_step={'active':True}
        state['first_step_blocks']=[]
        for block_index,block in enumerate(transformer.blocks):
            def before(_module,_args,block_index=block_index):
                if first_step['active']:
                    state.update(stage='sampling',block=block_index+1,blocks=len(transformer.blocks),block_phase='start')
                    if block_index==0:snapshot('first_block_start')
                    else:progress(run/'progress.json',state)
            def after(_module,_args,_output,block_index=block_index):
                if first_step['active']:
                    free_now,_=torch.cuda.mem_get_info(0)
                    state['first_step_blocks'].append({'block':block_index+1,'allocated':torch.cuda.memory_allocated(0),
                        'reserved':torch.cuda.memory_reserved(0),'peak_allocated':torch.cuda.max_memory_allocated(0),'free':free_now})
                    state.update(block=block_index+1,block_phase='end',**backend_state)
                    progress(run/'progress.json',state)
            block.register_forward_pre_hook(before);block.register_forward_hook(after)
        backend=_NativeTrainingBackend(transformer,mode='ref2va');backend.body_token_mode=backend.lattice_token_mode='aligned'
        generator=torch.Generator(device=device).manual_seed(args.seed)
        video=torch.randn((1,24,17,40,40),device=device,dtype=torch.float32,generator=generator)
        sigmas,timesteps=shifted_flow_schedule(args.steps+1,12.,device)
        if len(timesteps)!=args.steps: raise ValueError('Unexpected sampler schedule length')
        stepper=DataWardStepper('euler')
        for index,timestep in enumerate(timesteps):
            step_started=time.monotonic()
            with torch.random.fork_rng(devices=[0]):
                torch.manual_seed(args.seed+1)
                prepared=backend._prepare_training_forward(transformer,batch,video.to(torch.bfloat16),None,timestep.reshape(1),timestep.reshape(1))
            if index==0: snapshot('after_prepare')
            if prepared.kwargs['audio_indices'].numel(): raise ValueError('Unexpected audio tokens')
            route=dmd.route(prepared.kwargs) if dmd is not None else nullcontext(prepared.kwargs)
            with route as routed,torch.autocast('cuda',dtype=torch.bfloat16):
                prediction=prepared.decode(transformer(**routed)).video
            if index==0:
                first_step['active']=False
                state.update(**backend_state)
            video=stepper(video,prediction,timestep,sigmas[index],sigmas[index+1])
            if not torch.isfinite(video).all(): raise ValueError(f'Nonfinite latent at step {index+1}')
            torch.cuda.synchronize()
            state.update(stage='sampling',step=index+1,step_seconds=time.monotonic()-step_started,seconds=time.monotonic()-begin,
                         peak_allocated_bytes=torch.cuda.max_memory_allocated(),peak_reserved_bytes=torch.cuda.max_memory_reserved())
            progress(run/'progress.json',state)
        tmp=run/'latents.tmp.safetensors'
        save_file({'latents':video.cpu().contiguous()},str(tmp),metadata={'steps':str(args.steps),'seed':str(args.seed),'shift':'12','turbo':str(args.turbo).lower()})
        os.rename(tmp,run/'latents.safetensors')
        if dmd is not None: dmd.close()
    state.update(status='ok',stage='complete',seconds=time.monotonic()-begin,latents=str(run/'latents.safetensors'))
    progress(run/'progress.json',state)


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--run-id',required=True,help='new output directory name')
    parser.add_argument('--steps',type=int,default=8)
    parser.add_argument('--seed',type=int,default=42)
    parser.add_argument('--no-turbo',dest='turbo',action='store_false',default=True)
    parser.add_argument('--blocks-to-swap',type=int,default=None,help='Override automatic CPU block offload; 0 disables')
    parser.add_argument('--attention',choices=('auto','dense','chunked'),default='auto')
    parser.add_argument('--chunk-size',type=int,default=512)
    parser.add_argument('--row-chunk',type=int,default=512)
    args=parser.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9_-]+',args.run_id) or args.steps<1 or args.chunk_size<1 or args.row_chunk<1:
        parser.error('Invalid run-id, steps or chunk size')
    run=STAGE/'runs'/args.run_id
    run.mkdir(parents=True,exist_ok=False)
    try:
        main(args,run)
    except Exception as exc:
        try:
            last=json.loads((run/'progress.json').read_text(encoding='utf-8'))
        except (OSError,ValueError):
            last={}
        last.update(status='failed',error=f'{type(exc).__name__}: {exc}',traceback=traceback.format_exc(),
                    attention=args.attention,turbo=args.turbo)
        progress(run/'progress.json',last)
        sys.exit(1)
