"""Studio-owned adapter for the pinned MIT Fantastic RefMod runtime."""
import json
from pathlib import Path
import numpy as np
import torch
from PIL import Image, ImageOps
import nodes
from studio.storage import Store, identifier
from studio.refmods import card, digest, MAX_TOKENS
from .vendor.refmod_create import encode_look, save_mod, save_preview
from .vendor.refmod_core import H3RefMod, encoder_record, load_cached
from .vendor.refmod_nodes import MiniMaxH3FantasticRefModTextEncode

ROOT=Path(__file__).resolve().parents[3]

class StudioCreateRefMod:
    @classmethod
    def INPUT_TYPES(cls):
        return {'required':{'vae':('VAE',),'project_id':('STRING',)}}
    RETURN_TYPES=('STRING',)
    FUNCTION='create'
    OUTPUT_NODE=True
    CATEGORY='Studio/RefMods'
    @classmethod
    def IS_CHANGED(cls, **kwargs):return float('nan')
    def create(self,vae,project_id):
        store=Store(ROOT); p=card(store,identifier(project_id)); m=p['refmod']; folder=store.project_dir(project_id)
        target=folder/'character.safetensors'
        if target.exists():
            raise ValueError('This version already has a RefMod; create a new character version.')
        sources=[]
        for asset in p['references']:
            if (asset['width'],asset['height'])!=(m['width'],m['height']):
                raise ValueError('RefMod sources must have exactly the selected dimensions.')
            path=folder/'assets'/asset['filename']
            if digest(path)!=asset['sha256']:raise ValueError('Source changed after preparation.')
            if asset['kind']=='image':
                with Image.open(path) as image:
                    arr=np.array(ImageOps.exif_transpose(image).convert('RGB')).astype(np.float32)/255
                tensor=torch.from_numpy(arr)[None]
            else:
                import av
                frames=[]
                with av.open(str(path)) as container:
                    for frame in container.decode(video=0):
                        frames.append(frame.to_ndarray(format='rgb24'))
                        if len(frames)>=asset['frames']:break
                if len(frames)!=asset['frames']:raise ValueError('Video reference is shorter than selected.')
                tensor=torch.from_numpy(np.stack(frames).astype(np.float32)/255)
            if tensor.shape[1:3]!=(m['height'],m['width']):raise ValueError('Decoded geometry differs from selected size.')
            sources.append((tensor,asset['kind']=='video'))
        if not sources:raise ValueError('No sources')
        frames=max((a.get('frames',1) for a in p['references']),default=1)
        latent,info=encode_look(vae,sources,mode='encode',ref_resolution=min(m['width'],m['height']),grid=16,
            latent_frames=frames,steps=0,max_tokens=MAX_TOKENS,label=p['title'])
        mod=H3RefMod(name=p['title'],kind='video' if latent.shape[2]>1 else 'image',latent=latent,
            latent_h=latent.shape[3],latent_w=latent.shape[4],latent_t=latent.shape[2],mode='encode',
            source='stack' if len(sources)>1 else 'video' if sources[0][1] else 'image',
            concept_type='identity',subject_name=p['title'],appearance=m['description'],description=m['description'])
        stored=encoder_record(mod,vae)
        save_preview(str(folder/'character'),info['first_frame'])
        save_mod(mod,str(folder/'character'),stored)
        return (str(target),)

class StudioRefModCondition:
    @classmethod
    def INPUT_TYPES(cls):
        return {'required':{'clip':('CLIP',),'vae':('VAE',),'audio_vae':('VAE',),'prompt':('STRING',),
            'project_id':('STRING',),'inputs_json':('STRING',),'width':('INT',),'height':('INT',),'length':('INT',)}}
    RETURN_TYPES=('CONDITIONING','LATENT')
    FUNCTION='encode'
    CATEGORY='Studio/RefMods'
    def encode(self,clip,vae,audio_vae,prompt,project_id,inputs_json,width,height,length):
        store=Store(ROOT); inputs=json.loads(inputs_json); mods=[]
        for row in inputs['refmods']:
            path=store.project_dir(identifier(row['id']))/'character.safetensors'
            if digest(path)!=row['sha256']:raise ValueError('RefMod fingerprint changed')
            mods.append((load_cached(str(path.with_suffix(''))),1.0))
        refs={'pictures':[],'videos':[],'video_audios':[],'video_specs':[],'audios':[]}
        image_loader=nodes.NODE_CLASS_MAPPINGS['StudioReferenceImage']()
        media_loader=nodes.NODE_CLASS_MAPPINGS['StudioReferenceMedia']()
        for row in inputs['pictures']:
            if row.get('role') == 'source_endpoint':
                side = 'head' if inputs['generation_mode'] == 'intro' else 'tail'
                refs['pictures'].append(media_loader.load(project_id,row['id'],width,height,inputs['context_frames'],side)[2])
            else:
                refs['pictures'].append(image_loader.load(project_id,row['id'])[0])
        for row in inputs['videos']:
            strict = (row.get('video_reference') or {}).get('strict_motion') is True
            if strict:
                from studio.strict_motion import video_size
                from studio.storage import legal_frames
                rw,rh=video_size(row.get('width',width),row.get('height',height),
                                 round(row['video_reference'].get('strict_motion_mp',.3)*1_000_000))
                count=min(362,legal_frames(min(15,float(row.get('duration') or 15))))
                image,audio,*_=media_loader.load(project_id,row['id'],rw,rh,count,'head',preserve_aspect=True,exact_context=False)
            else:
                image,audio,*_=media_loader.load(project_id,row['id'],width,height,min(length,345),'head')
            refs['videos'].append(image); refs['video_audios'].append(audio if row.get('has_audio') else None)
            refs['video_specs'].append({'strict_motion':strict})
        for row in inputs['audios']:
            refs['audios'].append(media_loader.load(project_id,row['id'],width,height,min(length,345),'head')[1])
        conditioning,mapping,latent=MiniMaxH3FantasticRefModTextEncode().encode(clip=clip,prompt=prompt,
            width=width,height=height,length=length,vae=vae,audio_vae=audio_vae,mods=mods,references=refs,
            max_total_tokens=MAX_TOKENS,stack_pictures='all')
        return conditioning,latent

NODE_CLASS_MAPPINGS={'StudioCreateRefMod':StudioCreateRefMod,'StudioRefModCondition':StudioRefModCondition}

from .masked_edit import NODE_CLASS_MAPPINGS as MASKED_EDIT_NODES
NODE_CLASS_MAPPINGS.update(MASKED_EDIT_NODES)
