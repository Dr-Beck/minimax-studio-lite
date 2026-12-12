"""Bounded online softmax attention without the SDPA math backend."""
import math
import torch


def online_attention(q,k,v,mask,query_chunk=128,key_chunk=2048):
    """Attention [B,H,Q,D] with bool [Q,K] mask, FP32 accumulation.

    This is a conservative fallback when no fused SDPA kernel accepts the
    current GPU/mask. It does not allocate the full query-by-key matrix.
    """
    out=torch.empty_like(q);scale=1/math.sqrt(q.shape[-1])
    for qs in range(0,q.shape[-2],query_chunk):
        qe=min(qs+query_chunk,q.shape[-2]);query=q[:,:,qs:qe].float()
        maximum=torch.full((*query.shape[:-1],1),-torch.inf,device=q.device,dtype=torch.float32)
        denom=torch.zeros_like(maximum)
        acc=torch.zeros((*query.shape[:-1],v.shape[-1]),device=q.device,dtype=torch.float32)
        for ks in range(0,k.shape[-2],key_chunk):
            ke=min(ks+key_chunk,k.shape[-2]);allowed=mask[qs:qe,ks:ke]
            scores=torch.matmul(query,k[:,:,ks:ke].float().transpose(-2,-1))*scale
            scores.masked_fill_(~allowed[None,None],-torch.inf)
            batch_max=scores.amax(dim=-1,keepdim=True);new_max=torch.maximum(maximum,batch_max)
            safe=torch.where(torch.isfinite(new_max),new_max,torch.zeros_like(new_max))
            old_scale=torch.where(torch.isfinite(maximum),torch.exp(maximum-safe),torch.zeros_like(maximum))
            scores.sub_(safe).exp_()
            denom=denom*old_scale+scores.sum(dim=-1,keepdim=True)
            acc=acc*old_scale+torch.matmul(scores,v[:,:,ks:ke].float())
            maximum=new_max
        out[:,:,qs:qe].copy_(torch.where(denom>0,acc/denom.clamp_min(1e-30),0).to(q.dtype))
    return out
