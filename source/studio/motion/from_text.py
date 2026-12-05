"""Run fresh text-to-motion inference in the independent Kimodo installation.

The caller owns the destination and the background job. Input segments are
passed verbatim: translation, if desired, belongs to the caller and must be
visible to the user. Kimodo's temporal multi-prompt generation blends them.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess


def available_gpu(gpu_index=None):
    """Prefer an idle GPU with free memory, or honor the selected index."""
    command = ['nvidia-smi', '--query-gpu=index,uuid,name,memory.free,utilization.gpu',
               '--format=csv,noheader,nounits']
    result = subprocess.run(command, capture_output=True, text=True, check=True, timeout=10,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    choices = []
    for line in result.stdout.splitlines():
        index, uuid, name, free, utilization = [item.strip() for item in line.split(',', 4)]
        choices.append({'index': int(index), 'uuid': uuid, 'name': name,
                        'free_mib': int(free), 'utilization': int(utilization)})
    if not choices:
        raise RuntimeError('Не найдена доступная NVIDIA GPU.')
    if gpu_index is not None:
        return next((gpu for gpu in choices if gpu['index'] == gpu_index), None) or _missing_gpu(gpu_index)
    return max(choices, key=lambda gpu: (gpu['utilization'] <= 10, gpu['free_mib'], -gpu['utilization']))


def _missing_gpu(index):
    raise ValueError(f'GPU {index} не найдена.')


def validate_segments(segments):
    """Validate a complete timeline; the upstream limit applies per request."""
    if not isinstance(segments, list) or not segments:
        raise ValueError('Добавьте хотя бы один сегмент движения.')
    for segment in segments:
        if not isinstance(segment, dict) or set(segment) != {'text', 'duration'}:
            raise ValueError('Для каждого сегмента укажите text и duration.')
        text, duration = segment['text'], segment['duration']
        if not isinstance(text, str) or len(text) > 2000 or not any(c.isalnum() for c in text):
            raise ValueError('Текст сегмента должен содержать буквы или цифры (до 2000 знаков).')
        if any(ord(c) < 32 and c not in '\n\t\r' for c in text):
            raise ValueError('Текст содержит неподдерживаемые управляющие символы.')
        if isinstance(duration, bool) or not isinstance(duration, (int, float)) or not math.isfinite(duration) or not .2 <= duration <= 10:
            raise ValueError('Длительность сегмента должна быть от 0,2 до 10 секунд.')
    if sum(row['duration'] for row in segments) > 80 + 1e-6:
        raise ValueError('Длительность дорожки должна быть не больше 80 секунд.')
    return segments


def prepare_text(text, duration=6.5):
    """Expand only the fully recognized Russian walk-turn-sit instruction.

    The original always remains visible. Other text is passed to Kimodo as one
    unchanged segment, not forced through a partial, lossy interpretation.
    """
    if not isinstance(text, str) or not text.strip():
        raise ValueError('Введите описание движения.')
    if isinstance(duration, bool) or not isinstance(duration, (int, float)) or not math.isfinite(duration) or duration <= 0:
        raise ValueError('Укажите положительную длительность движения.')
    numbers = {'один': 1, 'одна': 1, 'два': 2, 'две': 2, 'три': 3, 'четыре': 4,
               'пять': 5, 'шесть': 6, 'семь': 7, 'восемь': 8, 'девять': 9, 'десять': 10}
    words = r'(?:один|одна|два|две|три|четыре|пять|шесть|семь|восемь|девять|десять|\d+)'
    match = re.fullmatch(
        r'\s*(?:(?:человек|женщина|мужчина|героиня|герой|она|он)\s+)?'
        r'(?:прошла|прошел|прошёл|проходит|пройти|сделала|сделал|делает|сделать)\s+'
        r'(' + words + r')\s+шаг(?:а|ов)?(?:\s+впер[её]д)?\s*[,;]?\s*'
        r'(?:затем\s+|потом\s+|и\s+)?(?:развернулась|развернулся|разворачивается|развернуться)\s*[,;]?\s*'
        r'(?:затем\s+|потом\s+|и\s+)?(?:села|сел|садится|сесть)\s+на\s+стул\s*[.!]?\s*',
        text.lower(),
    )
    number = None if match is None else match.group(1)
    count = None if number is None else (int(number) if number.isdecimal() else numbers[number])
    # Spell out known counts in the model prompt, but do not reinterpret larger
    # numbers or other descriptions; Kimodo receives the original in that case.
    english = {1: 'one', 2: 'two', 3: 'three', 4: 'four', 5: 'five', 6: 'six',
               7: 'seven', 8: 'eight', 9: 'nine', 10: 'ten'}
    if count in english:
        weights = [1.5 * count / 3, 2.0, 3.0]
        scale = duration / sum(weights)
        lengths = [weights[0] * scale, weights[1] * scale]
        lengths.append(duration - sum(lengths))
        if any(length < .2 for length in lengths):
            return {'source_text': text, 'duration': duration, 'recognized': False,
                    'segments': [{'text': text, 'duration': duration}],
                    'notice': 'Для выбранной длительности отдельные действия слишком короткие; исходное описание передаётся целиком.'}
        segments = [
            {'text': f'A person walks forward, taking exactly {english[count]} {"step" if count == 1 else "steps"}.', 'duration': lengths[0]},
            {'text': 'The person turns around 180 degrees in place.', 'duration': lengths[1]},
            {'text': 'The person sits down on a chair and remains seated.', 'duration': lengths[2]},
        ]
        return {'source_text': text, 'duration': duration, 'recognized': True, 'segments': segments,
                'notice': 'Предложены три редактируемых сегмента; проверьте смысл и длительности.'}
    return {'source_text': text, 'duration': duration, 'recognized': False,
            'segments': [{'text': text, 'duration': duration}],
            'notice': 'Описание передаётся модели целиком без автоматического разбиения.'}


def step_quality(motion_path, segments):
    """Estimate foot swing peaks inside explicitly numbered walk segments.

    This is a review aid, not proof of foot contact or exact semantic steps.
    A swing already underway at a segment boundary may be missed or counted in
    an adjacent segment, and shuffling steps may not lift high enough to count.
    """
    import numpy as np

    words = {'один': 1, 'одна': 1, 'два': 2, 'две': 2, 'три': 3, 'четыре': 4,
             'пять': 5, 'шесть': 6, 'семь': 7, 'восемь': 8, 'девять': 9, 'десять': 10,
             'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5,
             'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10}
    with np.load(motion_path, allow_pickle=False) as data:
        joints = data['posed_joints']
        names = list(data['joint_names'])
        fps = float(data['fps'])
        feet = [joints[:, names.index(name), 1] for name in ('LeftFoot', 'RightFoot')]
        rows = []
        start = 0
        for segment_index, segment in enumerate(segments):
            end = min(len(joints), start + int(segment['duration'] * fps))
            match = re.search(r'\b(\d+|' + '|'.join(words) + r')\s+(?:шаг\w*|steps?)\b', segment['text'].lower())
            if match:
                token = match.group(1)
                requested = int(token) if token.isdecimal() else words[token]
                scan_end = end
                turn_frame = None
                own_turn = re.search(r'развор|разверн|поверн|turn', segment['text'].lower())
                following_turn = (segment_index + 1 < len(segments) and
                                  re.search(r'развор|разверн|поверн|turn', segments[segment_index + 1]['text'].lower()))
                if (own_turn or following_turn) and 'global_root_heading' in data:
                    heading = data['global_root_heading']
                    angle = np.unwrap(np.arctan2(heading[:, 1], heading[:, 0]))
                    scan_end = end if own_turn else min(len(joints), end + int(segments[segment_index + 1]['duration'] * fps))
                    turn_frame = next((i for i in range(start + 1, scan_end)
                                       if abs(angle[i] - angle[start]) >= np.deg2rad(30)), None)
                    if turn_frame is not None:
                        scan_end = turn_frame
                peaks = []
                for side, values in zip(('left', 'right'), feet):
                    floor = float(np.percentile(values, 5))
                    last = -fps
                    for frame in range(max(start + 1, 1), min(scan_end, len(values) - 1)):
                        if (values[frame] > values[frame - 1] and values[frame] >= values[frame + 1]
                                and values[frame] - floor >= .05
                                and values[frame] - min(values[max(start, frame - int(fps / 3)):frame]) >= .02
                                and frame - last >= fps * .25):
                            peaks.append({'foot': side, 'time': round(frame / fps, 3)})
                            last = frame
                peaks.sort(key=lambda point: point['time'])
                rows.append({'segment': segment_index, 'text': segment['text'], 'requested': requested,
                             'estimated_swings': len(peaks), 'peaks': peaks,
                             'turn_onset_seconds': None if turn_frame is None else round(turn_frame / fps, 3),
                             'matches_estimate': len(peaks) == requested})
            start = end
    return {'method': 'foot_height_peaks_estimate', 'segments': rows,
            'notice': 'Приблизительный счёт подъёмов стоп: проверьте шаги и опоры на видео.'}


def generate(segments, output_dir, *, kimodo_root=None, seed=73, steps=50, gpu_index=None, cancelled=None, source_text=None, independent_beats=False):
    """Generate one new NPZ; never reuse or overwrite an earlier result."""
    root_value = kimodo_root or os.environ.get('KIMODO_ROOT')
    if not root_value:
        raise ValueError('Укажите путь установки Kimodo через kimodo_root или KIMODO_ROOT.')
    root = Path(root_value).resolve()
    python = root / 'env' / 'Scripts' / 'python.exe'
    source = root / 'agent-mcp' / 'src'
    if not python.is_file() or not (source / 'kimodo_mcp' / 'worker.py').is_file():
        raise FileNotFoundError('Не найдена независимая установка Kimodo: ' + str(root))
    preparation = None
    if not independent_beats and isinstance(segments, list) and len(segments) == 1 and isinstance(segments[0], dict) and set(segments[0]) == {'text', 'duration'}:
        preparation = prepare_text(segments[0]['text'], segments[0]['duration'])
        source_text = source_text if source_text is not None else preparation['source_text']
        segments = preparation['segments']
    validate_segments(segments)
    # The legacy adapter has an eight-item limit per call. Longer manual
    # timelines use the same independent-beat worker rather than being blocked.
    independent_beats = independent_beats or len(segments) > 8
    if cancelled and cancelled():
        raise InterruptedError('Генерация движения отменена.')
    gpu = available_gpu(gpu_index)
    output = Path(output_dir).resolve()
    output.mkdir(parents=True, exist_ok=False)
    request = {'model': 'kimodo-soma-rp-v1.2', 'segments': segments, 'seed': seed,
               'steps': steps, 'samples': 1, 'transition_frames': 5,
               'postprocess': True, 'formats': ['npz']}
    (output / 'request.json').write_text(json.dumps(request, ensure_ascii=False, indent=2), encoding='utf-8')
    cache = root / 'models'
    quant = cache / 'models--unsloth--llama-3-8b-Instruct-bnb-4bit'
    revision = (quant / 'refs' / 'main').read_text(encoding='utf-8').strip()
    env = os.environ.copy()
    env.update(PYTHONPATH=os.pathsep.join([str(source), str(root / 'source')]),
               PYTHONUTF8='1', PYTHONIOENCODING='utf-8', PYTHONUNBUFFERED='1',
               CUDA_VISIBLE_DEVICES=str(gpu['index']), KIMODO_DEVICE='cuda:0',
               HF_HUB_CACHE=str(cache), HUGGINGFACE_CACHE_DIR=str(cache),
               HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', TEXT_ENCODER_MODE='local',
               LOCAL_CACHE='true', KIMODO_4BIT_BASE=str(quant / 'snapshots' / revision),
               kimodo_EMBED_CACHE_DIR=str(output / 'embeddings'), KIMODO_DATA_DIR=str(output.parent))
    command = ([str(python), '-B', str(Path(__file__).with_name('story_worker.py')), str(output / 'request.json'), str(output)]
               if independent_beats else [str(python), '-B', '-m', 'kimodo_mcp.worker', '--request', str(output / 'request.json'), '--output', str(output)])
    try:
      with (output / 'worker.log').open('wb') as log:
        process = subprocess.Popen(command, cwd=str(output), env=env, stdin=subprocess.DEVNULL,
                                   stdout=log, stderr=log,
                                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        try:
            while process.poll() is None:
                if cancelled and cancelled():
                    raise InterruptedError('Генерация движения отменена.')
                try:
                    process.wait(timeout=.25)
                except subprocess.TimeoutExpired:
                    pass
            if process.returncode:
                raise RuntimeError(f'Kimodo завершился с кодом {process.returncode}; журнал: {output / "worker.log"}')
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
    finally:
        shutil.rmtree(output / 'embeddings', ignore_errors=True)
    motion = output / 'motion_00.npz'
    manifest = output / 'manifest.json'
    if not motion.is_file() or not manifest.is_file():
        raise RuntimeError('Kimodo не создал результат и манифест.')
    manifest_data = json.loads(manifest.read_text(encoding='utf-8'))
    manifest_data['studio_motion'] = {'source_text': source_text, 'segments': segments, 'independent_beats': independent_beats,
                                      'automatic_preparation': bool(preparation and preparation['recognized'])}
    manifest.write_text(json.dumps(manifest_data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    quality = step_quality(motion, segments)
    from .step_adjust import shorten_numbered_walk
    adjustment = shorten_numbered_walk(motion, segments, quality)
    if adjustment and not adjustment['needs_review']:
        motion = Path(adjustment['motion_path'])
    elif adjustment:
        adjustment['notice'] += ' Обнаружено скольжение: выбран исходник, исправленный вариант сохранён для просмотра.'
    quality_path = output / 'step-quality.json'
    quality_path.write_text(json.dumps({'before_adjustment': quality, 'adjustment': adjustment}, ensure_ascii=False, indent=2), encoding='utf-8')
    return {'motion_path': str(motion), 'manifest_path': str(manifest), 'segments': segments,
            'gpu': gpu, 'source_text': source_text, 'preparation': preparation, 'step_quality': quality,
            'step_adjustment': adjustment, 'step_quality_path': str(quality_path)}
