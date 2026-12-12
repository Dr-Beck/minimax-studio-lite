"""Casual Exo2Ego resolution.py and stages.py geometry, in (width, height) order."""
from fractions import Fraction
from math import isfinite, radians, tan
import os


MIN_SIDE = 384
SIZE_STEP = 64
MAX_PIXELS = 640 * 640
VALID_SIZES = tuple(
    (width, height)
    for width in range(MIN_SIDE, MAX_PIXELS // MIN_SIDE + 1, SIZE_STEP)
    for height in range(MIN_SIDE, MAX_PIXELS // width + 1, SIZE_STEP)
    if 9 * max(width, height) <= 16 * min(width, height)
)


def output_dimensions(size) -> tuple[int, int]:
    """Validate an explicit pair or a legacy square, without rounding the request."""
    if isinstance(size, (list, tuple)):
        if len(size) != 2:
            raise ValueError('Укажите ширину и высоту кадра в пикселях.')
        width, height = size
    else:
        width = height = size
    if (width, height) in VALID_SIZES:
        return int(width), int(height)
    if not all(type(v) is int or (type(v) is float and isfinite(v)) for v in (width, height)):
        raise ValueError('Укажите ширину и высоту кадра в пикселях, например 512 × 512.')
    width, height = Fraction(width), Fraction(height)
    w, h = min(VALID_SIZES, key=lambda pair: (pair[0] - width) ** 2 + (pair[1] - height) ** 2)
    raise ValueError(f'Этот размер кадра не поддерживается. Ближайший доступный размер — {w} × {h} пикс.')


def worker_size():
    return output_dimensions((int(os.environ.get('EXO_OUTPUT_WIDTH', 640)),
                              int(os.environ.get('EXO_OUTPUT_HEIGHT', 640))))


def conditioning_sizes(size):
    width, height = output_dimensions(size)
    half = width // 2, height // 2
    return dict(exo=(896, 512), prior=(width, height), body4d=half, lattice=half)


def latent_shape(size):
    """The VAE maps a 56-frame window to 17 time steps, with 16× spatial compression."""
    width, height = size
    return 24, 17, height // 16, width // 16


def ego_intrinsics(size):
    """Horizontal FOV is 100 degrees, with square pixels even on rectangular frames."""
    width, height = size
    focal = width / (2 * tan(radians(100) / 2))
    return ((focal, 0, (width - 1) / 2), (0, focal, (height - 1) / 2), (0, 0, 1.))
