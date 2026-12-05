"""Experimental, explicitly reported shortening of excess walking phases."""
from __future__ import annotations

import re
from pathlib import Path
import uuid

import numpy as np


def shorten_numbered_walk(path, segments, quality):
    """Trim excess walk before a turn and sit; retain the original NPZ.

    The two sections are spatially aligned and blended for eight frames. Joint
    positions are reconstructed from the unchanged bone offsets and blended
    global rotations; this is not inverse kinematics or a chair constraint.
    """
    rows = quality['segments']
    if len(segments) < 3 or not rows or rows[0]['segment'] != 0:
        return None
    turn = segments[1]['text'].lower()
    sit = segments[2]['text'].lower()
    if not re.search(r'развор|поверн|turn', turn) or not re.search(r'садит|села|сесть|sit', sit):
        return None
    row = rows[0]
    count = row['requested']
    if count < 1 or len(row['peaks']) <= count:
        return None
    source = Path(path)
    with np.load(source, allow_pickle=False) as input_file:
        data = {key: input_file[key].copy() for key in input_file.files}
    fps = float(data['fps'])
    joints = data['posed_joints']
    rotations = data['global_rot_mats']
    parents = data['joint_parents'].astype(int)
    names = list(data['joint_names'])
    feet = [joints[:, names.index(name), 1] for name in ('LeftFoot', 'RightFoot')]
    peak = int(round(row['peaks'][count - 1]['time'] * fps))
    next_peak = int(round(row['peaks'][count]['time'] * fps))
    side = 0 if row['peaks'][count - 1]['foot'] == 'left' else 1
    floor = float(np.percentile(feet[side], 5))
    landing = next((i for i in range(peak + 1, next_peak)
                    if feet[side][i] <= floor + .025), None)
    if landing is None:
        return None
    heading = data['global_root_heading']
    angles = np.unwrap(np.arctan2(heading[:, 1], heading[:, 0]))
    turn_start = int(segments[0]['duration'] * fps)
    turn_end = min(len(joints) - 1, turn_start + int(segments[1]['duration'] * fps))
    onset = next((i for i in range(turn_start + 1, turn_end)
                  if abs(angles[i] - angles[turn_start]) >= np.deg2rad(45)), None)
    if onset is None or onset <= landing + 8:
        return None
    # Shift the entire second section onto the retained end position.
    shift = joints[landing, 0] - joints[onset, 0]
    shift[1] = 0
    indices = np.r_[np.arange(landing + 1), np.arange(onset, len(joints))]
    split = landing + 1
    total = len(joints)
    for key in ('local_rot_mats', 'global_rot_mats', 'posed_joints', 'root_positions',
                'smooth_root_pos', 'foot_contacts', 'global_root_heading'):
        if key in data and data[key].shape[0] == total:
            data[key] = data[key][indices].copy()
    for key in ('posed_joints', 'root_positions', 'smooth_root_pos'):
        if key in data:
            data[key][split:] += shift
    # Orthogonalize the blended rotation matrices and rebuild the kinematic tree.
    offsets = np.zeros((len(parents), 3), dtype=np.float32)
    for k in range(1, len(parents)):
        v = joints[:, k] - joints[:, parents[k]]
        offsets[k] = np.median(np.einsum('tji,tj->ti', rotations[:, parents[k]], v), axis=0)
    blend = min(8, len(data['posed_joints']) - split)
    for k in range(blend):
        frame = split + k
        w = (k + 1) / (blend + 1)
        w = w * w * (3 - 2 * w)
        matrices = (1 - w) * data['global_rot_mats'][landing] + w * data['global_rot_mats'][frame]
        u, _, vt = np.linalg.svd(matrices)
        determinant = np.linalg.det(u @ vt)
        u[:, :, -1] *= np.where(determinant < 0, -1, 1)[:, None]
        data['global_rot_mats'][frame] = u @ vt
        root = (1 - w) * data['posed_joints'][landing, 0] + w * data['posed_joints'][frame, 0]
        data['posed_joints'][frame, 0] = root
        for joint in range(1, len(parents)):
            parent = parents[joint]
            data['posed_joints'][frame, joint] = data['posed_joints'][frame, parent] + data['global_rot_mats'][frame, parent] @ offsets[joint]
        for joint in range(len(parents)):
            parent = parents[joint]
            data['local_rot_mats'][frame, joint] = (data['global_rot_mats'][frame, joint] if parent < 0 else
                                                     data['global_rot_mats'][frame, parent].T @ data['global_rot_mats'][frame, joint])
        for key in ('root_positions', 'smooth_root_pos'):
            data[key][frame] = (1 - w) * data[key][landing] + w * data[key][frame]
        vector = (1 - w) * data['global_root_heading'][landing] + w * data['global_root_heading'][frame]
        data['global_root_heading'][frame] = vector / max(np.linalg.norm(vector), 1e-8)
        data['foot_contacts'][frame] = 0
    output = source.with_name(f'motion_00_steps_adjusted_{uuid.uuid4().hex[:12]}.npz')
    np.savez(output, **data)
    grounded_speeds = []
    for name in ('LeftFoot', 'RightFoot'):
        foot = data['posed_joints'][:, names.index(name)]
        floor_y = float(np.percentile(foot[:, 1], 5))
        for frame in range(split, min(split + blend, len(foot))):
            if foot[frame, 1] <= floor_y + .04 and foot[frame - 1, 1] <= floor_y + .04:
                grounded_speeds.append(float(np.linalg.norm((foot[frame] - foot[frame - 1])[[0, 2]]) * fps))
    max_slide = max(grounded_speeds, default=0.0)
    return {'motion_path': str(output), 'original_motion_path': str(source),
            'requested_steps': count, 'cut_after_frame': landing, 'turn_source_frame': onset,
            'blend_frames': blend, 'translation_m': shift.tolist(),
            'max_grounded_foot_speed_m_s': max_slide,
            'needs_review': max_slide > .3,
            'notice': 'Процедурно сокращена ходьба и сглажен переход; опоры и контакт со стулом проверьте на видео.'}
