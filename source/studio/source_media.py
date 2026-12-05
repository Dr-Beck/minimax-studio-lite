"""CPU media preparation and source-preserving 24fps composites."""
from pathlib import Path
import json
import wave
import hashlib
import array
import math

from .media_inputs import run_media, probe, check_media_cancel
from .storage import Store, StudioError, atomic_json, contained, identifier, read_json


def source_audio_filter(info, samples):
    """Keep source audio PTS relative to the source video, including initial silence."""
    video = next(s for s in info['streams'] if s.get('codec_type') == 'video' and not s.get('disposition', {}).get('attached_pic'))
    try:
        video_start = float(video.get('start_time') or 0)
        format_start = float(info.get('format', {}).get('start_time') or 0)
        offset = video_start - format_start
        if not math.isfinite(offset): raise ValueError()
    except (TypeError, ValueError):
        raise StudioError('Не удалось проверить время начала исходного видео.') from None
    return (f'asetpts=PTS-({offset:.9f})/TB,aresample=48000:async=1:first_pts=0,'
            f'aformat=channel_layouts=stereo,apad=whole_len={samples},atrim=end_sample={samples},asetpts=PTS-STARTPTS')


def _prepare_source_uncached(root, project_id, asset_id, width, height, *, cancelled=None, fit="cover"):
    check_media_cancel(cancelled)
    folder = Store(root).project_dir(project_id) / 'assets'
    asset = read_json(folder / (identifier(asset_id) + '.json'))
    if not asset or asset.get('kind') != 'video':
        raise StudioError('Не найден исходный видеофайл.')
    from .media_inputs import asset_path
    source = asset_path(Store(root), project_id, asset)
    if fit not in ('cover','contain'):raise StudioError('Неизвестный способ подготовки видео.')
    cache = folder / (f'{asset_id}-{width}x{height}-24-avsync2'+('-contain' if fit=='contain' else ''))
    cache.mkdir(exist_ok=True)
    receipt = cache / 'ready.json'
    if receipt.is_file():
        return cache, read_json(receipt)
    video = cache / 'source.mp4'
    geometry=(f'scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2' if fit=='contain' else f'scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}')
    run_media(['ffmpeg.exe', '-y', '-v', 'error', '-i', source, '-map', '0:v:0', '-an',
        '-vf', f'setpts=PTS-STARTPTS,fps=24,{geometry},setsar=1',
        '-c:v', 'libx264', '-preset', 'fast', '-crf', '16', '-pix_fmt', 'yuv420p', video], root=root, timeout=1800, cancelled=cancelled)
    info = probe(video, cancelled=cancelled)
    frames = int(next(s for s in info['streams'] if s['codec_type'] == 'video')['nb_frames'])
    if frames < 5:
        raise StudioError('Исходное видео должно содержать хотя бы 5 кадров.')
    samples = frames * 2000
    input_args = ['-i', source, '-map', '0:a:0'] if asset.get('has_audio') else ['-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo']
    source_info = probe(source, cancelled=cancelled)
    run_media(['ffmpeg.exe', '-y', '-v', 'error', *input_args, '-vn', '-af',
        source_audio_filter(source_info, samples),
        '-c:a', 'pcm_s16le', cache / 'source.wav'], root=root, timeout=1800, cancelled=cancelled)
    meta = {'frames': frames, 'width': width, 'height': height, 'fps': 24, 'duration': frames / 24,
            'source_asset_id': asset_id, 'source_sha256': asset.get('sha256'), 'geometry': 'contain' if fit=='contain' else 'center-cover', 'full_source_preserved': True}
    check_media_cancel(cancelled)
    atomic_json(receipt, meta)
    return cache, meta


def prepared_source(root, project_id, asset_id, width, height, *, cancelled=None, fit="cover"):
    from .prepared_cache import prepared_source_cached
    return prepared_source_cached(root, project_id, asset_id, width, height, cancelled=cancelled, fit=fit)


def overlap_expression(side, count):
    span = min(8, count)
    if span < 2 or side not in ('intro', 'outro'):
        raise StudioError('Некорректный контекст склейки.')
    return (f'max(0,min(1,(T*24-({count}-{span}))/({span}-1)))'
            if side == 'outro' else f'max(0,1-T*24/({span}-1))')


def compare_source_audio(root, source_wav, output, offset, *, stream_index=0, cancelled=None):
    """Compare decoded AAC with normalized source near both boundaries and middle."""
    from .media_inputs import MediaCancelled
    windows = []
    try:
        with wave.open(str(source_wav), 'rb') as source:
            total = source.getnframes()
            count = min(12000, total)
            for position in sorted({0, max(0, (total-count)//2), max(0, total-count)}):
                check_media_cancel(cancelled)
                source.setpos(position)
                expected = array.array('h', source.readframes(count))
                raw = run_media(['ffmpeg.exe', '-v', 'error', '-ss', f'{offset + position/48000:.9f}', '-i', output,
                    '-t', f'{count/48000:.9f}', '-map', f'0:a:{stream_index}', '-vn', '-ac', '2', '-ar', '48000', '-f', 's16le', 'pipe:1'],
                    root=root, timeout=1800, cancelled=cancelled)
                actual = array.array('h', raw)
                if len(actual) != len(expected):
                    return {'status': 'uncertain', 'reason': 'Длина декодированного аудио не совпала с исходным участком.'}
                error = sum(abs(a-b) for a,b in zip(expected, actual)) / max(1, len(expected))
                signal = sum(abs(a) for a in expected) / max(1, len(expected))
                windows.append({'source_sample': position, 'samples': count,
                                'mean_absolute_error': round(error, 3), 'mean_signal': round(signal, 3)})
        return {'status': 'verified' if all(row['mean_absolute_error'] <= max(100, row['mean_signal']*.35) for row in windows) else 'uncertain',
                'windows': windows, 'method': 'decoded_aac_vs_normalized_pcm'}
    except MediaCancelled:
        raise
    except Exception as exc:
        return {'status': 'skipped', 'reason': str(exc)[:300]}


def compose_source(root, project_id, take_id, spec, *, cancelled=None):
    check_media_cancel(cancelled)
    folder = Store(root).project_dir(project_id) / 'takes' / identifier(take_id)
    source = spec['input_contract']['source_video']
    cache, meta = prepared_source(root, project_id, source['id'], spec['width'], spec['height'], cancelled=cancelled)
    generated = read_json(folder / 'complete.json')
    source_video = cache / 'source.mp4'
    overlap = read_json(folder / 'source-overlap.json')
    if overlap:
        count = spec['timing']['context_frames']
        expected = {'frames': count, 'width': spec['width'], 'height': spec['height'], 'side': spec['generation_mode'],
                    'sampled_frames': spec['timing']['sampled_frames'], 'source_asset_id': source['id'], 'policy': 'same-frame-codec-overlap-v1'}
        raw = folder / 'source-overlap.rgb'
        if overlap != expected or raw.stat().st_size != count * spec['width'] * spec['height'] * 3:
            raise StudioError('Контекст сглаживания не совпал с исходным заданием.')
        expression = overlap_expression(spec['generation_mode'], count)
        # Blend only corresponding frames of the SAME source interval. This
        # reconciles VAE reconstruction, never dissolves across different times.
        boundary = meta['frames'] - count
        if spec['generation_mode'] == 'outro':
            filters = f'[0:v]split[whole][part];[whole]trim=end_frame={boundary},setpts=PTS-STARTPTS[rest];[part]trim=start_frame={boundary},setpts=PTS-STARTPTS[context];[context][1:v]blend=all_expr=\'A*(1-({expression}))+B*({expression})\'[matched];[rest][matched]concat=n=2:v=1:a=0[out]'
        else:
            filters = f'[0:v]split[whole][part];[whole]trim=start_frame={count},setpts=PTS-STARTPTS[rest];[part]trim=end_frame={count},setpts=PTS-STARTPTS[context];[context][1:v]blend=all_expr=\'A*(1-({expression}))+B*({expression})\'[matched];[matched][rest]concat=n=2:v=1:a=0[out]'
        if meta['frames'] == count:
            # A short source has no remainder; do not create an empty concat leg.
            # Keep the same bounded ramp even when the whole source is context.
            # The longer context is conditioning, not permission to alter all of it.
            filters = f'[0:v][1:v]blend=all_expr=\'A*(1-({expression}))+B*({expression})\'[out]'
        source_video = folder / 'source-matched.mp4'
        run_media(['ffmpeg.exe', '-y', '-v', 'error', '-i', cache / 'source.mp4', '-f', 'rawvideo', '-pixel_format', 'rgb24',
            '-video_size', f'{spec["width"]}x{spec["height"]}', '-framerate', 24, '-i', raw,
            '-filter_complex', filters, '-map', '[out]', '-an', '-c:v', 'libx264', '-preset', 'fast', '-crf', '16',
            '-pix_fmt', 'yuv420p', source_video], root=root, timeout=1800, cancelled=cancelled)
    generated_samples = generated['frames'] * 2000
    run_media(['ffmpeg.exe', '-y', '-v', 'error', '-i', folder / 'audio.wav', '-af',
        f'aresample=48000,aformat=channel_layouts=stereo,apad=whole_len={generated_samples},atrim=end_sample={generated_samples}',
        '-c:a', 'pcm_s16le', folder / 'generated-48k.wav'], root=root, cancelled=cancelled)
    generated_video = folder / 'video.mp4'
    color_result = None
    if 'bookend_auto_color' in spec:
        from .color_match import match_color
        from .media_inputs import asset_path
        original = asset_path(Store(root), project_id, source)
        # Seeking beyond the last frame gives no image even though container
        # duration still extends to its end; stay within the source timeline.
        end = max(0, min(float(source['duration']), meta['duration']) - 1/24)
        start = max(0, end - .5) if spec['generation_mode'] == 'outro' else 0
        selection = {'start': start, 'duration': min(.5, end - start)}
        color_result, color_filter = match_color(Store(root), folder, original, generated_video,
            {'source': source, 'selection': selection, 'auto_color': spec['bookend_auto_color']}, cancelled=cancelled)
        if color_filter:
            generated_video = folder / 'bookend-color.mp4'
            run_media(['ffmpeg.exe', '-y', '-v', 'error', '-i', folder / 'video.mp4', '-vf', color_filter,
                       '-an', '-c:v', 'libx264', '-preset', 'fast', '-crf', '16', '-pix_fmt', 'yuv420p', generated_video],
                      root=root, timeout=1800, cancelled=cancelled)
    pieces = [(source_video, cache / 'source.wav', meta['frames']),
              (generated_video, folder / 'generated-48k.wav', generated['frames'])]
    if spec['generation_mode'] == 'intro':
        pieces.reverse()
    args, filters = [], []
    for i, (video, audio, frames) in enumerate(pieces):
        args += ['-i', video, '-i', audio]
        filters += [f'[{i*2}:v]setpts=PTS-STARTPTS,setsar=1[v{i}]', f'[{i*2+1}:a]asetpts=PTS-STARTPTS[a{i}]']
    filters += ['[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]']
    # Preserve every source audio stream as its own output stream. Each uses
    # the generated part's audio outside the source interval.
    from .media_inputs import asset_path
    source_path = asset_path(Store(root), project_id, source)
    source_info = probe(source_path, cancelled=cancelled)
    source_streams = [s for s in source_info['streams'] if s.get('codec_type') == 'audio']
    extra_audio = []
    for index in range(1, len(source_streams)):
        audio = folder / f'source-audio-{index}.wav'
        run_media(['ffmpeg.exe', '-y', '-v', 'error', '-i', source_path, '-map', f'0:a:{index}', '-vn', '-af',
            source_audio_filter(source_info, meta['frames']*2000),
            '-c:a', 'pcm_s16le', audio], root=root, timeout=1800, cancelled=cancelled)
        extra_audio.append(audio)
        # Two extra inputs allow independent timestamps and concat for each track.
        base = len(args) // 2
        args += ['-i', audio, '-i', folder / 'generated-48k.wav']
        filters += [f'[{base}:a]asetpts=PTS-STARTPTS[extra{index}s]', f'[{base+1}:a]asetpts=PTS-STARTPTS[extra{index}g]',
                    (f'[extra{index}s][extra{index}g]' if spec['generation_mode']=='outro' else f'[extra{index}g][extra{index}s]') + f'concat=n=2:v=0:a=1[extra{index}]']
    graph = ';'.join(filters)
    mappings = ['-map', '[v]', '-map', '[a]'] + [item for index in range(1, len(source_streams)) for item in ('-map', f'[extra{index}]')]
    run_media(['ffmpeg.exe', '-y', '-v', 'error', *args, '-filter_complex', graph, *mappings,
        '-c:v', 'libx264', '-preset', 'fast', '-crf', '18', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '192k',
        '-movflags', '+faststart', folder / 'composite.mp4'], root=root, timeout=1800, cancelled=cancelled)
    # PCM is concatenated directly, without AAC round-trip.
    with wave.open(str(folder / 'composite.wav'), 'wb') as output:
        output.setnchannels(2); output.setsampwidth(2); output.setframerate(48000)
        for _, audio, _ in pieces:
            with wave.open(str(audio), 'rb') as input_audio:
                if (input_audio.getnchannels(), input_audio.getsampwidth(), input_audio.getframerate()) != (2, 2, 48000):
                    raise StudioError('Формат PCM сцены не совпал с исходником.')
                while block := input_audio.readframes(65536):
                    check_media_cancel(cancelled)
                    output.writeframes(block)
    # Prove the complete normalized source PCM survived at the expected offset.
    with wave.open(str(cache / 'source.wav'), 'rb') as original, wave.open(str(folder / 'composite.wav'), 'rb') as assembled:
        assembled.setpos(0 if spec['generation_mode'] == 'outro' else generated['frames'] * 2000)
        source_hash, assembled_hash = hashlib.sha256(), hashlib.sha256()
        while block := original.readframes(65536):
            check_media_cancel(cancelled)
            source_hash.update(block)
            assembled_hash.update(assembled.readframes(len(block) // 4))
        if source_hash.digest() != assembled_hash.digest():
            raise StudioError('Исходный звук не совпал при сборке; результат сохранён для повторной сборки.')
    run_media(['ffmpeg.exe', '-v', 'error', '-i', folder / 'composite.mp4', '-f', 'null', '-'], root=root, timeout=1800, cancelled=cancelled)
    total = sum(p[2] for p in pieces)
    actual = probe(folder / 'composite.mp4', cancelled=cancelled)
    actual_frames = int(next(s for s in actual['streams'] if s['codec_type'] == 'video')['nb_frames'])
    if actual_frames != total:
        raise StudioError('Склейка не прошла проверку количества кадров.')
    receipt = {**meta, 'frames': total, 'duration': total / 24, 'seam_frame': pieces[0][2],
        'generation_mode': spec['generation_mode'], 'generated_frames': generated['frames'], 'full_decode': True,
        'source_frames': meta['frames'], 'video': 'composite.mp4', 'audio': 'composite.wav',
        'boundary_reconstruction_frames': min(8, spec['timing']['context_frames']) if overlap else 0,
        'boundary_policy': 'same-frame-codec-overlap-v1' if overlap else 'hard-splice', 'source_file_unchanged': True}
    if color_result is not None:
        receipt['color_match'] = color_result
    offset = 0 if spec['generation_mode'] == 'outro' else generated['frames']/24
    comparisons = [compare_source_audio(root, audio, folder / 'composite.mp4', offset, stream_index=index, cancelled=cancelled)
                   for index, audio in enumerate([cache / 'source.wav', *extra_audio])]
    receipt['source_audio'] = {'policy': 'source_pcm_48khz_stereo_then_aac', 'source_stream_count': len(source_streams),
        'normalized_pcm_sha256': source_hash.hexdigest(), 'normalized_pcm_verified': True,
        'output_codec': 'aac', 'output_pcm_comparison': comparisons[0], 'output_pcm_comparisons': comparisons}
    check_media_cancel(cancelled)
    atomic_json(folder / 'composite.json', receipt)
    return receipt
