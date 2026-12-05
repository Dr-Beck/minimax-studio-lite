"""Euler step checkpoint adapter used by the registered Studio recovery node.

The caller must validate supported model, graph and hook state. The adapter
implements step boundaries; it does not itself prove complete identity.
"""
import json
import hashlib
import logging
import os
import uuid
from pathlib import Path
import torch
from safetensors import safe_open
from safetensors.torch import save_file
from comfy.k_diffusion.sampling import sample_euler, to_d
from .euler_resume_prepared import prepared_identity, UnsupportedPreparedState
from .euler_fp16_scope import approved_fp16_callbacks
from studio.euler_checkpoint import validate_identity_metadata
from studio import euler_checkpoint as checkpoint_policy

ENABLE_POWER_LOSS_FSYNC=False

def _cpu(tensor):
    return tensor.detach().to(device='cpu').contiguous()


def _tensor_hash(tensor):
    value=_cpu(tensor).reshape(-1).view(torch.uint8)
    return hashlib.sha256(memoryview(value.numpy())).hexdigest()

def _same(a,b):
    return a.shape == b.shape and a.dtype == b.dtype and torch.equal(_cpu(a),_cpu(b))


def euler_adapter(path, identity, *, resume=False, after_saved=None, on_checkpoint_error=None, state_io=None,
                  output_path=None, on_published=None, allow_unverified=False, model_metadata_available=True,model_fingerprints=None,versioned_output=False,fallback_paths=(),on_fallback=None,storage_budget=None):
    """Return a native KSAMPLER sampler_function for default Euler (churn=0).

    A resumed call requires exactly the same prepared inpaint latent, noise,
    mask and sigma schedule. ``identity`` is caller-supplied and is not proof
    of weights, conditioning, environment, determinism or custom hook state.
    """
    path=Path(path)
    destination=Path(output_path) if output_path is not None else path
    def run(model, initial_x, sigmas, extra_args=None, callback=None, disable=None, **options):
        if options.get('s_churn',0) != 0:
            exc=ValueError('Промежуточное восстановление Euler с churn пока недоступно.')
            if resume:raise exc
            if on_checkpoint_error is not None:on_checkpoint_error(exc)
            return sample_euler(model,initial_x,sigmas,extra_args=extra_args,callback=callback,disable=disable,**options)
        args={} if extra_args is None else extra_args
        try:
            guider=model.inner_model
            sampling=guider.inner_model.model_sampling
            approved=state_io.approved_functions(guider.model_patcher) if state_io is not None else {}
            approved.update(approved_fp16_callbacks(guider.model_patcher))
            model_options=dict(args.get('model_options',{}))
            transformer=dict(model_options.get('transformer_options',{}))
            transformer.pop('_studio_model_provenance',None)
            model_options['transformer_options']=transformer
            prepared=prepared_identity(guider.conds,{'model_options':model_options,
                'seed':args.get('seed'),'cfg':guider.cfg,
                'sampling_type':type(sampling).__module__+'.'+type(sampling).__qualname__,
                'shift':getattr(sampling,'shift',None),'audio_shift':getattr(sampling,'audio_shift',None),
                'torch_version':str(torch.__version__),'cuda_runtime':torch.version.cuda,
                'deterministic_algorithms':torch.are_deterministic_algorithms_enabled(),
                'matmul_flags':{name:getattr(torch.backends.cuda.matmul,name,None) for name in (
                    'allow_tf32','allow_fp16_accumulation','allow_fp16_reduced_precision_reduction',
                    'allow_bf16_reduced_precision_reduction')}},approved_functions=approved,lightweight=True)
        except Exception as exc:
            if resume:raise ValueError('Cannot verify prepared H3 conditioning/options: '+str(exc)) from exc
            if on_checkpoint_error is not None:on_checkpoint_error(exc)
            logging.warning('Euler checkpoint disabled: prepared state cannot be verified')
            return sample_euler(model,initial_x,sigmas,extra_args=args,callback=callback,disable=disable,**options)
        mask=args.get('denoise_mask')
        shapes=getattr(model.inner_model.inner_model,'latent_shapes',None)
        if not shapes or len(shapes)!=2:
            exc=ValueError('Expected exactly two H3 AV latent shapes')
            if resume:raise exc
            if on_checkpoint_error is not None:on_checkpoint_error(exc)
            return sample_euler(model,initial_x,sigmas,extra_args=args,callback=callback,disable=disable,**options)
        shapes_json=json.dumps([list(shape) for shape in shapes],separators=(',',':'))
        if not isinstance(model.latent_image,torch.Tensor) or not isinstance(model.noise,torch.Tensor):
            exc=ValueError('Packed latent and inpaint noise are required')
            if resume:raise exc
            if on_checkpoint_error is not None:on_checkpoint_error(exc)
            return sample_euler(model,initial_x,sigmas,extra_args=args,callback=callback,disable=disable,**options)
        offset=0
        def save_event(event):
            try:
                # Native Euler computes d before invoking the callback. The
                # callback may mutate x or denoised in place.
                derivative=to_d(event['x'],event['sigma_hat'],event['denoised'])
                x_before=_cpu(event['x']).clone()
                denoised_before=_cpu(event['denoised']).clone()
            except Exception as exc:
                derivative=None
                if on_checkpoint_error is not None:on_checkpoint_error(exc)
            if callback is not None:callback(event)
            if derivative is None:return
            try:
                # The native callback precedes the Euler update. Compute the
                # identical update into a separate tensor for a completed-step
                # checkpoint; native Euler still performs its own update.
                i=event['i'];sigma_hat=event['sigma_hat']
                completed_x=event['x']+derivative*(sigmas[i+1]-sigma_hat)
                tensors={'x':_cpu(completed_x),'x_before':x_before,'denoised':denoised_before,
                         'latent':_cpu(model.latent_image),'noise':_cpu(model.noise),
                         'sigmas':_cpu(sigmas),'cpu_rng':torch.get_rng_state()}
                if mask is not None:tensors['mask']=_cpu(mask)
                if event['x'].device.type=='cuda':tensors['cuda_rng']=torch.cuda.get_rng_state(event['x'].device).cpu()
            except Exception as exc:
                logging.warning('Euler checkpoint preparation failed; previous checkpoint retained: %s',type(exc).__name__)
                if on_checkpoint_error is not None:on_checkpoint_error(exc)
                return
            state_receipt=None
            try:
                if state_io is not None:
                    state_receipt,state_tensors=state_io.export_state(model.inner_model.model_patcher)
                    tensors.update(state_tensors)
            except Exception as exc:
                logging.warning('Euler checkpoint skipped: SLA state is not exportable: %s',exc)
                if on_checkpoint_error is not None:on_checkpoint_error(exc)
                return
            meta={'format':'euler-completed-step-v2','identity':identity,'prepared':prepared,'step':str(event['i']),
                  'identity_scheme':'model-stat-v1','model_metadata_available':str(bool(model_metadata_available)),
                  'prepared_scheme':'tensor-shape-v1',
                  'model_fingerprints':json.dumps(model_fingerprints or {},sort_keys=True,separators=(',',':')),
                  'device_type':event['x'].device.type,'mask_present':str(mask is not None),'shapes':shapes_json}
            try:
                from studio.process_identity import capture
                process=capture(os.getpid(),os.environ.get('STUDIO_ENGINE_INSTANCE'))
                if process:meta['writer_process']=json.dumps(process,sort_keys=True,separators=(',',':'))
            except Exception:
                # Sampling and the checkpoint itself remain useful; without
                # proof, in-place continuation across restart is unavailable.
                pass
            target=destination.with_name(destination.stem+'-'+uuid.uuid4().hex+'.safetensors') if versioned_output else destination
            partial=target.with_name(target.name+'.'+uuid.uuid4().hex+'.partial')
            try:
                if state_receipt is not None:meta['sla_receipt']=json.dumps(state_receipt,sort_keys=True,separators=(',',':'))
                if checkpoint_policy.ENABLE_CHECKPOINT_SHA:
                    meta['tensor_sha256']=json.dumps({key:_tensor_hash(value) for key,value in tensors.items()},sort_keys=True,separators=(',',':'))
                    meta['metadata_sha256']=hashlib.sha256(json.dumps(meta,sort_keys=True,separators=(',',':')).encode('utf8')).hexdigest()
                destination.parent.mkdir(parents=True,exist_ok=True)
                from contextlib import nullcontext
                with storage_budget(tensors) if storage_budget else nullcontext() as used:
                    save_file(tensors,str(partial),metadata=meta)
                    if used is not None:
                        used(partial)
                    if ENABLE_POWER_LOSS_FSYNC:
                        with partial.open('r+b') as file:os.fsync(file.fileno())
                    os.replace(partial,target)
                    if on_published is not None:on_published(target)
            except Exception as exc:
                logging.warning('Euler checkpoint not saved; previous checkpoint retained: %s: %s',type(exc).__name__,exc)
                if on_checkpoint_error is not None:on_checkpoint_error(exc)
                return
            finally:
                try:partial.unlink(missing_ok=True)
                except OSError:pass
            if after_saved is not None:after_saved(event)
        if resume:
            for candidate in (path,*fallback_paths):
                try:
                    with safe_open(str(candidate),framework='pt',device='cpu') as f:
                        metadata=f.metadata();data={k:f.get_tensor(k) for k in f.keys()}
                    required={'x','x_before','denoised','latent','noise','sigmas','cpu_rng'}
                    if not isinstance(metadata,dict) or not required.issubset(data):
                        raise ValueError('Checkpoint structure is incomplete')
                    if metadata.get('format')!='euler-completed-step-v2' or not 0<=int(metadata['step'])<len(sigmas)-1:
                        raise ValueError('Invalid checkpoint step or format')
                    if checkpoint_policy.ENABLE_CHECKPOINT_SHA:
                        expected_metadata=metadata.get('metadata_sha256')
                        if expected_metadata is not None:
                            actual_metadata=hashlib.sha256(json.dumps({k:v for k,v in metadata.items() if k!='metadata_sha256'},
                                sort_keys=True,separators=(',',':')).encode('utf8')).hexdigest()
                            if expected_metadata!=actual_metadata:raise ValueError('Checkpoint metadata integrity mismatch')
                        if 'tensor_sha256' in metadata:
                            expected_hashes=json.loads(metadata['tensor_sha256'])
                            if set(expected_hashes)!=set(data) or any(_tensor_hash(value)!=expected_hashes[key] for key,value in data.items()):
                                raise ValueError('Checkpoint tensor integrity mismatch')
                    if candidate!=path:
                        logging.warning('H3 recovery: latest checkpoint damaged; continuing from previous step %s',metadata.get('step'))
                        if on_fallback is not None:on_fallback(metadata)
                    break
                except Exception as exc:
                    logging.warning('H3 recovery checkpoint unavailable: %s',type(exc).__name__)
            else:raise ValueError('Сохранённые checkpoint повреждены или недоступны; исходные файлы сохранены.')
            validate_identity_metadata(metadata,identity,prepared,allow_unverified,model_metadata_available)
            if metadata.get('shapes')!=shapes_json:
                raise ValueError('Checkpoint AV shapes mismatch')
            if metadata.get('device_type')!=initial_x.device.type:
                raise ValueError('Checkpoint device type mismatch')
            if any(not _same(a,b) for a,b in ((sigmas,data['sigmas']),(model.latent_image,data['latent']),(model.noise,data['noise']))):
                raise ValueError('Latent, noise или sigma несовместимы с checkpoint. Исходный checkpoint сохранён; можно запустить новый дубль.')
            if (mask is None)!=('mask' not in data) or (mask is not None and not _same(mask,data['mask'])):
                raise ValueError('Маска несовместима с checkpoint. Исходный checkpoint сохранён; можно запустить новый дубль.')
            offset=int(metadata['step']);x=data['x'].to(initial_x.device);denoised=data['denoised'].to(initial_x.device)
            if x.shape!=initial_x.shape or x.dtype!=initial_x.dtype or not 0<=offset<len(sigmas)-1:
                raise ValueError('Checkpoint step or packed shape mismatch')
            if (state_io is None) != ('sla_receipt' not in metadata):
                raise ValueError('Checkpoint SLA extension does not match renderer')
            if state_io is not None:
                state_tensors={k:v for k,v in data.items() if k.startswith('sla_lut_')}
                flags=(getattr(torch.backends.cuda.matmul,'allow_fp16_reduced_precision_reduction',None),
                       getattr(torch.backends.cuda.matmul,'allow_bf16_reduced_precision_reduction',None))
                state_io.import_state(model.inner_model.model_patcher,json.loads(metadata['sla_receipt']),state_tensors,initial_x.device,flags)
            torch.set_rng_state(data['cpu_rng'])
            if initial_x.device.type=='cuda':torch.cuda.set_rng_state(data['cuda_rng'],initial_x.device)
            # Recreate the completed callback for output/preview bookkeeping;
            # preserve RNG state so preview code cannot perturb later sampling.
            if callback is not None:
                cpu_rng=torch.get_rng_state();cuda_rng=torch.cuda.get_rng_state(initial_x.device) if initial_x.device.type=='cuda' else None
                callback({'x':data['x_before'].to(initial_x.device).clone(),'denoised':denoised.clone(),'i':offset,'sigma':sigmas[offset],'sigma_hat':sigmas[offset]})
                torch.set_rng_state(cpu_rng)
                if cuda_rng is not None:torch.cuda.set_rng_state(cuda_rng,initial_x.device)
            # x is already the completed output of the checkpointed step.
            start=offset+1
            logging.info('H3 partial resume: restored %d/%d completed steps; starting at step %d',
                         start,len(sigmas)-1,start+1)
            if start>=len(sigmas)-1:return x
            def shifted(event):
                event=dict(event);event['i']+=start
                logging.info('H3 partial resume: forward step %d/%d finished',
                             event['i']+1,len(sigmas)-1)
                save_event(event)
            return sample_euler(model,x,sigmas[start:],extra_args=args,callback=shifted,disable=disable,**options)
        return sample_euler(model,initial_x,sigmas,extra_args=args,callback=save_event,disable=disable,**options)
    return run
