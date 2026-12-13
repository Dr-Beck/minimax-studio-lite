"""Conservative MP4 H.264 splice with source packet preservation."""
from __future__ import annotations

import hashlib
from fractions import Fraction
from pathlib import Path

from .media_inputs import check_media_cancel, probe, run_media
from .storage import StudioError


def _seconds(packet):
    return Fraction(packet.pts) * packet.time_base


def _idr(packet, length_size):
    data = memoryview(bytes(packet))
    cursor = 0
    while cursor + length_size <= len(data):
        length = int.from_bytes(data[cursor:cursor+length_size], 'big')
        cursor += length_size
        if not length or cursor + length > len(data):return False
        if data[cursor] & 31 == 5:return True
        cursor += length
    return False


def _qp_candidate(extradata):
    """Read AVC PPS initial QP; usable as an x264 CRF candidate, never proof."""
    try:
        pos = 6
        count = extradata[5] & 31
        for _ in range(count):
            size = int.from_bytes(extradata[pos:pos+2],'big');pos += size+2
        pps_count = extradata[pos];pos += 1
        if pps_count != 1:return None
        size = int.from_bytes(extradata[pos:pos+2],'big');pos += 2
        nal = extradata[pos:pos+size]
        if not nal or nal[0] & 31 != 8:return None
        # Remove emulation-prevention bytes from RBSP.
        rbsp = bytearray();zeros = 0
        for value in nal[1:]:
            if zeros == 2 and value == 3:zeros = 0;continue
            rbsp.append(value);zeros = zeros+1 if value == 0 else 0
        bits = ''.join(f'{b:08b}' for b in rbsp);cursor = 0
        def take(n):
            nonlocal cursor
            value = int(bits[cursor:cursor+n],2);cursor += n
            return value
        def ue():
            nonlocal cursor
            zeros = 0
            while bits[cursor] == '0':zeros += 1;cursor += 1
            cursor += 1
            return (1<<zeros)-1 + (take(zeros) if zeros else 0)
        def se():
            code = ue()
            return -(code//2) if code % 2 == 0 else (code+1)//2
        ue();ue();take(1);take(1)
        if ue():return None  # FMO PPS is outside this algorithm.
        ue();ue();take(1);take(2)
        candidate = 26+se()
        return candidate if 0 <= candidate <= 51 else None
    except (IndexError,ValueError):
        return None


def plan_boundary_splice(source, start, end, *, max_encode_seconds=45, cancelled=None):
    """Plan a closed-IDR island without imposing a CFR grid.

    JSON-safe packet_times are in source time_base ticks, in decode order.
    Encoding uses no B frames; the mux assigns the source decode slots only
    after proving that this presentation order fits those slots.
    """
    import av
    if not 0 <= start < end:
        raise StudioError('Некорректный интервал склейки.',409)
    details = probe(source,cancelled=cancelled)
    streams = details['streams']
    videos = [s for s in streams if s.get('codec_type') == 'video']
    if len(videos) != 1 or any(s.get('codec_type') not in ('video','audio') for s in streams):
        raise StudioError('Для склейки по границе нужен один видеопоток и только аудиодополнительные дорожки.',409)
    info = videos[0]
    if (info.get('codec_name') != 'h264' or info.get('pix_fmt') != 'yuv420p'
            or info.get('field_order') not in (None,'progressive','unknown')
            or info.get('sample_aspect_ratio') not in (None,'N/A','0:1','1:1')
            or info.get('color_transfer') in ('smpte2084','arib-std-b67')
            or any(int(s.get('rotation',0)) for s in info.get('side_data_list',[]))):
        raise StudioError('Для склейки по границе нужен прогрессивный SDR H.264 yuv420p с квадратным пикселем и без поворота.',409)
    with av.open(source) as c:
        v = c.streams.video[0]
        if c.format.name not in ('mov,mp4,m4a,3gp,3g2,mj2','mp4'):
            raise StudioError('Для склейки по границе нужен MP4.',409)
        config = v.codec_context.extradata
        if not config or config[0] != 1:
            raise StudioError('В исходнике нет конфигурации AVC/H.264.',409)
        length = (config[4] & 3)+1
        rows, keys = [], []
        for p in c.demux(v):
            check_media_cancel(cancelled)
            if p.dts is None:continue
            if p.pts is None or p.duration <= 0 or (rows and p.dts <= rows[-1][1]):
                raise StudioError('В исходнике нет длительности кадра или нарушен порядок меток декодирования.',409)
            rows.append([p.pts,p.dts,p.duration])
            if p.is_keyframe and _idr(p,length):keys.append(len(rows)-1)
        tb = v.time_base
        origin = Fraction(c.start_time or 0, 1_000_000)
        start_time = origin + Fraction(str(start))
        end_time = origin + Fraction(str(end))
        left = next((i for i in reversed(keys) if rows[i][0]*tb <= start_time),None)
        # A leading audio-only gap is not a missing video GOP. The first IDR
        # safely starts the video island when the selection precedes it.
        if left is None and keys and keys[0] == 0 and rows[0][0]*tb > start_time:
            left = keys[0]
        right = next((i for i in keys if rows[i][0]*tb >= end_time),len(rows))
        if left is None or not rows:
            raise StudioError('Не найдена безопасная левая граница IDR.',409)
        lpts = rows[left][0]
        rpts = rows[right][0] if right < len(rows) else max(p+d for p,_,d in rows)
        island = rows[left:right]
        # Closed boundaries require decode partition == presentation partition.
        if (any(not lpts <= p < rpts for p,_,_ in island)
                or any(lpts <= p < rpts for p,_,_ in rows[:left]+rows[right:])
                or len({p for p,_,_ in island}) != len(island)):
            raise StudioError('Граница B-кадров выходит за пределы выбранного участка.',409)
        span = float((rpts-lpts)*tb)
        if span > min(45,max_encode_seconds) or left == 0 and right == len(rows):
            raise StudioError('Участок границы превышает допустимый размер частичного кодирования.',409)
        # ffprobe reports both stream duration and container origin to six
        # decimal places; their independent rounding can put the requested
        # endpoint just beyond the exact final packet by under two microseconds.
        if end_time-rpts*tb > Fraction(2,1_000_000):
            raise StudioError('Выбранный участок выходит за конец видео.',409)
        # bf=0 coded order is ascending PTS. Source DTS slots are reused, never
        # shifted. Negative composition offsets and suffix collisions are refused.
        pts = sorted(p for p,_,_ in island)
        if any(p < row[1] for p,row in zip(pts,island)):
            raise StudioError('Метки декодирования исходника не позволяют безопасно вставить участок без B-кадров.',409)
        return {'timestamp_mode':'source_slots_bf0','time_base':[tb.numerator,tb.denominator],
                'packet_times':island,'presentation_pts':pts,
                'left_dts':island[0][1],
                'right_dts':rows[right][1] if right < len(rows) else rows[-1][1]+rows[-1][2],
                'left':float(lpts*tb-origin),'right':float(rpts*tb-origin),'left_pts':lpts,
                'origin':[origin.numerator,origin.denominator],
                'encoded_seconds':span,'source_frames':len(rows),
                'source_duration':float(c.duration/1_000_000),
                'source_crf_candidate':_qp_candidate(config),
                'algorithm':'H264 source timestamp slots + closed IDR + independent SPS/PPS v3'}


def _packet_hash(digest, packet):
    """Hash bytes and exact rational times, independent of container tick base."""
    digest.update(bytes(packet))
    digest.update(str(tuple(Fraction(t)*packet.time_base for t in
                            (packet.pts,packet.dts,packet.duration))).encode('ascii'))


def plan_idr_interval(source, start, end, *, max_encode_seconds=45, cancelled=None):
    import av
    if not 0 <= start < end:
        raise StudioError('Участок правки выходит за время исходника.',409)
    with av.open(source) as container:
        if container.format.name not in ('mov,mp4,m4a,3gp,3g2,mj2','mp4') or len(container.streams.video) != 1:
            raise StudioError('Точная сборка пока поддерживает один H.264-поток в MP4.',409)
        video = container.streams.video[0]
        if container.start_time not in (None, 0):
            raise StudioError('Для этой временной шкалы требуется сборка с сохранением меток пакетов.',409)
        if video.codec_context.name != 'h264':
            raise StudioError('Точная сборка пока поддерживает только H.264 MP4.',409)
        details = probe(source,cancelled=cancelled)
        stream = next(s for s in details['streams'] if s.get('codec_type')=='video')
        if stream.get('pix_fmt') != 'yuv420p':
            raise StudioError(f"Точная сборка требует пиксельный формат yuv420p, а у исходника {stream.get('pix_fmt')}. Сохраните совместимую SDR-копию или дождитесь полного перекодирования.",409)
        if stream.get('field_order') not in (None,'progressive','unknown'):
            raise StudioError('Точная сборка требует прогрессивное видео без чересстрочности.',409)
        if stream.get('sample_aspect_ratio') not in (None,'N/A','0:1','1:1'):
            raise StudioError('Точная сборка требует квадратный пиксель (1:1).',409)
        if stream.get('color_transfer') in ('smpte2084','arib-std-b67'):
            raise StudioError('Точная сборка требует обычное SDR-видео, а исходник HDR.',409)
        if stream.get('avg_frame_rate') != stream.get('r_frame_rate'):
            raise StudioError(f"Точная сборка требует постоянную частоту кадров (CFR), а у исходника переменная: avg {stream.get('avg_frame_rate')} != r {stream.get('r_frame_rate')}. Сохраните CFR-копию или дождитесь полного перекодирования.",409)
        if any(int(side.get('rotation',0)) for side in stream.get('side_data_list',[])):
            raise StudioError('Точная сборка требует видео без поворота кадра.',409)
        if any(s.get('codec_type') not in ('video','audio') for s in details['streams']):
            raise StudioError('Точная сборка не поддерживает дополнительные дорожки (субтитры, данные). Уберите их или дождитесь полного перекодирования.',409)
        fps = Fraction(stream['avg_frame_rate'])
        step = Fraction(1,fps)/video.time_base
        if step.denominator != 1 or video.start_time not in (None,0):
            raise StudioError('У источника неподдерживаемая сетка времени кадров.',409)
        extradata = video.codec_context.extradata
        if not extradata or extradata[0] != 1:
            raise StudioError('У H.264 нет проверяемой конфигурации AVC.',409)
        length_size = (extradata[4] & 3) + 1
        left,right = None,None
        frames = 0
        idr_times = []
        minimum,maximum,total,squares,last_dts = None,None,0,0,None
        for packet in container.demux(video):
            check_media_cancel(cancelled)
            if packet.dts is None:continue
            frames += 1
            last_dts = packet.dts
            if packet.pts is None or packet.pts % int(step):
                raise StudioError('Для точной сборки нужен постоянный fps без пропусков кадров.',409)
            index = packet.pts//int(step)
            if index < 0:raise StudioError('У исходника есть отрицательные метки кадров.',409)
            minimum = index if minimum is None else min(minimum,index)
            maximum = index if maximum is None else max(maximum,index)
            total += index;squares += index*index
            if packet.is_keyframe and _idr(packet,length_size):
                timestamp = float(_seconds(packet))
                idr_times.append(timestamp)
                if timestamp <= start + 0.000001:
                    left = packet.dts, timestamp
                if timestamp >= end - 0.000001 and right is None:
                    right = packet.dts, timestamp
        if right is None and frames and last_dts is not None:
            # EOF is a safe boundary: no following GOP depends on this tail.
            right = (last_dts+int(step), float(frames*step*video.time_base))
        if left is None or right is None or right[1] < end-.000001:
            raise StudioError('Безопасных IDR-стыков вокруг выбранного участка нет.',409)
        if (minimum,maximum,total,squares) != (0,frames-1,frames*(frames-1)//2,
                                                frames*(frames-1)*(2*frames-1)//6):
            raise StudioError('Кадры исходника не образуют непрерывную CFR-сетку.',409)
        if right[1]-left[1] > max_encode_seconds:
            raise StudioError('GOP слишком длинная: пришлось бы кодировать больше допустимой области.',409)
        duration = float(container.duration / 1_000_000) if container.duration else 0
        if right[1]-left[1] >= duration - .000001:
            raise StudioError('Стыки охватывают весь ролик; полное перекодирование запрещено.',409)
        return {'left_dts':left[0],'right_dts':right[0], 'left':left[1], 'right':right[1],
                'encoded_seconds':right[1]-left[1], 'source_frames':frames,'source_duration':duration,
                'idr_spacing_seconds':idr_times[1]-idr_times[0] if len(idr_times)>1 else None,
                'source_crf_candidate':_qp_candidate(extradata),
                'algorithm':'H264 exact avc1 config + IDR boundary v1'}


def mux_matching_h264(source, island, output, plan, *, cancelled=None):
    """Remux source packets outside [L,R), one encoded island, all source audio.

    Camera and island parameter sets are retained with non-conflicting IDs.
    """
    import av
    from .avc_config import merge
    boundary = plan.get('timestamp_mode') == 'source_slots_bf0'
    source,island,output = Path(source),Path(island),Path(output)
    if output.resolve() in (source.resolve(),island.resolve()) or any(
            output.exists() and output.samefile(p) for p in (source,island)):
        raise StudioError('Результат должен быть отдельным файлом. Исходник нельзя перезаписывать.',409)
    if output.suffix.lower() != '.mp4':raise StudioError('Точная сборка сохраняет MP4.',409)
    output.parent.mkdir(parents=True,exist_ok=True)
    temporary = output.with_name(output.stem + '.partial.mp4')
    temporary.unlink(missing_ok=True)
    source_video_hash,island_video_hash,source_audio_hash = hashlib.sha256(),hashlib.sha256(),hashlib.sha256()
    complete_video_hash = hashlib.sha256()
    copied = encoded = 0
    source_end = Fraction(0)
    try:
        with av.open(source) as original, av.open(island) as changed:
            sv,iv = original.streams.video[0],changed.streams.video[0]
            merged_config=merge(sv.codec_context.extradata,iv.codec_context.extradata)
            if (sv.width,sv.height) != (iv.width,iv.height) or\
               (not boundary and sv.average_rate != iv.average_rate):
                raise StudioError('H.264-вставка меняет параметры декодера; точная сборка этого источника пока недоступна.',409)
            if any(s.type not in ('video','audio') for s in original.streams):
                raise StudioError('Дополнительные дорожки этого MP4 требуют отдельной поддержки.',409)
            # MP4 edit lists express stream offsets in the movie time base.
            # The default 1000 Hz rounds e.g. AAC's 10976/48000-second start
            # and silently moves the whole track. Preserve every stream tick.
            import math
            movie_timescale = math.lcm(*(s.time_base.denominator for s in original.streams))
            if movie_timescale > 2_147_483_647:
                raise StudioError('Временные базы дорожек нельзя точно совместить в MP4.',409)
            with av.open(temporary,'w',format='mp4',options={'movie_timescale':str(movie_timescale)}) as result:
                outputs = {sv.index:result.add_stream_from_template(sv)}
                outputs[sv.index].codec_context.extradata=merged_config
                # Newer PyAV leaves template time_base unset until muxing; pin it to the
                # input base so packet rescaling below is exact, as before.
                if outputs[sv.index].time_base is None:
                    outputs[sv.index].time_base = sv.time_base
                for audio in original.streams.audio:
                    outputs[audio.index] = result.add_stream_from_template(audio)
                    if outputs[audio.index].time_base is None:
                        outputs[audio.index].time_base = audio.time_base
                source_packets = (p for p in original.demux() if p.dts is not None)
                island_packets = (p for p in changed.demux(iv) if p.dts is not None)
                island_index = 0

                def source_next():
                    nonlocal source_end
                    for p in source_packets:
                        check_media_cancel(cancelled)
                        source_end = max(source_end,(p.pts+p.duration)*p.time_base)
                        return p
                    return None

                def island_next():
                    nonlocal island_index
                    check_media_cancel(cancelled)
                    p = next(island_packets,None)
                    if boundary and p is not None:
                        pts = plan['presentation_pts']
                        tb = Fraction(*plan['time_base'])
                        if island_index >= len(pts) or p.pts*p.time_base != (pts[island_index]-plan['left_pts'])*tb:
                            raise StudioError('Метки показа закодированного участка не совпали с исходными кадрами.',409)
                        if p.pts != p.dts:
                            raise StudioError('В участке границы не должно быть переупорядочивания B-кадров.',409)
                        p.pts = pts[island_index]
                        p.dts = plan['packet_times'][island_index][1]
                        p.duration = plan['packet_times'][island_index][2]
                        p.time_base = tb
                        if p.pts < p.dts or (island_index and p.dts <= plan['packet_times'][island_index-1][1]):
                            raise StudioError('Небезопасное сопоставление меток показа и декодирования участка.',409)
                        island_index += 1
                    return p

                sp,ip = source_next(),island_next()
                # MP4 chunks need not be globally ordered by DTS across streams.
                # Replace each original video slot in demux order: comparing an
                # island packet with the next *audio* packet can insert it before
                # an earlier video packet that has not been demuxed yet.
                while sp is not None:
                    use_island = (sp.stream.index == sv.index and
                                  plan['left_dts'] <= sp.dts < plan['right_dts'])
                    if use_island and ip is None:
                        raise StudioError('Вставка содержит меньше кадров, чем заменяемый участок.',409)
                    p = ip if use_island else sp
                    target = outputs[sv.index] if use_island else outputs[p.stream.index]
                    if use_island:
                        island_video_hash.update(bytes(p));encoded += 1
                    elif p.stream.index == sv.index:
                        _packet_hash(source_video_hash,p);copied += 1
                    else:
                        _packet_hash(source_audio_hash,p)
                    shift = Fraction(plan['left']) if use_island and not boundary else Fraction(0)
                    old_base = p.time_base
                    if boundary and any(value.denominator != 1 for value in (
                            Fraction(p.pts)*old_base/target.time_base,
                            Fraction(p.dts)*old_base/target.time_base,
                            Fraction(p.duration)*old_base/target.time_base)):
                        raise StudioError('Временная база MP4 не позволяет точно сохранить метки исходных пакетов.',409)
                    p.pts = round((shift + Fraction(p.pts)*old_base)/target.time_base)
                    p.dts = round((shift + Fraction(p.dts)*old_base)/target.time_base)
                    p.duration = round(Fraction(p.duration)*old_base/target.time_base)
                    p.time_base = target.time_base
                    p.stream = target
                    if target == outputs[sv.index]:_packet_hash(complete_video_hash,p)
                    result.mux(p)
                    if use_island:ip = island_next()
                    sp = source_next()
                if ip is not None:
                    raise StudioError('Вставка содержит больше кадров, чем заменяемый участок.',409)
        check_media_cancel(cancelled)
        video_hash,audio_hash,saved_video_hash = hashlib.sha256(),hashlib.sha256(),hashlib.sha256()
        saved_end = Fraction(0)
        with av.open(temporary) as saved:
            video = saved.streams.video[0]
            audio_indices = {s.index for s in saved.streams.audio}
            video_packets = 0
            for p in saved.demux():
                check_media_cancel(cancelled)
                if p.dts is None:continue
                saved_end = max(saved_end,(p.pts+p.duration)*p.time_base)
                if p.stream.index == video.index:
                    _packet_hash(saved_video_hash,p)
                    origin = Fraction(*plan.get('origin',[0,1])) if boundary else Fraction(0)
                    if float(_seconds(p)-origin) < plan['left'] - .000001 or float(_seconds(p)-origin) >= plan['right'] - .000001:
                        _packet_hash(video_hash,p)
                    video_packets += 1
                elif p.stream.index in audio_indices:_packet_hash(audio_hash,p)
        if video_hash.digest() != source_video_hash.digest() or audio_hash.digest() != source_audio_hash.digest():
            raise StudioError('Исходные сжатые пакеты или звук изменились при сборке.',409)
        if saved_video_hash.digest() != complete_video_hash.digest():
            raise StudioError('При сборке изменились байты или метки видеопакетов.',409)
        if video_packets != copied+encoded or video_packets != plan['source_frames']:
            raise StudioError('Число видеопакетов изменилось при сборке.',409)
        with av.open(temporary) as checked:
            duration = float(checked.duration/1_000_000) if checked.duration else 0
            # Some cameras declare video duration as the last PTS, omitting
            # its duration. Remux computes the actual sample endpoint. Prove
            # the packet timeline instead of requiring that stale header.
            expected_duration = float(source_end-Fraction(*plan.get('origin',[0,1]))) if boundary else plan['source_duration']
            if (boundary and saved_end != source_end) or abs(duration-expected_duration) > .01:
                raise StudioError(f'Временная шкала полного ролика изменилась: {duration} != {plan["source_duration"]}.',409)
        if boundary:
            tb = Fraction(*plan['time_base'])
            with av.open(temporary) as checked:
                v = checked.streams.video[0]
                origin = Fraction(*plan.get('origin',[0,1]))
                checked.seek(int((Fraction(str(plan['left']))+origin)/v.time_base),stream=v,backward=True)
                decoded = []
                for frame in checked.decode(v):
                    check_media_cancel(cancelled)
                    t = frame.pts*frame.time_base
                    if frame.is_corrupt:
                        raise StudioError('Повреждённый кадр на границе склейки.',409)
                    if t > Fraction(str(plan['right']))+origin+5:break
                    if plan['left_pts']*tb <= t < max(plan['presentation_pts'])*tb+tb:
                        decoded.append(t)
                if decoded != [p*tb for p in plan['presentation_pts']]:
                    raise StudioError('Локальный декодер не воспроизвёл метки показа исходника.',409)
            # Decode the entire bounded island and a suffix GOP, not 72 minutes.
            run_media(['ffmpeg.exe','-v','error','-xerror','-ss',str(plan['left']),
                       '-i',temporary,'-t',str(plan['encoded_seconds']+5),
                       '-map','0:v:0','-f','null','-'],timeout=180,cancelled=cancelled)
        else:
            run_media(['ffmpeg.exe','-v','error','-xerror','-i',temporary,'-f','null','-'],
                      timeout=max(1800,temporary.stat().st_size/(5*1024**2)),cancelled=cancelled)
        temporary.replace(output)
        return {'copied_video_packets':copied,'encoded_video_packets':encoded,
                'copied_video_sha256':source_video_hash.hexdigest(),
                 'copied_audio_sha256':source_audio_hash.hexdigest(),
                 'complete_video_packet_time_sha256':complete_video_hash.hexdigest(),
                 'packet_hash_includes_timestamps':True,
                 'decoder_check':'island_and_5s_suffix' if boundary else 'full',
                 'source_container_duration':plan['source_duration'],
                 'output_container_duration':duration,
                 'packet_timeline_end':float(saved_end),
                'encoded_seconds':plan['encoded_seconds'],'splice_algorithm':plan['algorithm']}
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
