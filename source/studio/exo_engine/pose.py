"""Experimental 56-frame MediaPipe-ONNX person tracking; CPU only."""
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0,str(_Path(__file__).resolve().parent))
from exo_config import resource, work, setup

from pathlib import Path
import json
import math
import os
import sys
import time

import cv2
import numpy as np

HERE = work()
ROOT = Path(__file__).resolve().parents[2]
VIDEO = HERE / 'source.mp4'
FILES = ('person_detection_mediapipe_2023mar.onnx', 'pose_estimation_mediapipe_2023mar.onnx')
CANDIDATES = ([Path(os.environ['EXO_POSE_ASSETS'])] if os.environ.get('EXO_POSE_ASSETS') else []) + [
    ROOT / 'studio' / 'motion_pose_assets']
# Python implementations may be separate from the weights supplied by the caller.
CODE = ROOT / 'studio' / 'motion_pose_assets'
sys.path.insert(0, str(CODE))
from mp_persondet import MPPersonDet
from mp_pose import MPPose


def box_from_pose(points, width, height):
    valid = np.isfinite(points[:, :2]).all(axis=1) & (points[:, 3] > .25) & (points[:, 4] > .25)
    pts = points[:33, :2][valid[:33]]
    if len(pts) < 3:
        return None
    low, high = pts.min(axis=0), pts.max(axis=0)
    margin = (high - low) * .12
    low = np.maximum(low - margin, (0, 0)); high = np.minimum(high + margin, (width, height))
    if np.any(high <= low):
        return None
    return np.array([low[0]/width, low[1]/height, (high[0]-low[0])/width, (high[1]-low[1])/height])


def detection_center(row, width, height):
    # detector coordinates 4:6 are the hip center; initial box itself is a face box
    return np.array([row[4] / width, row[5] / height], dtype=float)


def fuse_yolo(points, world, masks, observed, entries, width, height):
    """Use YOLO's 2D observations; missing depth stays an explicit interpolation."""
    path = HERE / 'yolo.npz'
    if not path.is_file():
        return observed.copy(), False
    with np.load(path, allow_pickle=False) as data:
        keypoints = data['keypoints'].copy()
        boxes = data['boxes'].copy()
    if keypoints.shape != (56, 17, 3) or boxes.shape != (56, 4):
        raise ValueError(f'Unexpected YOLO shapes: {keypoints.shape}, {boxes.shape}')
    measured = observed.copy()
    known = np.flatnonzero(measured)
    if len(known) < 3:
        return measured, False
    # Relative world coordinates have metric-like units, but depth remains a
    # prediction; interpolation never becomes an actual depth observation.
    interpolated_world = np.empty_like(world)
    interpolated_screen = np.empty_like(points)
    for j in range(39):
        for k in range(3):
            interpolated_world[:,j,k] = np.interp(np.arange(56), known, world[known,j,k])
        for k in range(5):
            interpolated_screen[:,j,k] = np.interp(np.arange(56), known, points[known,j,k])
    mapping = ((0,0),(1,2),(2,5),(3,7),(4,8),(5,11),(6,12),(7,13),(8,14),
               (9,15),(10,16),(11,23),(12,24),(13,25),(14,26),(15,27),(16,28))
    for i in range(56):
        b = boxes[i]
        if np.isfinite(b).all() and b[2] > b[0] and b[3] > b[1]:
            x0,y0 = np.clip(b[:2], (0,0), (width,height))
            x1,y1 = np.clip(b[2:], (0,0), (width,height))
            if x1 > x0 and y1 > y0:
                entries[i]['box'] = [float(x0/width),float(y0/height),float((x1-x0)/width),float((y1-y0)/height)]
                entries[i]['flags'].append('box_yolo_2d')
        if not measured[i]:
            reliable = np.isfinite(keypoints[i]).all(axis=1) & (keypoints[i,:,2] >= .35)
            if reliable.sum() < 5:
                continue
            points[i] = interpolated_screen[i]; world[i] = interpolated_world[i]
            # Estimate image-to-body scale from the interpolated MP torso.
            pix = np.linalg.norm(points[i,11,:2] - points[i,23,:2])
            metric = np.linalg.norm(world[i,11,:2] - world[i,23,:2])
            scale = float(metric / pix) if pix > 1e-3 and metric > 1e-5 else 0.
            hip2d = np.mean(points[i,[23,24],:2], axis=0)
            hip3d = np.mean(world[i,[23,24],:2], axis=0)
            for yi, mi in mapping:
                if reliable[yi]:
                    points[i,mi,:2] = keypoints[i,yi,:2]
                    points[i,mi,3:5] = keypoints[i,yi,2]
                    if scale:
                        world[i,mi,:2] = hip3d + (keypoints[i,yi,:2] - hip2d) * scale
            observed[i] = True
            entries[i]['confidence'] = float(np.mean(keypoints[i,reliable,2]))
            entries[i]['flags'].extend(['yolo_2d_depth_interpolated','no_segmentation'])
        else:
            # Weak MP landmarks can gain a 2D location without claiming new depth.
            for yi, mi in mapping:
                kp = keypoints[i,yi]
                if np.isfinite(kp).all() and kp[2] >= .5 and points[i,mi,3:5].min() < .35:
                    points[i,mi,:2] = kp[:2]
                    points[i,mi,3:5] = kp[2]
                    entries[i]['flags'].append('weak_landmark_yolo_2d')
    return measured, True


def main():
    assets = next((p for p in CANDIDATES if all((p / f).is_file() for f in FILES)), None)
    if assets is None:
        raise FileNotFoundError('MediaPipe ONNX weights not found; set EXO_POSE_ASSETS or place both in stage2/assets')
    cv2.setNumThreads(2)
    detector = MPPersonDet(str(assets / FILES[0]), scoreThreshold=.45,
                           backendId=cv2.dnn.DNN_BACKEND_OPENCV, targetId=cv2.dnn.DNN_TARGET_CPU)
    pose = MPPose(str(assets / FILES[1]), confThreshold=.35,
                  backendId=cv2.dnn.DNN_BACKEND_OPENCV, targetId=cv2.dnn.DNN_TARGET_CPU)
    cap = cv2.VideoCapture(str(VIDEO))
    if not cap.isOpened():
        raise RuntimeError(f'Cannot open {VIDEO}')
    fps = cap.get(cv2.CAP_PROP_FPS)
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)); height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    if not math.isfinite(fps) or abs(fps - 30) > .05 or width <= 0 or height <= 0:
        raise ValueError(f'Unexpected input fps/dimensions: {fps}, {width}x{height}')
    points = np.full((56, 39, 5), np.nan, np.float32)
    world = np.full((56, 39, 3), np.nan, np.float32)
    masks = np.zeros((56, 270, 480), np.uint8)
    observed = np.zeros(56, bool)
    entries = []
    previous_center = None
    start = time.monotonic()
    try:
        for i in range(56):
            ok, frame = cap.read()
            if not ok:
                raise ValueError(f'Expected 56 frames, could read only {i}')
            candidates = detector.infer(frame)
            if len(candidates):
                with np.load(HERE / 'yolo.npz', allow_pickle=False) as selected_track:
                    track_box = selected_track['boxes'][i]
                target = ((track_box[:2] + track_box[2:]) * .5) / np.array([width, height])
                selected = min(candidates, key=lambda a: float(np.linalg.norm(detection_center(a, width, height) - target)))
                if np.linalg.norm(detection_center(selected, width, height) - target) > .3:
                    raise ValueError(f'No pose detector candidate near chosen track in frame {i}')
                center = detection_center(selected, width, height)
                distance = float(np.linalg.norm(center - previous_center)) if previous_center is not None else 0.
                found = pose.infer(frame, selected.copy()) if distance < .35 else None
            else:
                found = None
                distance = None
            flags = []
            if found is None:
                flags.append('pose_not_observed')
                entries.append({'box': None, 'confidence': 0., 'flags': flags})
                continue
            lm = np.asarray(found[1], dtype=np.float32)
            lm_world = np.asarray(found[2], dtype=np.float32)
            if lm.shape != (39, 5) or lm_world.shape != (39, 3) or not np.isfinite(lm).all() or not np.isfinite(lm_world).all():
                entries.append({'box': None, 'confidence': 0., 'flags': ['invalid_landmarks']})
                continue
            box = box_from_pose(lm, width, height)
            mask = np.asarray(found[3])
            if mask.shape != (height, width):
                flags.append('mask_shape_invalid')
            else:
                masks[i] = cv2.resize(mask, (480, 270), interpolation=cv2.INTER_NEAREST) > 0
                if not masks[i].any():
                    flags.append('mask_empty')
            if box is None:
                flags.append('box_unavailable')
            previous_center = center
            points[i] = lm; world[i] = lm_world; observed[i] = True
            conf = float(found[-1])
            if min(lm[2, 3:5].min(), lm[5, 3:5].min()) < .5:
                flags.append('eyes_uncertain')
            if distance is not None and distance > .15:
                flags.append('large_tracking_jump')
            entries.append({'box': box.tolist() if box is not None else None,
                            'confidence': conf, 'flags': flags})
            if i % 10 == 0:
                print(f'pose {i+1}/56', file=sys.stderr, flush=True)
    finally:
        cap.release()
    if len(entries) != 56 or not observed.any():
        raise ValueError('No valid pose track')
    mp_observed, yolo_used = fuse_yolo(points, world, masks, observed, entries, width, height)
    np.savez_compressed(HERE / 'pose.npz', landmarks=points, landmarks_world=world,
                        masks=masks, observed=observed, mp_observed=mp_observed, width=width, height=height, fps=fps)
    metrics = {'frames': 56, 'observed_frames': int(observed.sum()),
               'mask_frames': int(np.any(masks, axis=(1, 2)).sum()),
               'mp_observed_frames': int(mp_observed.sum()), 'yolo_used': yolo_used,
               'eye_uncertain_frames': sum('eyes_uncertain' in e['flags'] for e in entries),
               'elapsed_seconds': time.monotonic() - start,
               'method': 'experimental MediaPipe ONNX, local; world landmarks are relative, not Pi3X world',
               'assets': str(assets)}
    (HERE / 'tracks.json').write_text(json.dumps({'fps': fps, 'frames': entries, 'metrics': metrics},
                                                indent=2, allow_nan=False), encoding='utf-8')
    print(json.dumps({'status': 'ok', **metrics}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
