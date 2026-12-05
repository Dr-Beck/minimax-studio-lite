"""Direct immutable PCM output: no video decoding, muxing or second extraction."""
import os
import math
import wave
import numpy as np
from pathlib import Path
from studio.storage import Store, atomic_json, identifier, read_json

ROOT = Path(__file__).resolve().parents[3]


def align_decoder_tail(data, samples, sample_rate):
    """H3 audio tokens have a 25 ms grid; preserve the start and align only its tail."""
    if abs(data.shape[-1] - samples) > math.ceil(sample_rate / 40):
        raise ValueError('Decoded audio duration differs by more than one H3 audio token')
    if data.shape[-1] >= samples:
        return data[..., :samples]
    return np.pad(data, ((0, 0), (0, samples-data.shape[-1])))


class StudioSaveAudio:
    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {'audio': ('AUDIO',), 'project_id': ('STRING',), 'take_id': ('STRING',)}}
    RETURN_TYPES = ('STRING',)
    FUNCTION = 'save'
    OUTPUT_NODE = True
    CATEGORY = 'MiniMax Studio'

    def save(self, audio, project_id, take_id):
        folder = Store(ROOT).project_dir(project_id) / 'takes' / identifier(take_id)
        spec = read_json(folder / 'request.json').get('config', {}).get('render_spec', {})
        if spec.get('output_kind') != 'audio' or (folder / 'complete.json').exists():
            raise ValueError('Audio output requires a new immutable audio request')
        sr = int(audio['sample_rate'])
        samples = round(spec['timing']['delivered_seconds'] * sr)
        data = audio['waveform'][0].detach().float().cpu().numpy()
        if sr <= 0 or samples <= 0 or data.ndim != 2 or data.shape[0] not in (1, 2) or not np.isfinite(data).all():
            raise ValueError('Decoded audio does not match requested duration or format')
        decoder_samples = data.shape[-1]
        data = align_decoder_tail(data, samples, sr)
        partial = folder / 'audio.partial.wav'
        with wave.open(str(partial), 'wb') as out:
            out.setnchannels(data.shape[0]); out.setsampwidth(2); out.setframerate(sr)
            out.writeframes((np.clip(data.T, -1, 1) * 32767).astype('<i2').tobytes())
        os.replace(partial, folder / 'audio.wav')
        meta = {'output_kind': 'audio', 'audio': 'audio.wav', 'sample_rate': sr, 'samples': samples,
                'channels': data.shape[0], 'duration': samples / sr, 'frames': spec['timing']['sampled_frames'],
                'decoder_samples': decoder_samples, 'tail_adjustment_samples': samples-decoder_samples}
        atomic_json(folder / 'complete.json', meta)
        return {'ui': {'text': ['Audio saved']}, 'result': (str(folder / 'audio.wav'),)}

NODE_CLASS_MAPPINGS = {'StudioSaveAudio': StudioSaveAudio}
