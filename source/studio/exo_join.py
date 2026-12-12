"""Stitch aligned 56-frame POV windows on one 30 fps timeline."""
import os
from pathlib import Path
import tempfile

from .media_inputs import check_media_cancel


WINDOW = 56


def _window(path, width, height, cancelled):
    import av

    frames = []
    with av.open(str(path)) as clip:
        if len(clip.streams.video) != 1 or clip.streams.audio:
            raise ValueError('Expected a silent POV window')
        stream = clip.streams.video[0]
        if stream.average_rate != 30:
            raise ValueError('Expected a 30 fps POV window')
        for frame in clip.decode(stream):
            check_media_cancel(cancelled)
            if (frame.width, frame.height) != (width, height):
                raise ValueError(f'Expected a {width}x{height} POV window')
            frames.append(frame.to_ndarray(format='yuv420p'))
            if len(frames) > WINDOW:
                break
    if len(frames) != WINDOW:
        raise ValueError('Expected 56 decoded frames per POV window')
    return frames


def _seam(left, right, overlap):
    """Compare only simultaneous frames. Prefer stable matches near the middle."""
    import numpy as np

    distances = [np.abs(a[::4, ::4].astype(np.int16) - b[::4, ::4]).mean()
                 for a, b in zip(left[-overlap:], right)]

    def score(i):
        return (distances[i] * 2 + distances[i-1] + distances[i+1],
                abs(2*i + 1 - overlap))

    pos = min(range(1, overlap-1), key=score)
    # Mix just one frame when views already agree. For mismatched poses a
    # straight cut at the best match avoids a double image of the subject.
    return pos, distances[pos] <= 8


def _timeline(clips, starts, width, height, cancelled):
    """Keep only two windows in memory and emit each global frame index once."""
    import numpy as np

    previous = _window(clips[0], width, height, cancelled)
    cursor = 0
    for i in range(1, len(clips)):
        current = _window(clips[i], width, height, cancelled)
        overlap = starts[i-1] + WINDOW - starts[i]
        offset, blend = _seam(previous, current, overlap)
        cut = max(cursor, starts[i] + offset)
        for index in range(cursor, cut):
            yield previous[index - starts[i-1]]
        if blend and cut == starts[i] + offset:
            a = previous[cut - starts[i-1]].astype(np.int16)
            b = current[offset]
            yield np.where(np.abs(a-b) <= 24, (a+b+1)//2, b).astype(np.uint8)
            cut += 1
        previous, cursor = current, cut
    yield from previous[cursor - starts[-1]:]


def join_windows(clips: list[Path], starts: list[int], frames: int, output: Path, cancel,
                 *, width=640, height=640) -> Path:
    """Assemble a lossless silent intermediate for the single final delivery encode."""
    if (not clips or len(clips) != len(starts) or starts[0] != 0
            or type(frames) is not int or any(type(s) is not int for s in starts)
            or any(not 1 <= b-a <= 50 for a, b in zip(starts, starts[1:]))
            or starts[-1] + WINDOW != frames):
        raise ValueError('Invalid POV window timeline')
    cancelled = cancel.is_set if cancel else None
    check_media_cancel(cancelled)
    output = Path(output).resolve()
    if output.exists():
        raise FileExistsError(output)
    import av

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.exo-join-', dir=output.parent) as folder:
        temp = Path(folder) / 'joined.mp4'
        with av.open(str(temp), mode='w') as container:
            stream = container.add_stream('libx264', rate=30, options={'preset': 'ultrafast', 'crf': '0'})
            stream.width, stream.height = width, height
            stream.pix_fmt = 'yuv420p'
            count = 0
            for image in _timeline(clips, starts, width, height, cancelled):
                check_media_cancel(cancelled)
                frame = av.VideoFrame.from_ndarray(image, format='yuv420p')
                frame.pts = count
                container.mux(stream.encode(frame))
                count += 1
            container.mux(stream.encode())
        if count != frames:
            raise ValueError('POV window assembly changed the frame count')
        check_media_cancel(cancelled)
        os.rename(temp, output)
    return output
