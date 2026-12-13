"""Prepare local visual and audio evidence for a take, without judging its content."""
import argparse
import array
import json
import math
import os
import re
import shutil
import subprocess
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FLAGS = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def run(command):
    result = subprocess.run([str(x) for x in command], capture_output=True, text=True,
                            encoding='utf-8', errors='replace', creationflags=FLAGS, timeout=600)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or 'Media tool failed')
    return result


def duration(stream, fallback=None):
    try:
        value = float(stream.get('duration', fallback))
        return value if math.isfinite(value) and value > 0 else None
    except (TypeError, ValueError):
        return None


def audio_levels(path):
    """Describe PCM energy and abrupt rises; this does not identify sounds or speech."""
    def db(amplitude):
        return round(max(-100.0, 20 * math.log10(amplitude)), 1) if amplitude > 0 else -100.0

    with wave.open(str(path), 'rb') as sound:
        if sound.getnchannels() != 1 or sound.getsampwidth() != 2 or sound.getframerate() != 16000:
            raise ValueError('Expected 16 kHz mono 16-bit PCM WAV')
        window_samples = 800  # 50 ms for locating attacks.
        energies, counts, attacks = [], [], []
        peak = 0
        previous = -100.0
        index = 0
        while True:
            data = sound.readframes(window_samples)
            if not data:
                break
            samples = array.array('h')
            samples.frombytes(data)
            if sys.byteorder != 'little':
                samples.byteswap()
            square_sum = sum(sample * sample for sample in samples)
            peak = max(peak, max(abs(sample) for sample in samples))
            level = db(math.sqrt(square_sum / len(samples)) / 32768)
            if level >= -45 and level - previous >= 10:
                attacks.append({'seconds': round(index * 0.05, 3), 'level_dbfs': level})
            energies.append(square_sum)
            counts.append(len(samples))
            previous = level
            index += 1
        # Aggregate five 50 ms windows using energy, not arithmetic means of dB.
        envelope = [db(math.sqrt(sum(energies[i:i+5]) / sum(counts[i:i+5])) / 32768)
                    for i in range(0, len(energies), 5)]
        return {'peak_dbfs': db(peak / 32768), 'loudness_step_seconds': 0.25,
                'loudness_rms_dbfs': envelope, 'attack_window_seconds': 0.05,
                'attacks': attacks}


def prepare(source, output, bin_dir=None, frames=8, at=None, window=None):
    source = Path(source).resolve(strict=True)
    output = Path(output).resolve()
    if frames < 1:
        raise ValueError('frames must be positive')
    if window is not None and (not math.isfinite(window) or window <= 0 or at is None):
        raise ValueError('window must be positive and requires --at')
    if at is not None and (not math.isfinite(at) or at < 0):
        raise ValueError('at must be a nonnegative finite time')
    context = {}
    if source.suffix.lower() == '.json':
        context = json.loads(source.read_text(encoding='utf-8-sig'))
        if not isinstance(context, dict) or not isinstance(context.get('outputPath'), str) or not context['outputPath']:
            raise ValueError('review.json must contain a local outputPath')
        video = Path(context['outputPath'])
        if not video.is_absolute():
            video = source.parent / video
        video = video.resolve(strict=True)
    else:
        video = source
    bin_dir = Path(bin_dir) if bin_dir else Path(os.environ.get('STUDIO_ROOT') or ROOT) / 'runtime' / 'bin'
    suffix = '.exe' if sys.platform == 'win32' else ''
    ffmpeg, ffprobe = (bin_dir / ('ffmpeg' + suffix), bin_dir / ('ffprobe' + suffix))
    if not ffmpeg.is_file() or not ffprobe.is_file():
        raise FileNotFoundError('Bundled ffmpeg and ffprobe were not found in ' + str(bin_dir))
    probe = json.loads(run([ffprobe, '-v', 'error', '-show_streams', '-show_format', '-of', 'json', video]).stdout)
    streams = probe.get('streams', [])
    v = next((s for s in streams if s.get('codec_type') == 'video'), None)
    a = next((s for s in streams if s.get('codec_type') == 'audio'), None)
    if v is None:
        raise ValueError('No video stream found')
    vd = duration(v, probe.get('format', {}).get('duration'))
    if vd is None:
        raise ValueError('Video duration is unavailable')
    if at is not None and at > vd:
        raise ValueError('at must be within the video duration')
    frame_probe = json.loads(run([ffprobe, '-v', 'error', '-select_streams', 'v:0',
                                  '-show_frames', '-show_entries', 'frame=best_effort_timestamp_time',
                                  '-of', 'json', video]).stdout)
    raw_frames = frame_probe.get('frames', [])
    if not raw_frames or any('best_effort_timestamp_time' not in f for f in raw_frames):
        raise ValueError('Video frame timestamps are unavailable')
    timestamps = [float(f['best_effort_timestamp_time']) for f in raw_frames]
    relative_times = [t - timestamps[0] for t in timestamps]
    detail = None
    if at is None:
        actual_frames = min(frames, len(timestamps))
        indexes = ([0] if actual_frames == 1 else
                   [round(i * (len(timestamps) - 1) / (actual_frames - 1)) for i in range(actual_frames)])
    else:
        window = 1.0 if window is None else window
        start, end = max(0.0, at - window / 2), min(vd, at + window / 2)
        indexes = [i for i, t in enumerate(relative_times) if start <= t <= end]
        if not indexes:
            indexes = [min(range(len(relative_times)), key=lambda i: abs(relative_times[i] - at))]
        actual_frames = len(indexes)
        detail = {'at_seconds': at, 'requested_window_seconds': window,
                  'window_start_seconds': start, 'window_end_seconds': end}
    ad = duration(a) if a else None
    # Exclusive creation makes retries safe and never replaces earlier evidence.
    output.mkdir(parents=False, exist_ok=False)
    try:
        images = []
        # One decode for all selected frames. The filter file also avoids Windows command-line limits.
        select = ('between(n\\,%d\\,%d)' % (indexes[0], indexes[-1]) if detail else
                  '+'.join('eq(n\\,%d)' % index for index in indexes))
        filter_path = output / 'select.filter'
        filter_path.write_text('select=' + select, encoding='ascii')
        try:
            run([ffmpeg, '-v', 'error', '-nostdin', '-i', video, '-map', '0:v:0',
                 '-/filter:v', filter_path, '-fps_mode', 'passthrough', '-q:v', '2',
                 '-start_number', '1', '-n', output / 'frame-%03d.jpg'])
        finally:
            filter_path.unlink(missing_ok=True)
        for i, index in enumerate(indexes):
            timestamp = relative_times[index]
            path = output / ('frame-%03d.jpg' % (i + 1))
            if not path.is_file() or not path.stat().st_size:
                raise RuntimeError('No frame extracted at %.3f seconds' % timestamp)
            images.append({'path': str(path), 'seconds': round(timestamp, 3)})
        columns = math.ceil(math.sqrt(actual_frames))
        rows = math.ceil(actual_frames / columns)
        overview = output / 'overview.jpg'
        width, height = (236, 420) if v.get('height', 0) > v.get('width', 0) else (420, 236)
        run([ffmpeg, '-v', 'error', '-nostdin', '-framerate', '1', '-i', output / 'frame-%03d.jpg',
             '-vf', 'scale={0}:{1}:force_original_aspect_ratio=decrease,pad={0}:{1}:(ow-iw)/2:(oh-ih)/2,tile={2}x{3}'.format(width, height, columns, rows),
             '-frames:v', '1', '-q:v', '2', '-n', overview])
        if not overview.is_file() or not overview.stat().st_size:
            raise RuntimeError('No overview image was generated')
        motion = None
        if detail:
            motion = output / 'motion.gif'
            span = relative_times[indexes[-1]] - relative_times[indexes[0]]
            rate = (len(indexes) - 1) / span if span > 0 else 1
            run([ffmpeg, '-v', 'error', '-nostdin', '-framerate', str(rate), '-i', output / 'frame-%03d.jpg',
                 '-vf', 'scale=640:-2:force_original_aspect_ratio=decrease', '-loop', '0', '-n', motion])
            if not motion.is_file() or not motion.stat().st_size:
                raise RuntimeError('No motion preview was generated')
        audio = None
        silence = None
        levels = None
        if a:
            audio = output / 'audio.wav'
            run([ffmpeg, '-v', 'error', '-nostdin', '-i', video, '-map', '0:a:0',
                 '-vn', '-ac', '1', '-ar', '16000', '-c:a', 'pcm_s16le', '-n', audio])
            # Measure the entire decoded track, not just short samples.
            analysis = run([ffmpeg, '-hide_banner', '-nostdin', '-i', audio, '-af',
                            'silencedetect=noise=-50dB:d=0.5', '-f', 'null', '-'])
            wav_probe = json.loads(run([ffprobe, '-v', 'error', '-show_format', '-of', 'json', audio]).stdout)
            decoded_duration = duration(wav_probe.get('format', {}))
            starts = [float(x) for x in re.findall(r'silence_start:\s*([\d.]+)', analysis.stderr)]
            ends = [float(x) for x in re.findall(r'silence_end:\s*([\d.]+)', analysis.stderr)]
            segments = [{'start': round(start, 3), 'end': round(ends[i] if i < len(ends) else (decoded_duration or start), 3)} for i, start in enumerate(starts)]
            silence = {'threshold_db': -50, 'minimum_seconds': 0.5, 'segments': segments}
            levels = audio_levels(audio)
            if ad is None:
                ad = decoded_duration
        result = {'source': str(source), 'video': str(video), 'sceneGoal': context.get('sceneGoal'),
                  'frames': images, 'requested_frames': frames, 'actual_frames': actual_frames,
                  'overview': str(overview), 'motion': str(motion) if motion else None,
                  'motion_note': 'Animated preview has no audio; variable frame timing is approximated.' if motion else None,
                  'detail': detail, 'audio': str(audio) if audio else None,
                  'diagnostics': {'video_duration_seconds': vd, 'audio_duration_seconds': ad,
                                  'audio_video_difference_seconds': round(ad - vd, 3) if ad is not None else None,
                                  'silence': silence, 'audio_levels': levels},
                  'note': ('Technical diagnostics do not assess meaning, picture quality, speech, or acceptance. '
                           'Check uncertain details against the full-size JPG frames. '
                           'Frame times are relative to the first video frame; audio times are relative to the start of the decoded audio stream.')}
        (output / 'evidence.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
        return result
    except BaseException:
        shutil.rmtree(output)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', help='Concrete review.json or exported MP4')
    parser.add_argument('--output', type=Path, required=True, help='New evidence directory')
    parser.add_argument('--bin-dir', type=Path, help='Directory containing bundled ffmpeg and ffprobe')
    parser.add_argument('--frames', type=int, default=8)
    parser.add_argument('--at', type=float, help='Event time in seconds from video start')
    parser.add_argument('--window', type=float, help='Total window length in seconds, centered on --at (default 1)')
    args = parser.parse_args()
    try:
        print(json.dumps(prepare(args.source, args.output, args.bin_dir, args.frames, args.at, args.window), ensure_ascii=False, indent=2))
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        parser.exit(1, 'Review media: %s\n' % exc)


if __name__ == '__main__':
    main()
