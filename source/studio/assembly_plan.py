"""Canonical 24fps source lineage and PCM concatenation plan (CPU metadata only)."""
from __future__ import annotations

import wave

from .take_dependencies import uses_previous, needs_previous
from .storage import StudioError, contained, identifier, read_json


def accepted_sources(project, project_dir):
    result = []
    previous_id = None
    for index, scene in enumerate(project["scenes"]):
        selected = scene.get("accepted_take_id")
        matches = [take for take in scene.get("takes", []) if selected and take.get("id") == selected]
        # Scene status may be "review" while an alternative take is being
        # inspected. The explicit accepted_take_id remains the authority until
        # the user replaces it; the immutable take and lineage are verified below.
        if len(matches) != 1:
            raise StudioError(f"Сначала примите актуальный дубль сцены {index + 1}.", 409)
        take = matches[0]
        if take.get("status") != "completed" or take.get("stale"):
            raise StudioError(f"Дубль сцены {index + 1} не готов или устарел.", 409)
        if index and uses_previous(take.get("config", {})) and take.get("config", {}).get("previous_take_id") != previous_id:
            raise StudioError(f"Источник сцены {index + 1} изменился. Нельзя склеить несогласованную цепочку.", 409)
        directory = contained(project_dir, f"takes/{identifier(selected)}")
        meta = read_json(contained(directory, "complete.json"))
        if not isinstance(meta, dict) or type(meta.get("frames")) is not int or not 0 < meta["frames"] <= 362 or meta.get("fps") != 24:
            raise StudioError(f"У сцены {index + 1} нет подтверждённой длины исходного H3-видео.")
        current_dimensions = (meta.get("width"), meta.get("height"))
        if any(type(n) is not int or n <= 0 for n in current_dimensions):
            raise StudioError("Некорректные размеры принятого видео.")
        video, pcm = contained(directory, "video.mp4"), contained(directory, "audio.wav")
        if take.get('config', {}).get('generation_mode') in ('intro', 'outro'):
            composite = read_json(contained(directory, 'composite.json'))
            if not composite or not composite.get('full_decode') or composite.get('fps') != 24 or composite.get('frames', 0) <= 0:
                raise StudioError('Склейка исходного видео не подтверждена.', 409)
            meta = composite
            video, pcm = contained(directory, 'composite.mp4'), contained(directory, 'composite.wav')
        if any(type(meta.get(key)) is not int or meta[key] <= 0 for key in ('width', 'height')):
            raise StudioError("Некорректные размеры принятого видео.")
        if not video.is_file() or not pcm.is_file():
            raise StudioError(f"У сцены {index + 1} отсутствует видео или исходный PCM-звук. Существующие экспорты сохранены.")
        try:
            with wave.open(str(pcm), "rb") as audio:
                sr, channels, samples = audio.getframerate(), audio.getnchannels(), audio.getnframes()
                if audio.getcomptype() != "NONE" or not 8000 <= sr <= 192000 or channels not in (1, 2):
                    raise ValueError("Unsupported PCM")
        except (OSError, EOFError, wave.Error, ValueError) as exc:
            raise StudioError(f"Не удалось проверить исходный звук сцены {index + 1}.") from exc
        if abs(samples - round(meta["frames"] * sr / 24)) > 1:
            raise StudioError(f"Звук сцены {index + 1} расходится с длиной видео. Сборка не начата.")
        result.append({"take_id": selected, "video": video, "pcm": pcm, "meta": meta,
                       "target_frames": (round(take.get("config", {}).get("render_spec", {}).get("timing", {}).get("requested_seconds", meta["frames"]/24)*24) if not meta.get("full_source_preserved") else meta["frames"]),
                       "audio": {"sample_rate": sr, "channels": channels, "samples": samples}})
        previous_id = selected
    if not result:
        raise StudioError("Нет принятых сцен для сборки.")
    return result


def atempo_chain(value):
    filters = []
    while value > 2:
        filters.append("atempo=2")
        value /= 2
    while value < .5:
        filters.append("atempo=0.5")
        value *= 2
    filters.append(f"atempo={value:.12f}")
    return ",".join(filters)


def continuous_anchors(store, project):
    """Use the images actually sent to H3, even if the editor now shows another draft."""
    from .media_inputs import asset_path
    anchors = {}
    for index, role in ((0, 'first_frame'), (-1, 'last_frame')):
        scene = project['scenes'][index]
        take = next(t for t in scene['takes'] if t['id'] == scene['accepted_take_id'])
        spec = take['config'].get('render_spec', {})
        for image in spec.get('input_contract', {}).get('pictures', []):
            if image.get('role') == role:
                path = asset_path(store, project['id'], image)
                if not path.is_file():
                    raise StudioError('Восстановите изображение границы фильма и повторите сборку. Готовые части сохранены.')
                anchors[role] = (image['id'], path)
    return anchors


def pcm_concat_plan(sources, videos, fps, *, anchors=None):
    if fps not in (24, 48, 60, 72, 96) or not sources or len(sources) != len(videos):
        raise StudioError("Некорректный план сборки.")
    inputs, filters = [], []
    # Use the largest accepted canvas, not the project's settings for future
    # renders. Normalize export copies only; preserve complete frames and PCM.
    largest = max(sources, key=lambda s: s['meta']['width'] * s['meta']['height'])['meta']
    width, height = (2 * ((largest[key] + 1) // 2) for key in ('width', 'height'))
    total_frames = 0
    for index, (source, video) in enumerate(zip(sources, videos)):
        inputs.extend((str(video), str(source["pcm"])))
        native_frames = source["meta"]["frames"]
        frames = source.get("target_frames",native_frames)
        ratio=frames/native_frames
        tempo=atempo_chain(1/ratio)+"," if frames!=native_frames else ""
        total_frames += frames
        samples = frames * 2000  # Exact 48000 Hz / 24fps clock; no cumulative rounding.
        spatial = (f"scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
                   f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,") if (source['meta']['width'], source['meta']['height']) != (width, height) else ''
        clock = 'settb=AVTB,' if anchors is not None else ''
        filters.append(f"[{2 * index}:v]{clock}setpts=(PTS-STARTPTS)*{ratio:.12f},{spatial}setsar=1,fps={fps},trim=end_frame={round(frames*fps/24)},setpts=PTS-STARTPTS[v{index}]")
        filters.append(f"[{2 * index + 1}:a]aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,"
                       f"{tempo}apad=whole_len={samples},atrim=end_sample={samples},asetpts=PTS-STARTPTS[a{index}]")
    tracks = "".join(f"[v{i}][a{i}]" for i in range(len(sources)))
    video = 'joined' if anchors is not None else 'vout'
    filters.append(f"{tracks}concat=n={len(sources)}:v=1:a=1[{video}][aout]")
    if anchors is not None:
        # Conform once on the final clock. VAE guides steer the actual motion.
        # Pin the two requested frames after resampling so neither is discarded.
        # This does not insert time or change the PCM path.
        count = round(total_frames * fps / 24)
        filters.append(f"[joined]fps={fps},tpad=stop_mode=clone:stop=1,trim=end_frame={count},setsar=1[clock]")
        video = 'clock'
        for role, (_, path) in anchors.items():
            frame = 0 if role == 'first_frame' else count - 1
            index = len(inputs)
            inputs.append(str(path))
            filters.append(f"[{index}:v]trim=end_frame=1,setpts=PTS-STARTPTS,"
                           f"scale={width}:{height}:force_original_aspect_ratio=decrease:flags=lanczos,"
                           f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,format=yuv420p[image{index}]")
            filters.append(f"[{video}][image{index}]overlay=repeatlast=1:enable='eq(n,{frame})'[pin{index}]")
            video = f'pin{index}'
        filters.append(f"[{video}]null[vout]")
    return {"inputs": inputs, "filters": filters, "duration": total_frames / 24,
            "width": width, "height": height, "geometry_policy": "largest_accepted_canvas_fit_pad",
            "source_dimensions": [[s['meta']['width'], s['meta']['height']] for s in sources],
            "audio_source": "accepted_take_pcm", "canonical_frames": total_frames,
            "audio_samples_48000": total_frames * 2000, "take_ids": [s["take_id"] for s in sources]}
