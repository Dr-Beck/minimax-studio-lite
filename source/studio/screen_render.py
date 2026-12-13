"""FFmpeg compositor for a project-owned screen replacement render."""
from pathlib import Path
import math
import re
import uuid
from fractions import Fraction

from .media_inputs import run_media
from .screen_geometry import interpolate, mask_filter, perspective_filter, validate_keyframes
from .storage import StudioError


def _mapped_rows(rows, width, height, intro_width, intro_height):
    scale = min(width/intro_width, height/intro_height)
    sw = min(width, max(2, 2*round(intro_width*scale/2)))
    sh = min(height, max(2, 2*round(intro_height*scale/2)))
    px, py = (width-sw)//2, (height-sh)//2
    mapped = [{'time': row['time'], 'polygon': [[(x*sw+px)/width, (y*sh+py)/height] for x, y in row['polygon']]} for row in rows]
    return mapped, (sw, sh, px, py)


def filtergraph(*, width, height, fps, intro_duration, program_duration, play,
                screen, occlusion=None, intro_audio=True, program_audio=True,
                intro_gain=1, program_gain=1, occlusion_start=0, occlusion_end=None,
                intro_width=None, intro_height=None, external_mask=False,
                intro_audio_offset=0, program_audio_offset=0, corrected_screen=False):
    """Build one continuous output clock, with both source sounds preserved.

    The screen keys describe the actual video picture, not the phone bezel.
    Geometry is computed only on the opening segment; the full program is
    passed through after the intro. All output video and mixed audio are encoded.
    """
    if type(width) is not int or type(height) is not int or width <= 0 or height <= 0 or width % 2 or height % 2:
        raise StudioError('Размер результата должен быть положительным и чётным.')
    if not isinstance(fps, str) or not re.fullmatch(r'\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)?', fps) or any(float(x) == 0 for x in fps.split('/')):
        raise StudioError('Укажите частоту кадров результата, например 24 или 48000/1001.')
    for value in (intro_duration, program_duration, play, intro_gain, program_gain, occlusion_start):
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise StudioError('Время и громкость должны быть неотрицательными числами.')
    if not intro_duration or not program_duration or play >= intro_duration:
        raise StudioError('Время Play должно быть внутри заставки; оба видео должны иметь длительность.')
    if any(type(v) not in (int,float) or not math.isfinite(v) for v in (intro_audio_offset,program_audio_offset)):
        raise StudioError('Не удалось определить положение звуковой дорожки.')
    if occlusion_end is not None and (type(occlusion_end) not in (int, float) or not math.isfinite(occlusion_end) or not occlusion_start < occlusion_end <= intro_duration):
        raise StudioError('Конец перекрытия должен быть после начала и внутри заставки.')
    screen = validate_keyframes(screen, intro_duration, corners=True)
    if occlusion:
        if not isinstance(occlusion, list):
            raise StudioError('Перекрытия должны быть списком контуров с ключевыми кадрами.')
        tracks = [occlusion] if isinstance(occlusion[0], dict) else occlusion
        if not isinstance(tracks, list) or any(not isinstance(track, list) for track in tracks):
            raise StudioError('Перекрытия должны быть списком контуров с ключевыми кадрами.')
        occlusion = [validate_keyframes(track, intro_duration) for track in tracks]
    duration = max(intro_duration, play + program_duration)
    iw, ih = intro_width or width, intro_height or height
    if type(iw) is not int or type(ih) is not int or iw <= 0 or ih <= 0:
        raise StudioError('Неизвестный размер заставки.')
    screen, (sw, sh, px, py) = _mapped_rows(screen, width, height, iw, ih)
    if occlusion:
        occlusion = [_mapped_rows(track, width, height, iw, ih)[0] for track in occlusion]
    # Retain source aspect with letterboxing in the selected output format.
    geometry = f'scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1'
    background_geometry = f'scale={sw}:{sh},pad={width}:{height}:{px}:{py},setsar=1'
    stages = [
        f'[0:v]fps={fps},{background_geometry},setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration={duration}[background]',
        (f'[1:v]fps={fps},{geometry},setpts=PTS-STARTPTS[full0];[3:v]fps={fps},{geometry},setpts=PTS-STARTPTS[screen0]' if corrected_screen else f'[1:v]fps={fps},{geometry},setpts=PTS-STARTPTS,split=2[full0][screen0]'),
        f'[screen0]trim=duration={intro_duration-play}'+('[warp0]' if external_mask else ',split=2[warp0][mask0]'),
        f'[warp0]{perspective_filter(screen, fps, play)},format=yuv420p[warp]',
        '[2:v]format=gray[alpha]' if external_mask else f'[mask0]{mask_filter(screen, occlusion, fps, play, occlusion_start, occlusion_end)}[alpha]',
        f'[warp][alpha]alphamerge,setpts=PTS+({play})/TB[screen]',
        f'[full0]setpts=PTS+({play})/TB[full]',
        f"[background][screen]overlay=eof_action=pass:enable='lt(t,{intro_duration})'[intro]",
        f"[intro][full]overlay=eof_action=pass:enable='gte(t,{intro_duration})'[vout]",
    ]
    audio = []
    def prepare_audio(label, offset, gain, extra_delay=0):
        trim = f'atrim=start={-offset},' if offset < 0 else ''
        delay = round((max(0, offset)+extra_delay)*48000)
        return f'{label}{trim}asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,volume={gain},adelay={delay}S:all=1,apad=whole_dur={duration}'
    if intro_audio:
        stages.append(prepare_audio('[0:a:0]',intro_audio_offset,intro_gain)+'[ia]')
        audio.append('[ia]')
    if program_audio:
        stages.append(prepare_audio('[1:a:0]',program_audio_offset,program_gain,play)+'[pa]')
        audio.append('[pa]')
    if audio:
        if len(audio) == 2:
            stages.append(''.join(audio) + 'amix=inputs=2:duration=longest:normalize=0[aout]')
        else:
            stages.append(audio[0] + 'anull[aout]')
    return ';'.join(stages), duration, bool(audio)


def _fill_polygon(image, polygon, value):
    height, width = image.shape
    points = [(x*width, y*height) for x, y in polygon]
    ymin = max(0, math.floor(min(p[1] for p in points)))
    ymax = min(height, math.ceil(max(p[1] for p in points)))
    for y in range(ymin, ymax):
        scan = y + .5
        crossings = []
        for i, (x1, y1) in enumerate(points):
            x2, y2 = points[(i+1) % len(points)]
            if (y1 > scan) != (y2 > scan):
                crossings.append(x1 + (x2-x1)*(scan-y1)/(y2-y1))
        crossings.sort()
        for left, right in zip(crossings[::2], crossings[1::2]):
            x0 = max(0, math.ceil(left-.5)); x1 = min(width, math.ceil(right-.5))
            if x1 > x0: image[y, x0:x1] = value


def write_mask(path, options, cancelled=None):
    """Rasterise only the short intro interval, once per frame, not per pixel expression."""
    import numpy as np
    from .media_inputs import check_media_cancel
    width, height = options['width'], options['height']
    iw, ih = options.get('intro_width') or width, options.get('intro_height') or height
    screen = _mapped_rows(options['screen'], width, height, iw, ih)[0]
    raw = options.get('occlusion') or []
    tracks = ([raw] if raw and isinstance(raw[0], dict) else raw)
    tracks = [_mapped_rows(track, width, height, iw, ih)[0] for track in tracks]
    rate = float(Fraction(options['fps']))
    play = options['play']
    count = max(1, math.ceil((options['intro_duration']-play)*rate))
    with Path(path).open('xb') as output:
        for frame in range(count):
            check_media_cancel(cancelled)
            clock = play+frame/rate
            mask = np.zeros((height, width), dtype=np.uint8)
            _fill_polygon(mask, interpolate(screen, clock), 255)
            if clock >= options.get('occlusion_start', 0) and (options.get('occlusion_end') is None or clock < options['occlusion_end']):
                for track in tracks: _fill_polygon(mask, interpolate(track, clock), 0)
            output.write(mask.tobytes())
    return count


def render(root, intro, program, output, *, cancelled=None, screen_program=None, **options):
    graph, duration, has_audio = filtergraph(**options, external_mask=True, corrected_screen=bool(screen_program))
    folder = Path(root) / 'runtime' / 'tmp'
    folder.mkdir(parents=True, exist_ok=True)
    graph_path = folder / ('screen-filter-' + uuid.uuid4().hex + '.txt')
    mask_path = folder / ('screen-mask-' + uuid.uuid4().hex + '.gray')
    try:
        write_mask(mask_path, options, cancelled)
        graph_path.write_text(graph, encoding='utf-8')
        args = ['ffmpeg.exe', '-y', '-v', 'error', '-i', intro, '-i', program,
                '-f','rawvideo','-pixel_format','gray','-video_size',f'{options["width"]}x{options["height"]}',
                '-framerate',options['fps'],'-i',mask_path]
        if screen_program:
            args += ['-i',screen_program]
        args += ['-/filter_complex', graph_path, '-map', '[vout]']
        if has_audio:
            args += ['-map', '[aout]', '-c:a', 'aac', '-b:a', '192k']
        args += ['-t', str(duration), '-c:v', 'libx264', '-preset', 'medium', '-crf', '18',
                 '-pix_fmt', 'yuv420p', '-movflags', '+faststart', output]
        run_media(args, root=root, timeout=max(1800, duration * 20), cancelled=cancelled)
    finally:
        graph_path.unlink(missing_ok=True)
        mask_path.unlink(missing_ok=True)
    return {'duration': duration, 'audio': 'mixed_aac' if has_audio else 'none',
            'width': options['width'], 'height': options['height'], 'fps': options['fps']}
