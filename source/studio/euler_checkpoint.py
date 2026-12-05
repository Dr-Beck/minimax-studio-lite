"""Read-only discovery of durable H3 Euler checkpoints without torch."""
import hashlib,json,struct,re
from functools import lru_cache
from pathlib import Path
from .storage import read_json

# Optional diagnostic only. Normal checkpoint writes and reads do not hash
# payloads or metadata; safetensors structure is still validated.
ENABLE_CHECKPOINT_SHA=False

def cache_sla_digest(module,initial=None):
    """Memoize unchanged H3SLA package digest once per renderer process."""
    original=module.package_digest
    if getattr(original,'_studio_cached_digest',False):return
    cached=lru_cache(maxsize=1)((lambda:initial) if isinstance(initial,str) and initial else original)
    cached._studio_cached_digest=True
    module.package_digest=cached

def validate_identity_metadata(metadata,identity,prepared,allow_unverified,model_metadata_available):
    if metadata.get('format')!='euler-completed-step-v2':
        raise ValueError('Unsupported checkpoint format')
    legacy=metadata.get('identity_scheme') is None
    if not legacy and metadata.get('identity_scheme')!='model-stat-v1':
        raise ValueError('Unsupported checkpoint identity scheme')
    if (legacy or metadata.get('identity')!=identity or metadata.get('model_metadata_available')!='True' or not model_metadata_available) and not allow_unverified:
        raise ValueError('Model identity is not confirmed; explicit recovery is required')
    if not legacy and metadata.get('prepared')!=prepared and not allow_unverified:
        raise ValueError('Checkpoint prepared conditioning or options mismatch')
    return 'legacy-sha-v1' if legacy else 'model-stat-v1'


def _token(node,slot,run_id):
    return hashlib.sha256((str(run_id)+'\0'+str(node)+'\0'+str(slot)).encode()).hexdigest()

def checkpoint_path(folder,key):
    """Resolve an atomically published continuation without following a path."""
    folder=Path(folder)
    try:
        pointer=read_json(folder/('sampler-'+key+'.latest.json'),{})
        name=pointer.get('file') if isinstance(pointer,dict) else None
        if (isinstance(name,str) and re.fullmatch('sampler-'+re.escape(key)+'-[0-9a-f]{32}\\.safetensors',name)
                and (folder/name).is_file()):
            return folder/name
    except (OSError,ValueError,UnicodeError):
        pass
    return folder/('sampler-'+key+'.safetensors')

def checkpoint_candidates(folder,key):
    folder=Path(folder);preferred=checkpoint_path(folder,key)
    pattern=re.compile('sampler-'+re.escape(key)+'-[0-9a-f]{32}\\.safetensors')
    ordered=[preferred]
    try:
        pointer=read_json(folder/('sampler-'+key+'.latest.json'),{})
        previous=pointer.get('previous',[]) if isinstance(pointer,dict) else []
        if isinstance(previous,list):
            ordered.extend(folder/name for name in previous if isinstance(name,str) and pattern.fullmatch(name))
    except (OSError,ValueError,UnicodeError):pass
    # Concurrent renderers can publish different branches. Every version is
    # immutable and renamed only after writing, so keep unindexed versions
    # discoverable even if a later pointer update overwrote their reference.
    versions=[]
    for path in folder.glob('sampler-'+key+'-*.safetensors'):
        if pattern.fullmatch(path.name):
            try:versions.append((path.stat().st_mtime_ns,path))
            except OSError:pass
    ordered.extend(path for _,path in sorted(versions,key=lambda row:row[0],reverse=True))
    ordered.append(folder/('sampler-'+key+'.safetensors'))
    return list(dict.fromkeys(ordered))

def available(root,prompt_id,*,verify=False,checkpoint_file=None):
    if not isinstance(prompt_id,str) or not 1<=len(prompt_id)<=256:return []
    folder=Path(root)/'runtime'/'raw-recovery'/hashlib.sha256(prompt_id.encode()).hexdigest()
    try:receipt=read_json(folder/'workflow.json',{})
    except (OSError,ValueError,UnicodeError):return []
    if not isinstance(receipt,dict):return []
    if receipt.get('prompt_id')!=prompt_id or not isinstance(receipt.get('samplers'),list):return []
    run_id=receipt.get('run_id','');found=[]
    for node in receipt['samplers']:
        if not isinstance(node,str):continue
        candidates=checkpoint_candidates(folder,_token(node,0,run_id))
        if checkpoint_file is not None:
            candidates=[path for path in candidates if path.name==checkpoint_file]
        for index,path in enumerate(candidates):
          try:
            size=path.stat().st_size
            with path.open('rb') as f:
                length=struct.unpack('<Q',f.read(8))[0]
                if not 2<=length<=min(size-8,20*1024*1024):continue
                header_bytes=f.read(length);header=json.loads(header_bytes)
            meta=header.get('__metadata__',{})
            if meta.get('format')!='euler-completed-step-v2':continue
            names=set(header)-{'__metadata__'}
            required={'x','x_before','denoised','latent','noise','sigmas','cpu_rng'}
            if not required.issubset(names):continue
            hashes=None
            if ENABLE_CHECKPOINT_SHA:
                expected=meta.get('metadata_sha256')
                if expected is not None:
                    actual=hashlib.sha256(json.dumps({k:v for k,v in meta.items() if k!='metadata_sha256'},
                        sort_keys=True,separators=(',',':')).encode('utf8')).hexdigest()
                    if expected!=actual:continue
                if 'tensor_sha256' in meta:
                    hashes=json.loads(meta['tensor_sha256'])
                    if set(hashes)!=names:continue
            offsets=[]
            for name in names:
                row=header[name];a,b=row['data_offsets']
                if type(a) is not int or type(b) is not int or not 0<=a<=b<=size-8-length:raise ValueError('Invalid offsets')
                offsets.append((a,b))
            offsets.sort()
            if offsets[0][0]!=0 or any(left[1]!=right[0] for left,right in zip(offsets,offsets[1:])) or offsets[-1][1]!=size-8-length:continue
            if verify and ENABLE_CHECKPOINT_SHA and hashes is not None:
                file_digest=hashlib.sha256();file_digest.update(struct.pack('<Q',length));file_digest.update(header_bytes)
                with path.open('rb') as f:
                    for name in sorted(names,key=lambda n:header[n]['data_offsets'][0]):
                        a,b=header[name]['data_offsets'];f.seek(8+length+a);remaining=b-a
                        digest=hashlib.sha256()
                        while remaining:
                            chunk=f.read(min(4*1024*1024,remaining))
                            if not chunk:raise ValueError('Truncated tensor')
                            digest.update(chunk);file_digest.update(chunk);remaining-=len(chunk)
                        if digest.hexdigest()!=hashes[name]:raise ValueError('Checkpoint checksum mismatch')
            step=int(meta['step']);shape=header['sigmas']['shape']
            if not isinstance(shape,list) or len(shape)!=1 or not 0<=step<shape[0]-1:continue
            item={'node_id':node,'completed_steps':step+1,'total_steps':shape[0]-1,'checkpoint_file':path.name}
            if verify and ENABLE_CHECKPOINT_SHA and hashes is not None:
                item.update(checkpoint_file=path.name,checkpoint_sha256=file_digest.hexdigest())
            if meta.get('writer_process'):
                proof=json.loads(meta['writer_process'])
                if isinstance(proof,dict):item['writer_process']=proof
            if index:item['fallback_from_damaged']=True
            found.append(item)
            break
          except (OSError,ValueError,TypeError,KeyError,OverflowError,struct.error,json.JSONDecodeError):continue
    return found
