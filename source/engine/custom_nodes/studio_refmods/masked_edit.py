"""Studio adapter to installed H3 spatial editing; immutable source compositing."""
import json
import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image, ImageDraw
from .vendor.video_edit import build_latent, as_latent, hide_area
from studio.edit_region import validate

def region_masks(region, count, width, height):
    rows=validate(region,count/24)['keyframes']
    times=np.array([r['time'] for r in rows]); points=np.array([r['polygon'] for r in rows])
    masks=[]
    for i in range(count):
        t=i/24;j=int(np.searchsorted(times,t,side='right'))
        if j==0:p=points[0]
        elif j==len(rows):p=points[-1]
        else:p=points[j-1]+(points[j]-points[j-1])*(t-times[j-1])/(times[j]-times[j-1])
        im=Image.new('L',(width,height));ImageDraw.Draw(im).polygon([(round(x*(width-1)),round(y*(height-1))) for x,y in p],fill=255)
        masks.append(np.array(im,dtype=np.float32)/255)
    return torch.from_numpy(np.stack(masks))

def composite_alpha(images, region_json):
    n,h,w,_=images.shape
    mask=region_masks(json.loads(region_json),n,w,h)
    alpha=-F.max_pool2d(-mask[:,None],9,1,4)
    return F.avg_pool2d(alpha,9,1,4)[:,0]*mask

class StudioRecoveryMask:
    @classmethod
    def INPUT_TYPES(cls):return {'required':{'images':('IMAGE',),'region_json':('STRING',)}}
    RETURN_TYPES=('MASK',);FUNCTION='build';CATEGORY='Studio/Editing'
    def build(self,images,region_json):
        return (composite_alpha(images,region_json),)

class StudioMaskedEdit:
    @classmethod
    def INPUT_TYPES(cls):return {'required':{'conditioning':('CONDITIONING',),'vae':('VAE',),'images':('IMAGE',),'region_json':('STRING',)}}
    RETURN_TYPES=('CONDITIONING','LATENT','INT','MASK')
    FUNCTION='build';CATEGORY='Studio/Editing'
    def build(self,conditioning,vae,images,region_json):
        n,h,w,_=images.shape
        mask=region_masks(json.loads(region_json),n,w,h)
        video,vm,audio,am,size=build_latent(vae,images,mask,grow=0,width=w,height=h,feather=0)
        if size!=(w,h,n):raise ValueError('Spatial edit must preserve source geometry and frames.')
        # Composite only the explicitly selected area, with a small inward feather.
        alpha=composite_alpha(images,region_json)
        return conditioning,as_latent(video,vm,audio,am),0,alpha

class StudioMaskedComposite:
    @classmethod
    def INPUT_TYPES(cls):return {'required':{'images':('IMAGE',),'source':('IMAGE',),'mask':('MASK',)}}
    RETURN_TYPES=('IMAGE',);FUNCTION='compose';CATEGORY='Studio/Editing'
    def compose(self,images,source,mask):
        if images.shape!=source.shape or mask.shape!=images.shape[:3]:raise ValueError('Spatial composite geometry mismatch.')
        result=source.clone()
        for i in range(0,len(images),8):
            a=mask[i:i+8,...,None].to(result.device)
            result[i:i+8]=torch.lerp(source[i:i+8],images[i:i+8].to(result.device),a)
        return (result,)

class StudioMaskedReference:
    @classmethod
    def INPUT_TYPES(cls):return {'required':{'images':('IMAGE',),'region_json':('STRING',)}}
    RETURN_TYPES=('IMAGE',);FUNCTION='hide';CATEGORY='Studio/Editing'
    def hide(self,images,region_json):
        n,h,w,_=images.shape
        region=json.loads(region_json)
        mask=region_masks(region,n,w,h)
        return (hide_area(images,mask,None,w,h,False,'blur',48),)

NODE_CLASS_MAPPINGS={'StudioRecoveryMask':StudioRecoveryMask,'StudioMaskedEdit':StudioMaskedEdit,'StudioMaskedComposite':StudioMaskedComposite,'StudioMaskedReference':StudioMaskedReference}
