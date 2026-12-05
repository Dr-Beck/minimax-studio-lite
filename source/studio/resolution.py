"""Pixel budget, rounded to H3 spatial multiples of 32."""
import math
import re
from .storage import StudioError

def aspect_pair(aspect):
    if not isinstance(aspect, str) or not re.fullmatch(r'[1-9][0-9]{0,4}:[1-9][0-9]{0,4}', aspect):
        raise StudioError('Формат кадра: положительные ширина:высота, например 3:4.')
    a, b = map(int, aspect.split(':'))
    if not .25 <= a / b <= 4:
        raise StudioError('Пропорции кадра должны быть между 1:4 и 4:1.')
    return a, b


def image_aspect(width, height):
    divisor = math.gcd(width, height)
    value = f'{width // divisor}:{height // divisor}'
    aspect_pair(value)
    return value


def matches_aspect(width, height, aspect):
    a, b = aspect_pair(aspect)
    # At most two pixels of integer image rounding, not a percentage stretch.
    return width > 0 and height > 0 and abs(width - height * a / b) <= max(2, 2 * a / b)


def dimensions(aspect, megapixels):
    a,b = aspect_pair(aspect)
    ratio=a/b
    snap=lambda n: max(32,math.floor(n/32+.5)*32)
    return snap(math.sqrt(megapixels*1000000*ratio)),snap(math.sqrt(megapixels*1000000/ratio))


def project_dimensions(project):
    """Explicit Motion presets preserve exact proportions on H3's 32-pixel grid."""
    aspect = project['aspect_ratio']
    mp = project.get('resolution_mp', .6)
    if project.get('motion_exact_aspect') == aspect:
        a, b = aspect_pair(aspect)
        divisor = math.gcd(a, b)
        a, b = a // divisor, b // divisor
        if max(a, b) <= 21:
            unit = max(32, round(math.sqrt(mp * 1000000 / (a * b)) / 32) * 32)
            return a * unit, b * unit
    return dimensions(aspect, mp)
