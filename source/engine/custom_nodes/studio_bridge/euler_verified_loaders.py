"""Transparent native model/LoRA loaders with inexpensive file metadata.

Ordinary loading still proceeds if provenance cannot be established. Cache
keys include file identity. Metadata can change on copy/move and does not prove
the contents are identical.
"""
import copy
import hashlib
import json
import logging
from pathlib import Path
import folder_paths
import nodes

ENABLE_DEEP_MODEL_HASH=False

def deep_model_digest(path):
    """Optional future diagnostic; never called by ordinary loading."""
    if not ENABLE_DEEP_MODEL_HASH:raise RuntimeError('Deep model hashing is disabled')
    digest=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda:stream.read(4*1024*1024),b''):digest.update(chunk)
    return digest.hexdigest()

def file_token(path):
    stat=Path(path).stat()
    return json.dumps([stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns],separators=(',',':'))


def graph_file_token(category,name):
    try:
        path=folder_paths.get_full_path(category,name)
        return file_token(path) if path else 'unavailable'
    except (OSError,ValueError,TypeError):return 'unavailable'


def _attach(model,node_id,category,name,token):
    options=model.model_options
    transformer=copy.copy(options.get('transformer_options',{}))
    proof=list(transformer.get('_studio_model_provenance',[]))
    proof.append({'node_id':str(node_id),'category':category,'name':name,'token':token})
    transformer['_studio_model_provenance']=proof
    options['transformer_options']=transformer


def _prepare(category,name,token):
    try:
        path=folder_paths.get_full_path(category,name)
        if not path:return None
        return path,file_token(path)
    except Exception as exc:
        logging.warning('H3 loader provenance unavailable: %s',type(exc).__name__)
        return None


def _finalize(model,node_id,category,name,token,prepared):
    if not prepared:
        try:_attach(model,node_id,category,name,'unavailable')
        except Exception:logging.warning('H3 loader metadata unavailable')
        return
    try:
        path,observed=prepared
        if file_token(path)!=observed:observed='unavailable'
        _attach(model,node_id,category,name,observed)
    except Exception as exc:
        logging.warning('H3 loader provenance unavailable: %s',type(exc).__name__)
        _attach(model,node_id,category,name,'unavailable')


class StudioVerifiedUNETLoader(nodes.UNETLoader):
    @classmethod
    def INPUT_TYPES(cls):
        schema=copy.deepcopy(super().INPUT_TYPES())
        schema['required']['studio_file_token']=('STRING',)
        schema['hidden']={'studio_node_id':'UNIQUE_ID'}
        return schema
    FUNCTION='load_verified'
    def load_verified(self,unet_name,weight_dtype,studio_file_token,studio_node_id):
        prepared=_prepare('diffusion_models',unet_name,studio_file_token)
        model=super().load_unet(unet_name,weight_dtype)[0]
        _finalize(model,studio_node_id,'diffusion_models',unet_name,studio_file_token,prepared)
        return (model,)


class StudioVerifiedLoraLoaderModelOnly(nodes.LoraLoaderModelOnly):
    @classmethod
    def INPUT_TYPES(cls):
        schema=copy.deepcopy(super().INPUT_TYPES())
        schema['required']['studio_file_token']=('STRING',)
        schema['hidden']={'studio_node_id':'UNIQUE_ID'}
        return schema
    FUNCTION='load_verified'
    def load_verified(self,model,lora_name,strength_model,studio_file_token,studio_node_id):
        prepared=_prepare('loras',lora_name,studio_file_token)
        cached=getattr(self,'loaded_lora',None)
        if prepared and isinstance(cached,(tuple,list)) and cached and str(cached[0])==str(prepared[0]):
            # The native path-only cache may predate current file metadata.
            # Keep the cache intact and mark its identity as unknown.
            prepared=None
        result=super().load_lora_model_only(model,lora_name,strength_model)[0]
        _finalize(result,studio_node_id,'loras',lora_name,studio_file_token,prepared)
        return (result,)


NODE_CLASS_MAPPINGS={'StudioVerifiedUNETLoader':StudioVerifiedUNETLoader,
                     'StudioVerifiedLoraLoaderModelOnly':StudioVerifiedLoraLoaderModelOnly}
