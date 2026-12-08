"""Isolated motion import worker. Only formats verified here are accepted."""
import argparse
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import numpy as np
import torch
from scipy.spatial.transform import Rotation, Slerp
from mocap_kimodo_bootstrap import prepare

# The worker is launched using Kimodo's interpreter, independently of Studio's cwd.
sys.path.insert(0, str(Path(sys.executable).resolve().parents[2] / 'source'))
prepare()
from kimodo.skeleton.registry import build_skeleton
from mocap_retarget import bvh_read, retarget

MAX_BYTES = 256 * 1024 * 1024
MAX_FRAMES = 100000


def convert_npz(path, fps_override=None):
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()
        if len(infos) > 40 or sum(i.file_size for i in infos) > MAX_BYTES:
            raise ValueError('NPZ exceeds import limits')
        if any(i.file_size > MAX_BYTES or i.filename.startswith('/') or '..' in Path(i.filename).parts for i in infos):
            raise ValueError('Unsafe NPZ entry')
    with np.load(path, allow_pickle=False) as archive:
        # Access only declared numeric fields; never deserialize Python objects.
        needed = ('posed_joints', 'global_rot_mats')
        if not all(k in archive for k in needed):
            raise ValueError('Not a native SOMA motion: missing pose arrays')
        positions, rotations = (np.array(archive[k], dtype=np.float32) for k in needed)
        fps = float(fps_override or (archive['fps'] if 'fps' in archive else 30.0))
        if 'joint_names' in archive:
            names = archive['joint_names'].astype(str).tolist()
        else:
            names = None
    if positions.ndim != 3 or positions.shape[1] not in (30, 77) or positions.shape[2] != 3:
        raise ValueError('Expected native SOMA 30 or 77 pose arrays')
    count, joints = positions.shape[:2]
    if not 0 < count <= MAX_FRAMES or rotations.shape != (count, joints, 3, 3):
        raise ValueError('Invalid motion dimensions')
    if not np.isfinite(positions).all() or not np.isfinite(rotations).all() or not np.isfinite(fps) or not 0 < fps <= 1000:
        raise ValueError('Invalid numeric values or frame rate')
    if not np.allclose(rotations @ np.swapaxes(rotations, -1, -2), np.eye(3), atol=2e-3) or not np.allclose(np.linalg.det(rotations), 1, atol=2e-3):
        raise ValueError('Invalid rotation matrices')
    skeleton = build_skeleton(joints)
    if names is not None and names != skeleton.bone_order_names:
        raise ValueError('Joint names do not match native SOMA order')
    global_rot = torch.from_numpy(rotations)
    local = global_rot.clone()
    for i, parent in enumerate(skeleton.joint_parents.tolist()):
        if parent >= 0:
            local[:, i] = global_rot[:, parent].transpose(-1, -2) @ global_rot[:, i]
    roots = torch.from_numpy(positions[:, skeleton.root_idx])
    _, reconstructed, _ = skeleton.fk(local, roots)
    if not np.allclose(reconstructed.numpy(), positions, atol=0.005, rtol=0.005):
        raise ValueError('Skeleton geometry does not match SOMA; joint count alone is insufficient')
    warnings = []
    if fps_override is None:
        with np.load(path, allow_pickle=False) as archive:
            if 'fps' not in archive:
                warnings.append('FPS отсутствует в файле; принято штатное значение Kimodo 30 кадров/с.')
    if joints == 30:
        local = skeleton.to_SOMASkeleton77(local)
        skeleton = skeleton.somaskel77
        global_rot, posed, _ = skeleton.fk(local, roots)
        positions, rotations = posed.numpy(), global_rot.numpy()
        warnings.append('Недостающие суставы восстановлены в нейтральной позе; пальцы не записаны.')
    return positions, rotations, fps, 'Kimodo NPZ', warnings


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('input', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--metadata', type=Path)
    parser.add_argument('--fps', type=float)
    parser.add_argument('--take')
    parser.add_argument('--start', type=float, default=0)
    parser.add_argument('--end', type=float)
    parser.add_argument('--list-takes', action='store_true')
    args = parser.parse_args()
    suffix=args.input.suffix.lower()
    if args.list_takes and suffix != '.fbx':
        print(json.dumps({'takes':[]}, ensure_ascii=False)); return
    if not args.list_takes and (not args.output or not args.metadata): parser.error('--output and --metadata are required')
    if suffix == '.npz':
        positions, rotations, fps, source_format, warnings = convert_npz(args.input, args.fps)
        source_duration=(len(positions)-1)/fps
        if args.start or args.end is not None:
            duration=(len(positions)-1)/fps; end=duration if args.end is None else args.end
            if not 0 <= args.start < end <= duration+1e-7: raise ValueError('Invalid motion range')
            times=args.start+np.arange(int(np.floor((end-args.start)*fps+1e-7))+1)/fps
            from mocap_timing import sample_at
            positions,rotations=sample_at(positions,rotations,fps,times,build_skeleton(77))
    elif suffix == '.bvh':
        names, source_parents, rest, source_pos, source_rot, rest_rot, fps = bvh_read(args.input)
        duration=(len(source_pos)-1)/fps; end=duration if args.end is None else args.end
        source_duration=duration
        if not 0 <= args.start < end <= duration+1e-7: raise ValueError('Invalid motion range')
        times=args.start+np.arange(int(np.floor((end-args.start)*fps+1e-7))+1)/fps
        original=np.arange(len(source_pos))/fps
        sampled_pos=np.stack([np.interp(times,original,source_pos[:,i,j]) for i in range(len(names)) for j in range(3)],axis=1).reshape(len(times),len(names),3)
        source_local=source_rot.copy()
        for i,parent in enumerate(source_parents):
            if parent>=0: source_local[:,i]=np.swapaxes(source_rot[:,parent],-1,-2)@source_rot[:,i]
        sampled_local=np.stack([Slerp(original,Rotation.from_matrix(source_local[:,i]))(times).as_matrix() for i in range(len(names))],axis=1)
        sampled_rot=sampled_local.copy()
        for i,parent in enumerate(source_parents):
            if parent>=0: sampled_rot[:,i]=sampled_rot[:,parent]@sampled_local[:,i]
        sk=build_skeleton(77)
        soma=(len(names)==78 and names[0]=='Root' and names[1:]==sk.bone_order_names and
              source_parents[0]==-1 and source_parents[1:]==[0 if p<0 else p+1 for p in sk.joint_parents.tolist()])
        if soma:
            offsets=rest[1:]-rest[1]
            standard=np.allclose(offsets,sk.neutral_joints.numpy()-sk.neutral_joints.numpy()[0],atol=1e-4)
            seed=np.allclose(offsets,sk.bvh_neutral_joints.numpy()-sk.bvh_neutral_joints.numpy()[0],atol=1e-4)
            if not standard and not seed: raise ValueError('SOMA BVH rest pose does not match known T or BONES-SEED pose')
            gl=sampled_rot[:,1:].astype('f4'); local=gl.copy()
            for i,parent in enumerate(sk.joint_parents.tolist()):
                if parent>=0: local[:,i]=np.swapaxes(gl[:,parent],-1,-2)@gl[:,i]
            local=torch.from_numpy(local)
            if not standard: local,_=sk.to_standard_tpose(local)
            wrapper_offset=rest[1]-rest[0]
            roots=torch.from_numpy((sampled_pos[:,1]-np.einsum('tij,j->ti',sampled_rot[:,0],wrapper_offset)).astype('f4'))
            rotations,positions,_=sk.fk(local,roots); rotations=rotations.numpy(); positions=positions.numpy()
            source_format='SOMA BVH'; warnings=[]
        else:
            positions,rotations=retarget(sk,names,rest,sampled_pos,sampled_rot,rest_rot,fps)
            source_format='BVH'; warnings=['Экспериментальный перенос; требуется визуальная проверка позы и контакта ног.', 'При проникновении стоп под пол высота сглаженно согласуется с исходными стопами.']
    elif suffix == '.fbx':
        vendor=Path(__file__).resolve().parent/'three_vendor'
        with tempfile.TemporaryDirectory(dir=(args.output.parent if args.output else args.input.parent)) as d:
            datafile=Path(d)/'motion.json'
            cmd=[str(vendor/'node.exe'),'--max-old-space-size=512',str(vendor/'fbx_extract.mjs'),str(args.input.resolve()),str(datafile), '--list' if args.list_takes else (args.take or ''),str(args.start), '' if args.end is None else str(args.end)]
            subprocess.run(cmd,check=True,timeout=300,stdin=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            data=json.loads(datafile.read_text(encoding='utf-8'))
        if args.list_takes: print(json.dumps(data,ensure_ascii=False)); return
        samples=np.asarray(data['frames'],dtype=np.float64); rest=np.asarray(data['rest'],dtype=np.float64)
        source_rot=Rotation.from_quat(samples[:,:,3:].reshape(-1,4)).as_matrix().reshape(len(samples),len(rest),3,3)
        rest_rot=Rotation.from_quat(rest[:,3:]).as_matrix()
        positions,rotations=retarget(build_skeleton(77),data['names'],rest[:,:3],samples[:,:,:3],source_rot,rest_rot,float(data['fps']))
        fps=float(data['fps']); source_format='FBX'; warnings=['Экспериментальный перенос; требуется визуальная проверка позы и контакта ног.','FBX считывается с частотой 30 кадров/с.', 'При проникновении стоп под пол высота сглаженно согласуется с исходными стопами.']
        source_duration=next(x['duration'] for x in data['takes'] if x['name']==data['take'])
    else: raise ValueError('Неподдерживаемый формат движения')
    np.savez(args.output, posed_joints=positions, global_rot_mats=rotations, fps=np.float64(fps), studio_motion_import=np.uint8(1))
    args.metadata.write_text(json.dumps({'fps': fps, 'frame_count': len(positions),
        'duration_seconds': (len(positions)-1)/fps, 'source_duration_seconds':source_duration, 'format': source_format,
        'skeleton': 'SOMA77', 'warnings': warnings}, ensure_ascii=False), encoding='utf-8')


if __name__ == '__main__':
    main()
