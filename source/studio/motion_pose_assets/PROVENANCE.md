# Offline pose models

Source: [OpenCV Zoo](https://github.com/opencv/opencv_zoo), commit
`48b10fa505aeb51fbd127fc60a5c660040e823b7`.

- `person_detection_mediapipe_2023mar.onnx` and `mp_persondet.py`: `models/person_detection_mediapipe/`.
- `pose_estimation_mediapipe_2023mar.onnx` and `mp_pose.py`: `models/pose_estimation_mediapipe/`.

Both upstream directories state that all their files are under Apache-2.0;
the license is included alongside them. These files use ONNX Runtime locally,
not the MediaPipe Tasks service. The estimator returns predicted keypoints,
visibility and presence; predictions may be wrong or absent.

Local changes to both Python modules: ONNX Runtime CPU replaces OpenCV DNN,
and Python reads model bytes to support non-ASCII Windows paths. The detector
output order is explicitly adjusted to the original post-processing contract.
ONNX Runtime intra-op workers are limited to two to reduce CPU contention.
