"""Explicit SDR transforms around the RTX worker's gamma-2.2 RGB contract."""

from .storage import StudioError


def _signal(stream):
    # Historical Studio H3 MP4s use FFmpeg's untagged RGB->YUV default (601).
    # A frame being HD does not make its encoded matrix BT.709.
    rgb=str(stream.get('pix_fmt','')).startswith(('rgb','bgr','gbr'))
    matrix=stream.get('color_space')
    if matrix in (None,'unknown','unspecified'):matrix='gbr' if rgb else 'smpte170m'
    primaries=stream.get('color_primaries')
    if primaries in (None,'unknown','unspecified'):primaries='bt709'
    transfer=stream.get('color_transfer')
    if transfer in (None,'unknown','unspecified'):transfer='bt709'
    if matrix not in ('gbr','bt709','smpte170m','bt470bg','bt2020nc') or primaries not in ('bt709','smpte170m','bt470bg','bt2020') or transfer not in ('bt709','smpte170m','bt470m','bt470bg','iec61966-2-1'):
        raise StudioError('Неподдерживаемый цветовой профиль SDR-вставки.',409)
    value=stream.get('color_range')
    full=value in ('pc','jpeg') or (value not in ('tv','mpeg') and rgb)
    return matrix,primaries,transfer,'full' if full else 'limited'


def rtx_input_filter(stream):
    matrix,primaries,transfer,level=_signal(stream)
    return (f'zscale=matrixin={matrix}:primariesin={primaries}:transferin={transfer}:rangein={level}:'
            'matrix=gbr:primaries=bt709:transfer=bt470m:range=full,format=gbrp,format=rgba')


def rtx_output_filter(destination):
    matrix,primaries,transfer,level=_signal(destination)
    if matrix=='gbr':raise StudioError('Сборка полного ролика требует видеоматрицу YUV.',409)
    return ('format=gbrp,zscale=matrixin=gbr:primariesin=bt709:transferin=bt470m:rangein=full:'
            f'matrix={matrix}:primaries={primaries}:transfer={transfer}:range={level},format=yuv420p')


def display_rgb_filter(stream, *, rtx_rgb=False):
    matrix,primaries,transfer,level = ('gbr','bt709','bt470m','full') if rtx_rgb else _signal(stream)
    return (f'format=gbrp,zscale=matrixin={matrix}:primariesin={primaries}:transferin={transfer}:rangein={level}:'
            'matrix=gbr:primaries=bt709:transfer=bt709:range=full,format=rgb24') if rtx_rgb else (
            f'zscale=matrixin={matrix}:primariesin={primaries}:transferin={transfer}:rangein={level}:'
            'matrix=gbr:primaries=bt709:transfer=bt709:range=full,format=gbrp,format=rgb24')


def matched_output_filter(stream, destination, parameters, *, rtx_rgb=False):
    import math
    if (not isinstance(parameters,list) or len(parameters)!=7 or
            any(type(v) not in (float,int) or not math.isfinite(v) for v in parameters)):
        raise StudioError('Некорректные параметры автокоррекции цвета.',409)
    bounds=[(.7,1.4)]+[(.8,1.2)]*3+[(-.06,.06)]*3
    if any(not lo<=v<=hi for v,(lo,hi) in zip(parameters,bounds)):
        raise StudioError('Поправка цвета выходит за допустимые пределы.',409)
    p=parameters
    expressions=[f"{name}='clip(255*({p[1+c]:.10f}*pow(val/255,{p[0]:.10f})+({p[4+c]:.10f})),0,255)'"
                 for c,name in enumerate('rgb')]
    matrix,primaries,transfer,level=_signal(destination)
    if matrix=='gbr':raise StudioError('Для автокоррекции нужен исходник YUV.',409)
    return (display_rgb_filter(stream,rtx_rgb=rtx_rgb)+',lutrgb='+':'.join(expressions)+
            ',format=gbrp,zscale=matrixin=gbr:primariesin=bt709:transferin=bt709:rangein=full:'+
            f'matrix={matrix}:primaries={primaries}:transfer={transfer}:range={level},format=yuv420p')
