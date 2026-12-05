"""Explicit native H3 Euler checkpoint sampler; ordinary runs never depend on it."""
import logging
import json
import os
import sys
import uuid
import hashlib
import re
from pathlib import Path
import torch
import comfy.model_base
from comfy_extras.nodes_custom_sampler import SamplerCustomAdvanced
from studio.storage import atomic_json
from . import raw_recovery
from .euler_resume_bridge import candidate_sampler
from .euler_provenance import identity,verify_original_literals
from .euler_resume_adapter import ENABLE_POWER_LOSS_FSYNC

def _publish_pointer(path,value):
    """Atomic process-crash publication; optional fsync covers power loss."""
    temporary=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        with temporary.open('w',encoding='utf8') as stream:
            json.dump(value,stream,ensure_ascii=False,separators=(',',':'))
            if ENABLE_POWER_LOSS_FSYNC:
                stream.flush();os.fsync(stream.fileno())
        os.replace(temporary,path)
    finally:
        temporary.unlink(missing_ok=True)


def checkpoint_path(prompt_id,node_id,run_id):
    return raw_recovery.directory(prompt_id)/('sampler-'+raw_recovery.token(node_id,0,run_id)+'.safetensors')


def warning_path(prompt_id,node_id,run_id):
    return raw_recovery.directory(prompt_id)/('sampler-'+raw_recovery.token(node_id,0,run_id)+'.warning.json')


def _state_io(patcher):
    match=None
    for kind,groups in patcher.wrappers.items():
        for key,entries in groups.items():
            if not entries:continue
            if (kind,key)!=('diffusion_model','h3_sla_state') or len(entries)!=1 or match is not None:
                raise ValueError('Модель содержит неподтверждённые sampler/attention wrappers.')
            fn=entries[0]
            module=sys.modules.get(fn.__module__.rsplit('.',1)[0]+'.resume_api')
            if module is None:raise ValueError('Версия H3SLA не поддерживает безопасное восстановление состояния.')
            from studio.euler_checkpoint import cache_sla_digest
            envelope=getattr(patcher,'_experimental_sla_resume',{})
            cache_sla_digest(module,envelope.get('version') if isinstance(envelope,dict) else None)
            module.approved_functions(patcher)
            match=module
    return match


def _warn(prompt_id,node_id,run_id,message):
    # A failure here must never interrupt the generation either.
    logging.warning('H3 partial checkpoint unavailable for %s: %s',node_id,message)
    try:atomic_json(warning_path(prompt_id,node_id,run_id),{'node_id':node_id,'error':str(message)[:500]})
    except Exception:pass


class StudioEulerRecoverySampler:
    RETURN_TYPES=('LATENT','LATENT');FUNCTION='sample';CATEGORY='MiniMax Studio/Recovery'
    @classmethod
    def INPUT_TYPES(cls):
        return {'required':{'noise':('NOISE',),'guider':('GUIDER',),'sampler':('SAMPLER',),
                            'sigmas':('SIGMAS',),'latent_image':('LATENT',),
                            'source_prompt_id':('STRING',),'source_node_id':('STRING',),
                            'source_run_id':('STRING',),'resume':('BOOLEAN',{'default':False})},
                'optional':{'allow_unverified_code':('BOOLEAN',{'default':False}),
                            'checkpoint_file':('STRING',{'default':''}),'checkpoint_sha256':('STRING',{'default':''}),
                            'checkpoint_candidates':('STRING',{'default':'[]'})},
                'hidden':{'prompt':'PROMPT'}}

    def sample(self,noise,guider,sampler,sigmas,latent_image,source_prompt_id,source_node_id,source_run_id,resume=False,prompt=None,allow_unverified_code=False,checkpoint_file='',checkpoint_sha256='',checkpoint_candidates='[]'):
        path=checkpoint_path(source_prompt_id,source_node_id,source_run_id)
        try:
            if resume:allow_unverified_code=True
            key=raw_recovery.token(source_node_id,0,source_run_id)
            output_path=checkpoint_path(source_prompt_id,source_node_id,source_run_id)
            fallback_paths=[]
            def on_published(destination):
                from studio.storage import read_json
                pointer=path.parent/('sampler-'+key+'.latest.json')
                try:old=read_json(pointer,{})
                except (OSError,ValueError):old={}
                previous=[]
                if isinstance(old,dict):
                    previous=[old.get('file')]+(old.get('previous',[]) if isinstance(old.get('previous'),list) else [])
                previous=[name for name in previous if isinstance(name,str) and name!=destination.name]
                _publish_pointer(pointer,{'file':destination.name,'previous':list(dict.fromkeys(previous))[:8]})
            if resume:
                pattern='sampler-'+re.escape(key)+'(?:-[0-9a-f]{32})?\\.safetensors'
                if not re.fullmatch(pattern,checkpoint_file):
                    raise ValueError('Не указан конкретный проверенный checkpoint.')
                path=path.parent/checkpoint_file
                if path.resolve().parent!=raw_recovery.directory(source_prompt_id).resolve():
                    raise ValueError('Недопустимый путь checkpoint.')
                try:previous=json.loads(checkpoint_candidates)
                except (TypeError,ValueError):previous=[]
                if isinstance(previous,list):
                    fallback_paths=[path.parent/name for name in previous
                                    if isinstance(name,str) and re.fullmatch(pattern,name) and name!=checkpoint_file
                                    and (path.parent/name).resolve().parent==path.parent.resolve()]
                # Each attempt writes its own files; the original and earlier
                # continuations remain untouched even if publication fails.
            if not isinstance(guider.model_patcher.model,comfy.model_base.MiniMaxH3):
                raise ValueError('Промежуточное восстановление доступно только для native H3.')
            info=_state_io(guider.model_patcher)
            device=guider.model_patcher.load_device
            receipt=raw_recovery.directory(source_prompt_id)/'workflow.json'
            if resume:
                changes=verify_original_literals(receipt,source_node_id,prompt,allow_model_change=allow_unverified_code,
                                                 allow_workflow_change=allow_unverified_code)
                if changes:logging.warning('H3 recovery: original workflow settings changed; user explicitly accepted possible differences')
            proof,metadata_available,model_fingerprints=identity(receipt,source_node_id,prompt,device,guider.model_patcher,
                                              allow_model_change=resume and allow_unverified_code)
            def checkpoint_error(exc):_warn(source_prompt_id,source_node_id,source_run_id,'Не удалось сохранить checkpoint: '+type(exc).__name__+': '+str(exc)[:300])
            def fallback_notice(meta):
                _warn(source_prompt_id,source_node_id,source_run_id,'Последний checkpoint повреждён; продолжение с предыдущего завершённого шага '+str(int(meta['step'])+1)+'.')
            selected,report=candidate_sampler(sampler,path,proof,resume=resume,h3_verified=True,
                identity_complete=True,unknown_wrappers=False,on_checkpoint_error=checkpoint_error,state_io=info,
                output_path=output_path,on_published=on_published,allow_unverified=allow_unverified_code,
                model_metadata_available=metadata_available,model_fingerprints=model_fingerprints,versioned_output=True,
                fallback_paths=fallback_paths,on_fallback=fallback_notice,storage_budget=raw_recovery.recovery_budget)
            if not report['enabled']:
                raise ValueError('; '.join(report['warnings']))
        except Exception as exc:
            if resume:raise ValueError('Нельзя безопасно продолжить этот checkpoint: '+str(exc)[:500]) from exc
            _warn(source_prompt_id,source_node_id,source_run_id,'Промежуточные шаги не сохраняются: '+str(exc)[:400])
            selected=sampler
        result=SamplerCustomAdvanced.execute(noise,guider,selected,sigmas,latent_image)
        return result.result


NODE_CLASS_MAPPINGS={'StudioEulerRecoverySampler':StudioEulerRecoverySampler}
