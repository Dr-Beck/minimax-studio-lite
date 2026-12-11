"""Blend compatible saved SOMA motions without changing either source."""
import sys
import numpy as np
from kimodo.skeleton import SOMASkeleton77
from story_worker import align_horizontal, stitch_start

previous_path, incoming_path, output_path = sys.argv[1:]
with np.load(previous_path, allow_pickle=False) as data:
    previous = {key: data[key].copy() for key in data.files}
with np.load(incoming_path, allow_pickle=False) as data:
    incoming = {key: data[key].copy() for key in data.files}
required = ('root_positions', 'smooth_root_pos', 'local_rot_mats', 'global_rot_mats',
            'posed_joints', 'global_root_heading', 'foot_contacts', 'fps', 'joint_names')
if any(key not in previous or key not in incoming for key in required):
    raise ValueError('Saved motion lacks compatible SOMA data')
if float(previous['fps']) != float(incoming['fps']) or not np.array_equal(previous['joint_names'], incoming['joint_names']):
    raise ValueError('Saved motions have different skeletons or frame rates')
skeleton = SOMASkeleton77()
if list(previous['joint_names']) != list(skeleton.bone_order_names):
    raise ValueError('Saved motion is not SOMA77')
align_horizontal(previous, incoming, skeleton.root_idx)
stitch_start(previous, incoming, skeleton)
np.savez(output_path, **incoming)
