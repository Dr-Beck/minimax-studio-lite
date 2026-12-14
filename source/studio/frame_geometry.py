"""Deterministic endpoint preparation. Never stretch or pretend to outpaint."""
from pathlib import Path
import struct
import tempfile

from .resolution import aspect_pair, image_aspect, matches_aspect
from .storage import StudioError


def png_size(content):
    if content[:8] != b'\x89PNG\r\n\x1a\n':
        raise StudioError('Не удалось подготовить PNG первого/последнего кадра.', 415)
    return struct.unpack('>II', content[16:24])


def prepare_frame(root, content, filename, aspect, fit):
    from .media_inputs import run_media, IMAGE_EXTENSIONS
    if fit not in ('source', 'reject', 'crop', 'pad'):
        raise StudioError('frame_fit: source, reject, crop или pad. Дорисовка фона — отдельная операция, pad добавляет поля.')
    if Path(filename).suffix.lower() not in IMAGE_EXTENSIONS:
        raise StudioError('Первый/последний кадр должен быть изображением.', 415)
    tmp = Path(root) / 'runtime/tmp'
    tmp.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='frame-', dir=tmp) as folder:
        folder = Path(folder)
        source, normalized = folder / ('input' + Path(filename).suffix.lower()), folder / 'normalized.png'
        source.write_bytes(content)
        # FFmpeg applies EXIF orientation before we measure the decoded canvas.
        run_media(['ffmpeg.exe', '-v', 'error', '-nostdin', '-i', source, '-frames:v', '1', '-update', '1', normalized], root=root)
        pixels = normalized.read_bytes()
        width, height = png_size(pixels)
        if not 0 < width <= 16384 or not 0 < height <= 16384 or width * height > 64000000:
            raise StudioError('Изображение слишком большое: максимум 64 мегапикселя.', 415)
        source_aspect = image_aspect(width, height)
        target = source_aspect if fit == 'source' else aspect
        a, b = aspect_pair(target)
        matched = matches_aspect(width, height, target)
        if not matched and fit == 'reject':
            raise StudioError(f'Кадр {width}×{height} ({source_aspect}) не соответствует {target}. Выберите frame_fit=source, либо явно crop/pad. Растягивание запрещено.', 409)
        geometry = {'version': 1, 'fit': fit, 'source_width': width, 'source_height': height,
                    'source_aspect': source_aspect, 'target_aspect': target, 'generated_background': False}
        if matched:
            if fit == 'crop':
                geometry['crop'] = dict(x=0.0, y=0.0, w=1.0, h=1.0)
            return pixels, target, geometry
        ratio = a / b
        w = min(width, height * ratio) if fit == 'crop' else max(width, height * ratio)
        h = w / ratio
        factor = min(1, 4096 / max(w, h))
        w, h = max(1, round(w * factor)), max(1, round(h * factor))
        if fit == 'crop':
            # Match scale=increase rounding, then use the exact same pixel origin in the
            # filter and in the receipt. Coordinates are relative to the oriented image.
            sw = max(w, (h * width + height // 2) // height)
            sh = max(h, (w * height + width // 2) // width)
            left, top = (sw - w) // 2, (sh - h) // 2
            geometry['crop'] = dict(x=left / sw, y=top / sh, w=w / sw, h=h / sh)
            geometry.update(output_width=w, output_height=h)
            policy = f'scale={sw}:{sh},crop={w}:{h}:{left}:{top}:exact=1'
        else:
            policy = f'scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black'
        prepared = folder / 'prepared.png'
        run_media(['ffmpeg.exe', '-v', 'error', '-nostdin', '-i', normalized, '-vf', policy + ',setsar=1',
                   '-frames:v', '1', '-update', '1', prepared], root=root)
        return prepared.read_bytes(), target, geometry
