"""Transfer POV rotations between independent Pi3X reconstructions of the same frames."""
import numpy as np


def _rotations(matrices):
    """Project small floating-point errors in Pi3X rotations back onto SO(3)."""
    rotations = np.asarray(matrices[:, :3, :3], dtype=np.float64)
    if not np.isfinite(rotations).all() or np.any(np.linalg.det(rotations) <= 0):
        raise ValueError('Некорректная ориентация камеры POV.')
    u, _, vt = np.linalg.svd(rotations)
    return u @ vt


def ego_to_source(cameras, source_poses):
    """Local axes of the wearer in the *observing camera* at each timestamp."""
    return _rotations(source_poses).transpose(0, 2, 1) @ cameras[:, :3, :3]


def overlap_rotations(path, overlap, source_poses):
    with np.load(path, allow_pickle=False) as previous:
        if 'ego_to_source' not in previous:
            raise ValueError('В предыдущей проекции нет ориентации исходной камеры. Пересчитайте проекцию.')
        relative = previous['ego_to_source']
    if relative.shape != (len(source_poses), 3, 3) or not 1 <= overlap < len(relative):
        raise ValueError('Кадры предыдущей проекции не совпадают с окном POV.')
    # Each source frame has its own pose. A single world-to-world transform
    # would preserve reconstruction drift instead of aligning all shared frames.
    return _rotations(source_poses[:overlap]) @ _rotations(relative[-overlap:])


def continue_rotations(rotations, shared):
    """Match the overlap exactly, continue its final turn, then ease out over 0.4 s."""
    n = len(shared)
    rotations[:n] = shared
    turn = shared[-1] @ shared[-2].T if n > 1 else np.eye(3)
    correction = (turn @ shared[-1]) @ rotations[n].T
    # The rotation axis is the unit eigenvector with eigenvalue 1. Unlike
    # dividing by sin(angle), this is stable even for a half turn.
    axis = np.linalg.eigh(correction + correction.T)[1][:, -1]
    x, y, z = axis
    cross = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    angle = np.arctan2(np.sum(cross * correction), np.trace(correction) - 1)
    for i in range(n, min(n + 12, len(rotations))):
        t = (i - n) / 12
        a = angle * (1 - t*t*(3 - 2*t))
        delta = np.eye(3) + np.sin(a) * cross + (1 - np.cos(a)) * (cross @ cross)
        rotations[i] = delta @ rotations[i]
