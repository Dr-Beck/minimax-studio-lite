"""Observe reference motion locally; uncertain or missing joints are never invented."""
import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = Path(__file__).with_name('motion_pose_assets')
WEIGHTS = ('person_detection_mediapipe_2023mar.onnx', 'pose_estimation_mediapipe_2023mar.onnx')


def _python():
    for path in (ROOT / 'MiniMaxRuntime/python_embeded/python.exe',
                 ROOT / 'Full/MiniMaxRuntime/python_embeded/python.exe'):
        if path.is_file():
            return path
    return None


def capability_key():
    """Cheap availability fingerprint; changes when the bundled runtime or weights appear."""
    python = _python()
    if python is None:
        return 'unavailable'
    packages = python.parent / 'Lib/site-packages'
    files = [python, packages / 'onnxruntime/__init__.py', packages / 'cv2/__init__.py',
             *(ASSETS / name for name in WEIGHTS)]
    if not all(path and path.is_file() for path in files):
        return 'unavailable'
    try:
        return 'opencv-zoo-2023mar:' + ':'.join(
            f'{path.stat().st_size}-{path.stat().st_mtime_ns}' for path in files)
    except OSError:
        return 'unavailable'


def analyze(video_path, *, sample_fps=2, tail_seconds=None):
    if capability_key() == 'unavailable':
        return {'status': 'unavailable', 'reason': 'pose_runtime_or_models_missing'}
    try:
        result = subprocess.run(
            [str(_python()), '-B', str(Path(__file__).with_name('motion_pose_worker.py')),
             str(video_path), '--fps', str(sample_fps), '--assets-dir', str(ASSETS),
             *(['--tail-seconds', str(tail_seconds)] if tail_seconds is not None else [])],
            capture_output=True, text=True, encoding='utf-8', timeout=180,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            env={**os.environ, 'CUDA_VISIBLE_DEVICES': ''},
        )
        if result.returncode:
            return {'status': 'unavailable', 'reason': 'pose_worker_failed'}
        data = json.loads(result.stdout)
        if not isinstance(data, dict) or data.get('status') not in ('ok', 'unavailable'):
            raise ValueError('invalid_result')
        return data
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {'status': 'unavailable', 'reason': 'pose_worker_unavailable'}


def _visible(point):
    return (point and point.get('visibility', 0) >= .65 and point.get('presence', 0) >= .65
            and 0 <= point.get('x', -1) <= 1 and 0 <= point.get('y', -1) <= 1)


def format_prompt(result, max_seconds=None):
    """Describe measured 2D positions and displacement, not inferred actions or camera."""
    if not isinstance(result, dict) or result.get('status') != 'ok':
        return ''
    lines, previous = [], None
    for sample in result.get('samples', []):
        t = sample.get('time')
        if not isinstance(t, (int, float)) or (max_seconds is not None and t >= max_seconds):
            continue
        points = sample.get('landmarks', {})
        observations = []

        def motion(name, point):
            movement = []
            if previous and 0 < t - previous['time'] <= 1:
                prior = previous.get('landmarks', {}).get(name)
                if _visible(prior):
                    dx, dy = point['x'] - prior['x'], point['y'] - prior['y']
                    if abs(dx) >= .03:
                        movement.append('right' if dx > 0 else 'left')
                    if abs(dy) >= .03:
                        movement.append('down' if dy > 0 else 'up')
            return ' moving screen-' + '/'.join(movement) if movement else ''

        nose = points.get('nose')
        if _visible(nose):
            observations.append('head at x=' + f"{nose['x']:.2f}" + motion('nose', nose))
        for side in ('left', 'right'):
            name = side + '_wrist'
            point = points.get(name)
            if not _visible(point):
                continue
            screen = 'left' if point['x'] < .45 else 'right' if point['x'] > .55 else 'center'
            shoulder = points.get(side + '_shoulder')
            if _visible(shoulder):
                dy = point['y'] - shoulder['y']
                level = 'above shoulder' if dy < -.04 else 'below shoulder' if dy > .04 else 'near shoulder'
            else:
                level = f"at y={point['y']:.2f}"
            arm = f'model-{side} hand screen-{screen}, {level}' + motion(name, point)
            elbow = points.get(side + '_elbow')
            if _visible(elbow) and _visible(shoulder):
                dy = elbow['y'] - shoulder['y']
                level = 'above shoulder' if dy < -.04 else 'below shoulder' if dy > .04 else 'near shoulder'
                arm += f' (elbow {level})'
            observations.append(arm)
        for joint in ('foot_index', 'ankle', 'knee'):
            left, right = points.get('left_' + joint), points.get('right_' + joint)
            if _visible(left) and _visible(right):
                difference = left['y'] - right['y']
                label = joint.replace('foot_index', 'foot')
                leg_parts = []
                if abs(difference) >= .025:
                    higher = 'left' if difference < 0 else 'right'
                    leg_parts.append(f'model-{higher} {label} higher in frame')
                for side, point in (('left', left), ('right', right)):
                    change = motion(side + '_' + joint, point)
                    if change:
                        leg_parts.append(f'model-{side} {label}{change}')
                observations.extend(leg_parts)
                break
        if observations:
            lines.append(f"{t:.2f}s: " + '; '.join(observations))
        previous = sample
    if not lines:
        return ''
    return ('Approximate observed 2D pose phases. Model-left/right are estimated body sides and may '
            'swap; screen-left/right is image position. Movement is screen displacement, not a '
            'camera measurement. Hidden or uncertain landmarks are omitted. x/y are frame fractions '
            'from top-left.\n' + '\n'.join(lines))
