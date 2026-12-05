"""Bounded native tensor inputs from immutable Studio media assets."""
import json
from pathlib import Path
import wave
import numpy as np
import torch
from studio.storage import Store, contained, identifier
from studio.media_inputs import run_media
from studio.source_media import prepared_source

ROOT = Path(__file__).resolve().parents[3]


class StudioReferenceMedia:
    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {'project_id': ('STRING',), 'asset_id': ('STRING',), 'width': ('INT',), 'height': ('INT',),
                             'frames': ('INT', {'min': 5, 'max': 362}), 'side': (['head', 'tail'],)},
                'optional': {'preserve_aspect': ('BOOLEAN', {'default': False}), 'preserve_full': ('BOOLEAN', {'default': False}),
                             'exact_context': ('BOOLEAN', {'default': True})}}
    RETURN_TYPES = ('IMAGE', 'AUDIO', 'IMAGE')
    RETURN_NAMES = ('frames', 'audio', 'endpoint')
    FUNCTION = 'load'
    CATEGORY = 'MiniMax Studio'

    def load(self, project_id, asset_id, width, height, frames, side, preserve_full=False, preserve_aspect=False, exact_context=True):
        folder = Store(ROOT).project_dir(project_id) / 'assets'
        asset = json.loads((folder / (identifier(asset_id) + '.json')).read_text('utf-8'))
        from studio.media_inputs import asset_path
        path = asset_path(Store(ROOT), project_id, asset)
        start = 0
        if asset['kind'] == 'video':
            cache, meta = prepared_source(ROOT, project_id, asset_id, width, height, **({'fit':'contain'} if preserve_aspect else {}))
            if exact_context and frames in (5, 22, 39, 56) and meta['frames'] < frames:
                raise ValueError('В исходном видео меньше кадров, чем выбрано для контекста.')
            count = min(frames, meta['frames'])
            if preserve_full:
                from studio.take_edit import full_reference_frames
                count, _ = full_reference_frames(meta['frames'], frames, side)
            elif not exact_context:
                # Ordinary references need not match the generated clip's
                # duration. Preserve all available frames up to the limit;
                # pad the final frame to the H3 temporal grid instead of
                # silently throwing away the last part of a short reference.
                pass
            else:
                count = 17 * ((count - 5) // 17) + 5
            if count < 5:
                raise ValueError('Видеореференс должен содержать хотя бы 5 кадров.')
            start = meta['frames'] - count if side == 'tail' else 0
            raw = run_media(['ffmpeg.exe', '-v', 'error', '-i', cache / 'source.mp4', '-vf',
                f'trim=start_frame={start}:end_frame={start+count}', '-frames:v', count, '-f', 'rawvideo', '-pix_fmt', 'rgb24', 'pipe:1'], root=ROOT)
            images = torch.from_numpy(np.frombuffer(raw, np.uint8).reshape(count, height, width, 3).copy()).float().div_(255)
            with wave.open(str(cache / 'source.wav'), 'rb') as audio:
                audio.setpos(start * 2000)
                pcm = audio.readframes(count * 2000)
            waveform = torch.from_numpy(np.frombuffer(pcm, '<i2').reshape(-1, 2).copy()).float().div_(32768).T.unsqueeze(0)
            padded = frames if preserve_full else min(frames, 5 + 17 * ((max(0, count - 5) + 16) // 17)) if not exact_context else count
            if count < padded:
                # H3 otherwise silently floors reference frames to 17k+5. Pad
                # only the boundary, keeping every original frame in order.
                images = torch.cat((images, images[-1:].repeat(padded-count, 1, 1, 1)))
                waveform = torch.nn.functional.pad(waveform, (0, (padded-count)*2000))
        else:
            raw = run_media(['ffmpeg.exe', '-v', 'error', '-i', path, '-t', frames / 24, '-vn', '-f', 'f32le', '-ar', 48000, '-ac', 2, 'pipe:1'], root=ROOT)
            waveform = torch.from_numpy(np.frombuffer(raw, '<f4').reshape(-1, 2).copy()).T.unsqueeze(0)
            images = torch.zeros((1, height, width, 3))
        endpoint = images[-1:] if side == 'head' else images[:1]
        return images, {'waveform': waveform, 'sample_rate': 48000}, endpoint


NODE_CLASS_MAPPINGS = {'StudioReferenceMedia': StudioReferenceMedia}


class StudioSourceContext:
    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {'conditioning': ('CONDITIONING',), 'latent': ('LATENT',), 'vae': ('VAE',),
            'audio_vae': ('VAE',), 'images': ('IMAGE',), 'audio': ('AUDIO',), 'side': (['intro', 'outro'],),
            'context_frames': ('INT', {'min': 5, 'max': 56})}}
    RETURN_TYPES = ('CONDITIONING', 'LATENT', 'INT')
    FUNCTION = 'apply'
    CATEGORY = 'MiniMax Studio'

    def apply(self, conditioning, latent, vae, audio_vae, images, audio, side, context_frames):
        from .context.masked_context import (_require_h3_mask_support,
            _validate_target_streams, _existing_mask_streams)
        if len(images) != context_frames or context_frames not in (5, 22, 39, 56):
            raise ValueError('Source context must have the exact selected H3 frame count')
        _require_h3_mask_support()
        video, sound, total_frames = _validate_target_streams(latent)
        prefix = vae.encode(images)
        waveform = audio['waveform']
        rate = int(getattr(audio_vae, 'audio_sample_rate', 32000))
        if audio['sample_rate'] != rate:
            import torchaudio
            waveform = torchaudio.functional.resample(waveform, audio['sample_rate'], rate)
        audio_prefix = audio_vae.encode(waveform[:1].movedim(1, -1))
        audio_steps = int(audio_prefix.shape[-1])
        if not 0 < audio_steps <= round(context_frames * 40 / 24):
            raise ValueError('Unexpected source audio encoding budget')
        count = prefix.shape[2]
        if count >= video.shape[2] or (total_frames - context_frames) % 17:
            raise ValueError('Source suffix is not aligned to H3 temporal phase')
        video, sound = video.clone(), sound.clone()
        video_slice = slice(-count, None) if side == 'intro' else slice(0, count)
        audio_slice = slice(-audio_steps, None) if side == 'intro' else slice(0, audio_steps)
        video[:, :, video_slice] = prefix.to(video)
        sound[..., audio_slice] = audio_prefix.to(sound)
        video_mask, audio_mask = _existing_mask_streams(latent, video, sound)
        video_mask[:, :, video_slice] = 0
        audio_mask[..., audio_slice] = 0
        import comfy.nested_tensor
        target = {**latent, 'samples': comfy.nested_tensor.NestedTensor((video, sound)),
                  'noise_mask': comfy.nested_tensor.NestedTensor((video_mask, audio_mask))}
        # The target suffix owns these pixels now; retain the text/vision embedding.
        result = []
        for embedding, extra in conditioning:
            metadata = dict(extra)
            metadata['minimax_keyframes'] = [g for g in extra.get('minimax_keyframes', [])
                if ((float(g.get('resolved_frame_index', g.get('frame_index', 0))) < total_frames-context_frames)
                    if side == 'intro' else (float(g.get('resolved_frame_index', g.get('frame_index', 0))) >= context_frames))]
            result.append([embedding, metadata])
        return result, target, context_frames


NODE_CLASS_MAPPINGS['StudioSourceContext'] = StudioSourceContext


class StudioEditBoundaryContext:
    """Freeze both source context runs in the target, generating only the middle."""
    @classmethod
    def INPUT_TYPES(cls):
        return {'required':{'conditioning':('CONDITIONING',),'latent':('LATENT',),'vae':('VAE',),
                'audio_vae':('VAE',),'head_images':('IMAGE',),'head_audio':('AUDIO',),
                'tail_images':('IMAGE',),'tail_audio':('AUDIO',),
                'context_frames':('INT',{'default':22,'min':22,'max':22})}}
    RETURN_TYPES = ('CONDITIONING','LATENT','INT')
    FUNCTION = 'apply'
    CATEGORY = 'MiniMax Studio'

    def apply(self,conditioning,latent,vae,audio_vae,head_images,head_audio,tail_images,tail_audio,context_frames=22):
        if context_frames != 22:raise ValueError('Edit boundary contexts require native 22-frame runs')
        from .context.masked_context import _validate_target_streams
        video,sound,total_frames = _validate_target_streams(latent)
        if total_frames <= 2*context_frames or video.shape[2] <= 14 or sound.shape[-1] <= 74:
            raise ValueError('Two source contexts overlap; target needs a generated middle')
        worker = StudioSourceContext()
        conditioned,target,_ = worker.apply(conditioning,latent,vae,audio_vae,head_images,head_audio,'outro',context_frames)
        conditioned,target,_ = worker.apply(conditioned,target,vae,audio_vae,tail_images,tail_audio,'intro',context_frames)
        # SaveTake crops both runs according to immutable edit_boundary metadata.
        return conditioned,target,0


NODE_CLASS_MAPPINGS['StudioEditBoundaryContext'] = StudioEditBoundaryContext
