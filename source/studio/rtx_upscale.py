"""Lossless short-clip RTX derivative for local splice encoding."""
from __future__ import annotations

import hashlib
import json
import subprocess
from fractions import Fraction
from pathlib import Path

from .media_inputs import check_media_cancel, probe
from .rtx_native import RTXSession, probe_vsr
from .storage import StudioError, atomic_json, read_json
from .color_pipeline import rtx_input_filter


class PipeReader:
    def __init__(self, stream): self.stream = stream
    def read(self, size): return self.stream.read(size)


def file_sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(8*1024*1024),b''):
            digest.update(block)
    return digest.hexdigest()


def upscale_patch(root, patch, output, rect, width, height, *, quality=4, ordinal=0, gpu_uuid=None,
                  cancelled=None, session_factory=RTXSession, capability_probe=probe_vsr):
    """Crop H3 padding, apply VSR to exact dimensions, retain frame PTS in FFV1.

    The original H3 MP4 remains untouched and continues to own generated audio.
    """
    import av
    import numpy as np
    root, patch, output = Path(root), Path(patch), Path(output)
    if not patch.is_file() or output.suffix.lower() != '.mkv':
        raise StudioError('Нужен готовый H3-дубль и локальная lossless-производная.',409)
    x,y,cw,ch = (int(rect[key]) for key in ('x','y','width','height'))
    if min(cw,ch,width,height) < 2 or min(x,y) < 0 or width < cw or height < ch:
        raise StudioError('Неверная область H3 или целевой размер RTX.',409)
    source = probe(patch, cancelled=cancelled)
    stream = next(s for s in source['streams'] if s.get('codec_type')=='video')
    if x+cw > int(stream['width']) or y+ch > int(stream['height']):
        raise StudioError('Область H3 выходит за границы дубля.',409)
    if stream.get('color_transfer') in ('smpte2084','arib-std-b67'):
        raise StudioError('HDR-вставка не поддерживается RTX-режимом SDR.',409)
    spec = {'source_sha256':file_sha(patch),'rect':[x,y,cw,ch], 'size':[width,height],
            'quality':quality,'ordinal':ordinal,'runtime':'RTX Video SDK VSR 1','color_schema':2}
    if gpu_uuid:spec['gpu_uuid']=gpu_uuid
    receipt = output.with_suffix('.rtx.json')
    if output.is_file() and receipt.is_file():
        old = read_json(receipt)
        if old.get('spec') == spec and old.get('output_sha256') == file_sha(output):
            return old
    output.parent.mkdir(parents=True,exist_ok=True)
    partial = output.with_name(output.stem + '.partial.mkv')
    partial.unlink(missing_ok=True)
    caps = capability_probe(root,ordinal=ordinal,cancelled=cancelled,**({'gpu_uuid':gpu_uuid} if gpu_uuid else {}))
    if not caps['capabilities']['vsr'].get('available'):
        raise StudioError('RTX Video VSR недоступен; обычное масштабирование не подменит его.',409)
    color = rtx_input_filter(stream)
    decoder = subprocess.Popen([str(root/'runtime/bin/ffmpeg.exe'),'-hide_banner','-v','error',
                                '-nostdin','-i',str(patch),'-map','0:v:0','-an','-vf',
                                f'crop={cw}:{ch}:{x}:{y},{color}','-c:v','rawvideo','-pix_fmt','rgba',
                                '-fps_mode','passthrough','-enc_time_base','demux','-f','nut','pipe:1'],
                               stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                               creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    frames, first_pts, last_pts = 0, None, None
    try:
        with av.open(PipeReader(decoder.stdout),mode='r',format='nut') as decoded,\
             av.open(partial,'w',format='matroska') as saved,\
             session_factory(root,cw,ch,width,height,caps['luid'],quality=quality,cancelled=cancelled) as vsr:
            video = decoded.streams.video[0]
            output_video = saved.add_stream('ffv1',rate=video.average_rate or 24)
            output_video.width,output_video.height,output_video.pix_fmt = width,height,'bgr0'
            output_video.time_base = video.time_base
            output_video.codec_context.time_base = video.time_base
            for frame in decoded.decode(video):
                check_media_cancel(cancelled)
                if frame.pts is None or (last_pts is not None and frame.pts <= last_pts):
                    raise StudioError('H3-вставка имеет некорректные метки кадров.',409)
                rgba = frame.to_ndarray(format='rgba')
                if rgba.shape != (ch,cw,4):
                    raise StudioError('RTX-декодер изменил размер кадра.',409)
                pixels = vsr.process_frame(np.ascontiguousarray(rgba).tobytes())
                changed = av.VideoFrame.from_ndarray(np.frombuffer(pixels,dtype=np.uint8).reshape(height,width,4),format='rgba')
                changed = changed.reformat(format='bgr0')
                changed.pts = round(Fraction(frame.pts)*frame.time_base/output_video.time_base)
                changed.time_base = output_video.time_base
                for packet in output_video.encode(changed):saved.mux(packet)
                first_pts = frame.pts if first_pts is None else first_pts
                last_pts = frame.pts
                frames += 1
            for packet in output_video.encode():saved.mux(packet)
        stderr = decoder.stderr.read()
        if decoder.wait(timeout=10):
            raise StudioError('Декодирование H3 для RTX не завершилось: '+stderr.decode('utf8','replace')[-500:],409)
        if not frames:
            raise StudioError('В H3-вставке нет кадров для RTX.',409)
        check_media_cancel(cancelled)
        saved_info = probe(partial,cancelled=cancelled)
        saved_video = next(s for s in saved_info['streams'] if s.get('codec_type')=='video')
        if (int(saved_video['width']),int(saved_video['height'])) != (width,height):
            raise StudioError('RTX-вставка сохранилась в неправильном размере.',409)
        partial.replace(output)
        result = {'spec':spec,'output_sha256':file_sha(output),'frames':frames,
                  'first_pts':first_pts,'last_pts':last_pts,'output':output.name,
                  'color':'Source SDR matrix/range → full-range BT.709 RGB gamma 2.2 → FFV1 BGR0',
                  'input_filter':color,'output_transfer':'bt470m'}
        atomic_json(receipt,result)
        return result
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    finally:
        if decoder.poll() is None:
            decoder.terminate()
            try:decoder.wait(timeout=5)
            except subprocess.TimeoutExpired:decoder.kill();decoder.wait(timeout=5)
        decoder.stdout.close();decoder.stderr.close()
