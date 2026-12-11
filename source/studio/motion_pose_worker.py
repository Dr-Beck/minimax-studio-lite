"""CPU-only offline landmark extraction in the bundled H3 Python environment."""
import argparse
import json
import math
import sys
from pathlib import Path

import cv2

ASSETS = Path(__file__).with_name('motion_pose_assets')
sys.path.insert(0, str(ASSETS))
from mp_persondet import MPPersonDet
from mp_pose import MPPose

NAMES = ('nose', 'left_eye_inner', 'left_eye', 'left_eye_outer', 'right_eye_inner',
         'right_eye', 'right_eye_outer', 'left_ear', 'right_ear', 'mouth_left',
         'mouth_right', 'left_shoulder', 'right_shoulder', 'left_elbow', 'right_elbow',
         'left_wrist', 'right_wrist', 'left_pinky', 'right_pinky', 'left_index',
         'right_index', 'left_thumb', 'right_thumb', 'left_hip', 'right_hip',
         'left_knee', 'right_knee', 'left_ankle', 'right_ankle', 'left_heel',
         'right_heel', 'left_foot_index', 'right_foot_index')
LIMBS = (11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32)


def quality(found, width, height):
    """Prefer supported limb landmarks and reject grossly implausible arm segments."""
    if found is None:
        return -1
    points = found[1]
    for shoulder, elbow, wrist in ((11, 13, 15), (12, 14, 16)):
        for a, b in ((shoulder, elbow), (elbow, wrist)):
            if min(points[a][3], points[b][3]) >= .65:
                dx = (points[a][0] - points[b][0]) / width
                dy = (points[a][1] - points[b][1]) / height
                if math.hypot(dx, dy) > .75:
                    return -1
    return sum(float(points[i][3] * points[i][4]) for i in LIMBS)


def estimate(pose, frame, selected):
    pose.PERSON_BOX_PRE_ENLARGE_FACTOR = 1
    first = pose.infer(frame, selected.copy())
    if first is None or any(min(first[1][i][3:5]) < .65 for i in (13, 14, 15, 16)):
        pose.PERSON_BOX_PRE_ENLARGE_FACTOR = 1.25
        second = pose.infer(frame, selected.copy())
        if quality(second, frame.shape[1], frame.shape[0]) > quality(first, frame.shape[1], frame.shape[0]):
            return second, 1.25
    return first, 1


def extract(path, sample_fps, tail_seconds=None, assets_dir=ASSETS):
    cv2.setNumThreads(2)
    person = MPPersonDet(str(assets_dir / 'person_detection_mediapipe_2023mar.onnx'),
                         scoreThreshold=.5, backendId=cv2.dnn.DNN_BACKEND_OPENCV,
                         targetId=cv2.dnn.DNN_TARGET_CPU)
    pose = MPPose(str(assets_dir / 'pose_estimation_mediapipe_2023mar.onnx'),
                  confThreshold=.5, backendId=cv2.dnn.DNN_BACKEND_OPENCV,
                  targetId=cv2.dnn.DNN_TARGET_CPU)
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise ValueError('video_unreadable')
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not math.isfinite(fps) or fps <= 0:
        raise ValueError('video_fps_unavailable')
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    start = max(0, total_frames - math.ceil(tail_seconds * fps)) if tail_seconds and total_frames > 0 else 0
    if start:
        cap.set(cv2.CAP_PROP_POS_FRAMES, start)
    samples, index, next_time = [], start, start / fps
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            time = index / fps
            index += 1
            if time + .5 / fps < next_time and not (tail_seconds and total_frames > 0 and index == total_frames):
                continue
            next_time += 1 / sample_fps
            detections = person.infer(frame)
            sample = {'time': round(time, 4), 'landmarks': {}}
            if len(detections):
                selected = max(detections, key=lambda item: float(item[-1])).copy()
                found, roi_scale = estimate(pose, frame, selected)
                if found is not None:
                    sample['roi_scale'] = roi_scale
                    sample['pose_confidence'] = round(float(found[-1]), 4)
                    for name, point, world in zip(NAMES, found[1][:33], found[2][:33]):
                        x, y, z, visibility, presence = (float(v) for v in point)
                        if all(math.isfinite(v) for v in (x, y, z, visibility, presence)):
                            sample['landmarks'][name] = {
                                'x': round(x / width, 5), 'y': round(y / height, 5),
                                'z': round(z / width, 5), 'visibility': round(visibility, 4),
                                'presence': round(presence, 4),
                            }
                            if all(math.isfinite(float(v)) for v in world):
                                sample['landmarks'][name]['world'] = [round(float(v), 5) for v in world]
            samples.append(sample)
    finally:
        cap.release()
    if not samples or not any(s['landmarks'] for s in samples):
        return {'status': 'unavailable', 'reason': 'no_pose_detected'}
    return {'schema': 'studio.motion_anchors.v1', 'status': 'ok',
            'source_fps': fps, 'sample_fps': sample_fps, 'width': width, 'height': height,
            'duration': index / fps, 'samples': samples}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('video')
    parser.add_argument('--fps', type=float, default=2)
    parser.add_argument('--tail-seconds', type=float)
    parser.add_argument('--assets-dir', type=Path, default=ASSETS)
    args = parser.parse_args()
    try:
        if not 0 < args.fps <= 30:
            raise ValueError('invalid_sample_fps')
        if args.tail_seconds is not None and not 0 < args.tail_seconds <= 10:
            raise ValueError('invalid_tail_seconds')
        print(json.dumps(extract(args.video, args.fps, args.tail_seconds, args.assets_dir), ensure_ascii=False, allow_nan=False))
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        print(json.dumps({'status': 'unavailable', 'reason': type(exc).__name__}))
