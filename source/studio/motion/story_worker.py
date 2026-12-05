"""Generate independent Kimodo beats in one owned process and join their skeletons."""
import json
import sys
from pathlib import Path


def stitch_start(previous, current, skeleton, blend_frames=6):
    """Blend a short boundary in joint space and recompute FK for those frames."""
    import numpy as np
    import torch
    from scipy.spatial.transform import Rotation, Slerp

    if not len(current['root_positions']):
        raise ValueError('Empty motion segment')
    prior = previous['local_rot_mats'][-1]
    rotations = current['local_rot_mats']
    # A large pose mismatch needs a longer transition, but no more than a
    # quarter of the incoming beat. Never absorb a short action entirely.
    relative = np.swapaxes(prior, -1, -2) @ rotations[0]
    angles = np.arccos(np.clip((np.trace(relative, axis1=-2, axis2=-1)-1)/2, -1, 1))
    largest = float(np.max(angles))
    desired = max(blend_frames, min(30, int(np.ceil(largest / np.deg2rad(5)))))
    count = min(desired, max(2, len(current['root_positions']) // 4))
    incoming_contact = current['foot_contacts'][0].copy()
    for i in range(count):
        u = i / max(count - 1, 1)
        u = u*u*(3-2*u)
        for j in range(len(prior)):
            rotations[i, j] = Slerp([0, 1], Rotation.from_matrix(np.stack([prior[j], rotations[i, j]])))([u]).as_matrix()[0]
        current['root_positions'][i] = previous['root_positions'][-1]*(1-u) + current['root_positions'][i]*u
        current['smooth_root_pos'][i] = previous['smooth_root_pos'][-1]*(1-u) + current['smooth_root_pos'][i]*u
        if i == 0:
            current['foot_contacts'][i] = previous['foot_contacts'][-1]
            current['global_root_heading'][i] = previous['global_root_heading'][-1]
    device = skeleton.device
    with torch.inference_mode():
        global_rots, joints, _ = skeleton.fk(torch.as_tensor(rotations[:count], device=device),
                                             torch.as_tensor(current['root_positions'][:count], device=device))
    current['global_rot_mats'][:count] = global_rots.cpu().numpy()
    current['posed_joints'][:count] = joints.cpu().numpy()
    from kimodo.motion_rep.feature_utils import compute_heading_angle
    angle = compute_heading_angle(joints, skeleton).cpu().numpy()
    current['global_root_heading'][:count] = np.stack([np.cos(angle), np.sin(angle)], axis=-1)
    # Anchor a common support foot for the transition. Carry the final root
    # offset into the rest of the incoming clip so releasing it cannot jump.
    contact = (previous['foot_contacts'][-1] > .5) & (incoming_contact > .5)
    per_foot = 3 if len(contact) == 6 else 2
    foot_joints = [*skeleton.left_foot_joint_idx[:per_foot], *skeleton.right_foot_joint_idx[:per_foot]]
    ids = np.flatnonzero(contact[:len(foot_joints)])
    if len(ids):
        joint = int(foot_joints[int(ids[0])])
        anchor = previous['posed_joints'][-1, joint, [0, 2]]
        corrections = anchor-current['posed_joints'][:count, joint][:, [0, 2]]
        # An incompatible pose can place the ankle or toe far from the old
        # anchor. Pinning it would move the whole body by that distance.
        # Let the support slide in that case instead of inventing a lunge.
        if float(np.linalg.norm(corrections, axis=1).max()) > .08:
            print('Boundary support released: incompatible poses exceed 8 cm', flush=True)
            return current
        for i in range(count):
            delta = corrections[i]
            current['root_positions'][i, [0, 2]] += delta
            current['smooth_root_pos'][i, [0, 2]] += delta
            current['posed_joints'][i, :, 0] += delta[0]
            current['posed_joints'][i, :, 2] += delta[1]
        current['root_positions'][count:, 0] += delta[0]
        current['root_positions'][count:, 2] += delta[1]
        current['smooth_root_pos'][count:, 0] += delta[0]
        current['smooth_root_pos'][count:, 2] += delta[1]
        current['posed_joints'][count:, :, 0] += delta[0]
        current['posed_joints'][count:, :, 2] += delta[1]
    return current


def align_horizontal(previous, current, root_idx=0):
    """Align the incoming world heading and root translation without changing height."""
    import numpy as np
    old = previous['global_root_heading'][-1]
    new = current['global_root_heading'][0]
    angle = np.arctan2(old[1], old[0]) - np.arctan2(new[1], new[0])
    c, s = np.cos(angle), np.sin(angle)
    rotation = np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]], dtype=current['root_positions'].dtype)
    origin = current['root_positions'][0].copy()
    target = previous['root_positions'][-1].copy()
    target[1] = origin[1]
    for key in ('root_positions', 'smooth_root_pos'):
        current[key][:] = (current[key] - origin) @ rotation.T + target
    current['posed_joints'][:] = (current['posed_joints'] - origin) @ rotation.T + target
    current['global_rot_mats'][:] = rotation @ current['global_rot_mats']
    current['local_rot_mats'][:, root_idx] = rotation @ current['local_rot_mats'][:, root_idx]
    h = current['global_root_heading'].copy()
    current['global_root_heading'][:, 0] = c*h[:, 0] - s*h[:, 1]
    current['global_root_heading'][:, 1] = s*h[:, 0] + c*h[:, 1]
    return current


def main(request_file, output_dir):
    import numpy as np
    import torch
    from kimodo import load_model
    from kimodo.tools import seed_everything
    from kimodo_mcp.worker import MOTION_KEYS, validate_output
    from kimodo_mcp.schemas import GenerateRequest
    from kimodo_mcp.catalog import UPSTREAM_REVISION, model_info

    output = Path(output_dir)
    request = json.loads(Path(request_file).read_text(encoding='utf-8'))
    model, resolved = load_model(request['model'], device='cuda:0', default_family=None, return_resolved_name=True,
                                 text_encoder_fp32=False)
    if resolved != request['model'] or float(model.fps) != 30:
        raise ValueError('Unexpected Kimodo model or frame rate')
    parts = []
    for index, segment in enumerate(request['segments']):
        one = GenerateRequest.model_validate({**request, 'segments': [segment]})
        frames = one.validated_plan(float(model.fps))['total_frames']
        seed_everything((request['seed'] + index) % 2**32)
        print(f'Generating beat {index+1}/{len(request["segments"])}', flush=True)
        with torch.inference_mode():
            raw = model([segment['text']], [frames], num_denoising_steps=one.steps, num_samples=1,
                        multi_prompt=True, constraint_lst=[], cfg_type=one.cfg_type,
                        cfg_weight=one.cfg_weight, first_heading_angle=one.first_heading_angle,
                        num_transition_frames=one.transition_frames, post_processing=one.effective_postprocess,
                        root_margin=one.root_margin, return_numpy=True, progress_bar=lambda it: it)
        clean = validate_output(raw, one, frames, model.output_skeleton.nbjoints)
        part = {key: np.array(clean[key][0], copy=True) for key in MOTION_KEYS}
        if parts:
            align_horizontal(parts[-1], part, model.output_skeleton.root_idx)
            stitch_start(parts[-1], part, model.output_skeleton)
        parts.append(part)
    sample = {key: np.concatenate([part[key] for part in parts], axis=0) for key in MOTION_KEYS}
    if len(sample['root_positions']) != sum(round(row['duration'] * 30) for row in request['segments']):
        raise ValueError('Generated frame count differs from the requested timeline')
    skeleton = model.output_skeleton
    np.savez(output/'motion_00.npz', **sample, joint_parents=skeleton.joint_parents.detach().cpu().numpy(),
             joint_names=np.asarray(skeleton.bone_order_names, dtype=np.str_), fps=np.asarray(float(model.fps)),
             skeleton=np.asarray(skeleton.name), model=np.asarray(request['model']))
    info = model_info(request['model'])
    (output/'manifest.json').write_text(json.dumps({'schema_version':1, 'model':request['model'],
        'model_repo':info['repo_id'], 'reviewed_upstream_revision':UPSTREAM_REVISION,
        'skeleton':skeleton.name, 'fps':float(model.fps), 'samples':1, 'frames':len(sample['root_positions']),
        'coordinate_system':{'up':'+Y','forward':'+Z','units':'meters'},
        'effective_settings':{**request,'constraint_sets':0,'device':'cuda:0'},
        'artifacts':[{'path':'motion_00.npz','format':'npz','sample_index':0,'bytes':(output/'motion_00.npz').stat().st_size}],
        'warnings':['Independent clips are blended; inspect poses, support and transitions.'],
        'studio_motion_mode':'independent_aligned_beats', 'segments':request['segments'],
        'maximum_boundary_blend_frames':30}, ensure_ascii=False, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
