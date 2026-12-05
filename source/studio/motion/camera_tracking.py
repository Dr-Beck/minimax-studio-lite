"""Translate a staged shot with the subject without changing its framing."""

def follow_offset(initial_hip, current_hip):
    return (current_hip[0] - initial_hip[0], 0.0,
            current_hip[2] - initial_hip[2])


def default_hip_frame(name, follow, points, frame):
    # Unspecified legacy mode follows, explicit False fixes the main camera.
    return 0 if name == 'main' and follow is False and not points else frame
