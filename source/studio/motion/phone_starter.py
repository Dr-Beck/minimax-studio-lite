"""Prepare the authored phone scene without shipping anyone's motion take.

The actor comes from the installed Kimodo SOMA skin on CPU. A new neutral
baseline is generated once, in the owning scene, when the user first renders.
The phone pickup, gaze and contact are applied by kimodo_pose_worker afterwards.
"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import uuid


BASELINE = ('A person stands in one place with feet planted and arms relaxed at '
            'their sides, gently breathing and making small natural weight shifts.')


def ensure_phone_actor(kimodo_root, cancelled=None):
    """Create missing actor from installed SOMA assets on CPU; keep existing data."""
    root = Path(kimodo_root).resolve()
    actor = root / 'scenes' / 'phone-orbit' / 'actor.npz'
    if actor.is_file():
        return actor
    python = root / 'env' / 'Scripts' / 'python.exe'
    if not python.is_file():
        raise FileNotFoundError(python)
    if cancelled and cancelled():
        raise InterruptedError('Подготовка шаблона отменена.')
    env = os.environ.copy()
    env['CUDA_VISIBLE_DEVICES'] = '-1'
    env['PYTHONPATH'] = os.pathsep.join([str(root / 'source'), env.get('PYTHONPATH', '')])
    process = subprocess.Popen([str(python), '-B', str(Path(__file__).resolve()), '--actor', str(actor)],
                               env=env, stdin=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    try:
        while process.poll() is None:
            if cancelled and cancelled():
                raise InterruptedError('Подготовка шаблона отменена.')
            try:
                process.wait(timeout=.25)
            except subprocess.TimeoutExpired:
                pass
        if process.returncode:
            raise RuntimeError('Не удалось подготовить модель манекена для шаблона телефона.')
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
    if not actor.is_file():
        raise RuntimeError('Модель манекена не создана.')
    return actor


def ensure_phone_motion(kimodo_root, scene_dir, *, gpu_index=None, cancelled=None):
    """Generate and retain a scene-local neutral motion only when absent."""
    import shutil
    from .from_text import generate

    scene = Path(scene_dir).resolve()
    target = scene / 'selected.npz'
    if target.is_file():
        return target
    if cancelled and cancelled():
        raise InterruptedError('Подготовка движения отменена.')
    scene.mkdir(parents=True, exist_ok=True)
    run = scene / ('phone-starter-' + uuid.uuid4().hex)
    result = generate([{'text': BASELINE, 'duration': 7.5}], run,
                      kimodo_root=kimodo_root, gpu_index=gpu_index,
                      cancelled=cancelled, source_text=BASELINE)
    source = Path(result['motion_path'])
    temporary = scene / ('.selected-' + uuid.uuid4().hex + '.npz')
    try:
        shutil.copyfile(source, temporary)
        # A concurrent user operation must never be replaced.
        _publish(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def _actor_arrays(skeleton, skin):
    import numpy as np
    def array(value):
        return value.detach().cpu().numpy() if hasattr(value, 'detach') else np.asarray(value)
    return {'vertices': array(skin.bind_vertices), 'faces': array(skin.faces),
            'joints': array(skin.bind_rig_transform)[:, :3, 3],
            'names': np.asarray(list(skeleton.bone_order_names), dtype=str),
            'indices': array(skin.lbs_indices), 'weights': array(skin.lbs_weights)}


def _publish(source, target):
    """Never overwrite existing data, even on filesystems without hardlinks."""
    import shutil
    if os.name == 'nt':
        try:
            os.rename(source, target)  # Windows rename does not replace an existing target.
        except FileExistsError:
            pass
        return
    try:
        os.link(source, target)
        return
    except FileExistsError:
        return
    except OSError:
        pass
    try:
        output = target.open('xb')
    except FileExistsError:
        return
    try:
        with output, source.open('rb') as data:
            shutil.copyfileobj(data, output)
    except BaseException:
        target.unlink(missing_ok=True)
        raise


def _create_actor(target):
    import numpy as np
    from kimodo.skeleton import SOMASkeleton77
    from kimodo.viz.soma_skin import SOMASkin
    target = Path(target)
    if target.is_file():
        return
    skeleton = SOMASkeleton77()
    skin = SOMASkin(skeleton)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name('.actor-' + uuid.uuid4().hex + '.npz')
    try:
        np.savez_compressed(temporary, **_actor_arrays(skeleton, skin))
        _publish(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


if __name__ == '__main__':
    if len(sys.argv) != 3 or sys.argv[1] != '--actor':
        raise SystemExit('Expected --actor PATH')
    _create_actor(sys.argv[2])
