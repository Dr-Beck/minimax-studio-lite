"""Experimental bridge for the independently installed Kimodo phone-palm scene.

The editable scene is separate from Kimodo and Studio Full. This is a bridge to
one specific authored scene, not a general GLB renderer or motion retargeter.
"""
from __future__ import annotations

import copy
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import uuid


DEFAULTS = {
    "schema_version": 1,
    "event_time": 5.5,
    "orbit_side": "left",
    "camera_points": [],
    "pose": {"palm_roll_degrees": 0.0, "gaze_strength": 0.94, "contact_offset": 0.0},
}


def _merge(old, patch):
    result = copy.deepcopy(old)
    for key, value in patch.items():
        result[key] = _merge(result[key], value) if isinstance(value, dict) and isinstance(result.get(key), dict) else copy.deepcopy(value)
    return result


def _write_json(path, data):
    temporary = path.with_suffix('.json.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(temporary, path)


def create_scene(source_scene, destination):
    """Copy only the source motion and editable scripts; never replace a scene."""
    source, dest = Path(source_scene).resolve(), Path(destination).resolve()
    if dest.exists() and any(dest.iterdir()):
        raise FileExistsError(f'Scene directory is not empty: {dest}')
    if not (source / 'selected.npz').is_file():
        raise FileNotFoundError(source / 'selected.npz')
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source / 'selected.npz', dest / 'selected.npz')
    config = copy.deepcopy(DEFAULTS)
    _write_json(dest / 'scene.json', config)
    return config


def update_scene(scene_dir, patch):
    """Save partial edits, retaining all unrelated and unknown manual fields."""
    if not isinstance(patch, dict):
        raise TypeError('patch must be an object')
    path = Path(scene_dir) / 'scene.json'
    config = _merge(json.loads(path.read_text(encoding='utf-8')), patch)
    _validate(config)
    _write_json(path, config)
    return config


def validate_scene(config):
    event = float(config['event_time'])
    if not math.isfinite(event) or not 1.6 <= event <= 10.5:
        raise ValueError('event_time must be between 1.6 and 10.5 seconds')
    if config['orbit_side'] not in ('left', 'right'):
        raise ValueError('orbit_side must be left or right')
    for key in ('palm_roll_degrees', 'gaze_strength', 'contact_offset'):
        if not math.isfinite(float(config['pose'][key])):
            raise ValueError(f'pose.{key} must be finite')
    previous = -float('inf')
    for point in config['camera_points']:
        anchor = point.get('anchor', 'absolute')
        if anchor not in ('absolute', 'play'):
            raise ValueError('camera anchor must be absolute or play')
        time = float(point['time']) + (event if anchor == 'play' else 0)
        if not math.isfinite(time) or time < 0 or time <= previous:
            raise ValueError('resolved camera point times must be non-negative and strictly increasing')
        for key in ('eye', 'target'):
            if len(point[key]) != 3 or not all(math.isfinite(float(x)) for x in point[key]):
                raise ValueError(f'camera point {key} must have three finite coordinates')
        if point['eye'] == point['target']:
            raise ValueError('camera eye and target must differ')
        previous = time
    return config


_validate = validate_scene


def _run(command, cwd, cancelled):
    process = subprocess.Popen(command, cwd=cwd, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    try:
        while True:
            try:
                code = process.wait(timeout=0.25)
                if code:
                    raise subprocess.CalledProcessError(code, command)
                return
            except subprocess.TimeoutExpired:
                if cancelled is not None and cancelled():
                    raise InterruptedError('Kimodo render cancelled')
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def render_scene(scene_dir, kimodo_python, source_video=None, *, kimodo_root=None, renderer_python=None, preview_size=None, cancelled=None):
    """Render the saved scene using Kimodo's Python; return the two MP4 paths.

    The default screen is neutral. A supplied video is decoded only locally.
    Execution is synchronous; callers can schedule it on their own job worker.
    """
    scene = Path(scene_dir).resolve()
    config = json.loads((scene / 'scene.json').read_text(encoding='utf-8'))
    _validate(config)
    config['preview_size'] = list(preview_size or (1280, 720))
    python = Path(kimodo_python).resolve()
    if not python.is_file():
        raise FileNotFoundError(python)
    root = Path(kimodo_root).resolve() if kimodo_root is not None else python.parents[2]
    actor = root / 'scenes' / 'phone-orbit' / 'actor.npz'
    renderer = Path(renderer_python).resolve() if renderer_python is not None else root / 'mcp-env' / 'Scripts' / 'python.exe'
    for path in (actor, renderer):
        if not path.is_file():
            raise FileNotFoundError(path)
    if source_video is not None and not Path(source_video).is_file():
        raise FileNotFoundError(source_video)
    with tempfile.TemporaryDirectory(prefix='.kimodo-render-', dir=scene) as tmp:
        work = Path(tmp)
        shutil.copy2(scene / 'selected.npz', work / 'selected.npz')
        _write_json(work / 'scene.json', config)
        worker_dir = Path(__file__).resolve().parent
        _run([str(python), '-B', str(worker_dir / 'kimodo_pose_worker.py'), str(work / 'scene.json')], work, cancelled)
        for side in (False, True):
            cmd = [str(renderer), '-B', str(worker_dir / 'kimodo_render_worker.py'), str(work / 'scene.json'), str(actor), 'side' if side else 'main']
            if source_video is not None:
                cmd.append(str(Path(source_video).resolve()))
            _run(cmd, work, cancelled)
        render_id = uuid.uuid4().hex[:12]
        result = {}
        for view in ('main', 'side'):
            output = scene / f'{view}-{render_id}.mp4'
            os.replace(work / (view + '.mp4'), output)
            result[view] = str(output)
        camera_output = scene / f'camera-{render_id}.json'
        os.replace(work / 'camera-samples.json', camera_output)
        result['camera_samples'] = str(camera_output)
        for view in ('main', 'side'):
            still = scene / f'{view}-still-{render_id}.png'
            os.replace(work / (view + '-still.png'), still)
            result[view + '_still'] = str(still)
    return result
