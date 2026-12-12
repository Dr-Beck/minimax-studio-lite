"""Memory-bounded token-row execution for frozen INT8 H3 inference."""
from types import MethodType


def chunk_int8_projections(transformer, rows):
    """Chunk base ConvRot linear forwards, leaving LoRA/Turbo hooks outside.

    ConvRot quantization and matmul operate independently per input row.
    Install before attaching inference adapters so their original base forward
    captures this bounded implementation.
    """
    import torch
    count=0
    for module in transformer.modules():
        if not isinstance(module,torch.nn.Linear) or not hasattr(module,'_convrot_groupsize'):
            continue
        original=module.forward
        def forward(self,x,_original=original):
            if x.ndim<2 or x.shape[-2]<=rows:
                return _original(x)
            result=None
            for start in range(0,x.shape[-2],rows):
                value=_original(x[...,start:start+rows,:])
                if result is None:
                    result=value.new_empty((*x.shape[:-1],value.shape[-1]))
                result[...,start:start+value.shape[-2],:].copy_(value)
            return result
        module.forward=MethodType(forward,module)
        count+=1
    return count


def chunk_feed_forward(transformer, rows, turbo):
    """Bound full-width SwiGLU intermediates while preserving token banks."""
    from musubi_tuner.minimax_h3.token_lora import chunk_token_lora_ranges
    count=0
    for block in transformer.blocks:
        mlp=block.mlp
        def forward(self,hidden_states,token_lora_ranges=None):
            if hidden_states.shape[-2]<=rows:
                return self._forward_rows(hidden_states,token_lora_ranges)
            result=hidden_states.new_empty(hidden_states.shape)
            previous=turbo.layout if turbo is not None else None
            try:
                for start in range(0,hidden_states.shape[-2],rows):
                    end=min(start+rows,hidden_states.shape[-2])
                    if previous is not None:
                        indices,length,times=previous
                        if length!=hidden_states.shape[-2]:raise ValueError('Unexpected Turbo FFN sequence')
                        selected=indices[(indices>=start)&(indices<end)]-start
                        turbo.layout=(selected,end-start,times)
                    ranges=chunk_token_lora_ranges(token_lora_ranges,start,end)
                    part=self._forward_rows(hidden_states[...,start:end,:],ranges)
                    result[...,start:end,:].copy_(part)
            finally:
                if turbo is not None:turbo.layout=previous
            return result
        mlp.forward=MethodType(forward,mlp)
        count+=1
    return count
