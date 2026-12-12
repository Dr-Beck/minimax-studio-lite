"""Apply Turbo deltas to RGB rows while leaving control rows unchanged."""
from contextlib import contextmanager
import re
import torch
from torch.nn import functional as F


class RGBTurbo:
    def __init__(self, model, weights, multiplier, device):
        from musubi_tuner.networks import lora_minimax_h3
        self.layout=None;self.handles=[];self.multiplier=multiplier
        modules={'lora_unet_'+n.replace('.','_'):(n,m) for n,m in model.named_modules() if isinstance(m,torch.nn.Linear)}
        converted=lora_minimax_h3.convert_foreign_lora({k:v for k,v in weights.items() if not k.endswith('.bias.diff')},allow_full_targets=True)
        projections={};used=set()
        for name in sorted({k.split('.',1)[0] for k in converted}):
            if name not in modules:raise ValueError(f'Unknown Turbo projection {name}')
            path,module=modules[name]
            keys=[name+s for s in ('.lora_down.weight','.lora_up.weight','.alpha')]
            if any(k not in converted for k in keys):raise ValueError(f'Incomplete Turbo projection {name}')
            down,up,alpha=(converted[k] for k in keys);used.update(keys)
            if down.ndim!=2 or up.ndim!=2 or down.shape[0]!=up.shape[1] or (up.shape[0],down.shape[1])!=module.weight.shape:
                raise ValueError(f'Turbo shape mismatch {path}')
            if not all(torch.isfinite(x).all() for x in (down,up,alpha)):raise ValueError(f'Nonfinite Turbo {path}')
            if path.startswith('token_refiner.'):continue
            modulation=bool(re.fullmatch(r'(?:blocks\.\d+|final_layer)\.adaln_proj\.linear',path))
            if not modulation and not re.fullmatch(r'blocks\.\d+\.(?:attn\.(?:qkv_proj|out_proj)|mlp\.(?:fc1|fc2))',path):
                raise ValueError(f'Unsupported Turbo projection {path}')
            dtype=module.weight.dtype if module.weight.is_floating_point() else down.dtype
            projections[path]={'module':module,'down':down.to(device=device,dtype=dtype),
              'up':up.to(device=device,dtype=(module.weight.dtype if module.weight.is_floating_point() else up.dtype)),
              'scale':float(alpha)/down.shape[0],'bias':None,'modulation':modulation}
        if used!=set(converted):raise ValueError('Unconsumed Turbo tensors')
        for key,value in weights.items():
            if not key.endswith('.bias.diff'):continue
            path=key.removeprefix('diffusion_model.').removesuffix('.bias.diff');p=projections.get(path)
            if p is None or not p['modulation'] or p['module'].bias is None or value.shape!=p['module'].bias.shape or not torch.isfinite(value).all():
                raise ValueError(f'Invalid Turbo bias {key}')
            p['bias']=value.to(device)
        self.projections=projections
        for projection in projections.values():
            self.handles.append(projection['module'].register_forward_hook(self._hook(projection)))

    def _hook(self,p):
        def hook(module,args,result):
            if self.layout is None:return result
            indices,length,n=self.layout;x=args[0]
            if p['modulation']:
                if x.ndim!=2 or x.shape[0]!=2*n:raise ValueError('Unexpected modulation shape')
                selected=x[n:2*n]
            else:
                if x.ndim!=3 or x.shape[-2]!=length:raise ValueError('Unexpected token layout')
                selected=x.index_select(-2,indices)
            delta=F.linear(F.linear(selected,p['down'].to(selected.dtype)),p['up'].to(selected.dtype))*p['scale']
            if p['bias'] is not None:delta=delta+p['bias'].to(delta.dtype)
            if p['modulation']:
                return torch.cat((result[:n],(result[n:2*n]+self.multiplier*delta).to(result.dtype),result[2*n:]),dim=0)
            return result.index_copy(-2,indices,(result.index_select(-2,indices)+self.multiplier*delta).to(result.dtype))
        return hook

    @contextmanager
    def route(self,kwargs):
        if self.layout is not None:raise RuntimeError('Nested Turbo routing')
        indices=kwargs['video_indices'];keep=torch.ones_like(indices,dtype=torch.bool)
        for start,end,bank in kwargs['token_lora_ranges']:
            if bank not in (1,2):raise ValueError('Unknown control bank')
            keep &= (indices<start)|(indices>=end)
        indices=indices[keep]
        if not indices.numel():raise ValueError('No RGB rows')
        n=kwargs['timestep'].numel();timesteps=kwargs['timestep_indices'].clone();timesteps[indices]+=n
        self.layout=(indices,kwargs['position_ids'].shape[0],n)
        try:yield {**kwargs,'timestep':torch.cat((kwargs['timestep'],kwargs['timestep'])),'timestep_indices':timesteps}
        finally:self.layout=None

    def bound(self, rows, *, model=None, execution_device=None):
        """Use small in-place inference updates and optionally stream adapters per block."""
        self.close()
        by_block={}
        if model is not None:
            if execution_device is None:
                raise ValueError('Execution device is required for Turbo offload')
            for path,p in self.projections.items():
                match=re.match(r'blocks\.(\d+)\.',path)
                if match:
                    by_block.setdefault(int(match.group(1)),[]).append(p)
                else:
                    for key in ('down','up','bias'):
                        if p[key] is not None:p[key]=p[key].to(execution_device)
            for index,entries in by_block.items():
                def enter(_module,_args,entries=entries):
                    for p in entries:
                        for key in ('down','up','bias'):
                            value=p[key]
                            if value is not None:
                                p['_cpu_'+key]=value
                                p[key]=value.to(execution_device)
                def leave(_module,_args,_output,entries=entries):
                    for p in entries:
                        for key in ('down','up','bias'):
                            cpu_key='_cpu_'+key
                            if cpu_key in p:p[key]=p.pop(cpu_key)
                self.handles.append(model.blocks[index].register_forward_pre_hook(enter))
                self.handles.append(model.blocks[index].register_forward_hook(leave))
        def make_hook(p):
            def hook(module,args,result):
                if self.layout is None:return result
                indices,length,n=self.layout;x=args[0]
                if p['modulation']:
                    if x.ndim!=2 or x.shape[0]!=2*n:raise ValueError('Unexpected modulation shape')
                    selected=x[n:2*n]
                    delta=F.linear(F.linear(selected,p['down'].to(selected.dtype)),p['up'].to(selected.dtype))*p['scale']
                    if p['bias'] is not None:delta=delta+p['bias'].to(delta.dtype)
                    result[n:2*n].copy_((result[n:2*n]+self.multiplier*delta).to(result.dtype))
                    return result
                if x.ndim!=3 or x.shape[-2]!=length:raise ValueError('Unexpected token layout')
                for offset in range(0,indices.numel(),rows):
                    idx=indices[offset:offset+rows]
                    selected=x.index_select(-2,idx)
                    delta=F.linear(F.linear(selected,p['down'].to(selected.dtype)),p['up'].to(selected.dtype))*p['scale']
                    if p['bias'] is not None:delta=delta+p['bias'].to(delta.dtype)
                    updated=(result.index_select(-2,idx)+self.multiplier*delta).to(result.dtype)
                    result.index_copy_(-2,idx,updated)
                return result
            return hook
        for p in self.projections.values():
            self.handles.append(p['module'].register_forward_hook(make_hook(p)))

    def close(self):
        for handle in self.handles:handle.remove()
        self.handles.clear()
