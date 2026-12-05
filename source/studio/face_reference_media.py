"""Selection of a clear face on the detector's already selected device."""
from .storage import contained, read_json, atomic_json
from .take_edit import digest


def external_face(target, detector, check_cancel):
    import numpy as np
    from PIL import Image, ImageOps
    manifest = read_json(target / 'face-inputs.json', {})
    if not manifest.get('files'):
        return None
    best = None
    inspected = 0
    for source in manifest['files']:
        check_cancel()
        path = contained(target, source['file'])
        if digest(path) != source['sha256']:
            raise ValueError('Референс лица изменился после подготовки. Обработка остановлена.')
        if source['kind'] == 'image':
            with Image.open(path) as image:
                samples = [(None, np.asarray(ImageOps.exif_transpose(image).convert('RGB')))]
        else:
            import av
            duration = max(0, float(source.get('duration') or 0))
            moments = [0] if duration <= 0 else [0, duration * .33, duration * .66, duration * .9]
            if source.get('role') == 'source_endpoint':
                request = read_json(target / 'request.json', {})
                mode = request.get('config', {}).get('render_spec', {}).get('generation_mode')
                moments = [0 if mode == 'intro' else max(0, duration - 1 / 24)]
            samples = []
            with av.open(str(path)) as container:
                stream = container.streams.video[0]
                for moment in moments:
                    check_cancel()
                    container.seek(int(moment / stream.time_base), stream=stream)
                    for frame in container.decode(video=0):
                        if frame.time is None or float(frame.time) >= moment - .02:
                            samples.append((moment, frame.to_ndarray(format='rgb24')))
                            break
        for moment, raw in samples:
            check_cancel()
            inspected += 1
            region = source.get('region')
            offset_x = offset_y = 0
            if region:
                from .face_reference import validate_region
                region = validate_region(region)
                h, w = raw.shape[:2]
                offset_x, offset_y = int(region['x'] * w), int(region['y'] * h)
                right = min(w, max(offset_x + 1, int(round((region['x'] + region['width']) * w))))
                bottom = min(h, max(offset_y + 1, int(round((region['y'] + region['height']) * h))))
                raw = raw[offset_y:bottom, offset_x:right]
            boxes = detector.predict(raw[..., ::-1], verbose=False, device=getattr(detector, 'device', 'cpu'), conf=.35)[0].boxes
            coords = boxes.xyxy.cpu().numpy()
            if not len(coords):
                continue
            # Character sheets can depict the same character from several angles.
            # Choose the largest detected face, not the first detector result or
            # the most confident small portrait. The video-side check is separate.
            largest = max(range(len(coords)), key=lambda i: max(0, coords[i][2]-coords[i][0]) * max(0, coords[i][3]-coords[i][1]))
            x0, y0, x1, y1 = coords[largest]
            confidence = float(boxes.conf.cpu().numpy()[largest])
            score = max(0, float(x1-x0)) * max(0, float(y1-y0))
            h, w = raw.shape[:2]
            side = min(h, w, int(max(x1-x0, y1-y0) * 2.3))
            x = max(0, min(w-side, int((x0+x1-side)/2)))
            y = max(0, min(h-side, int((y0+y1-side)/2)))
            if side < 32:
                continue
            if best is None or score > best[0]:
                report = {'kind': manifest['kind'], 'name': manifest.get('name', ''),
                          'source_id': manifest.get('id'), 'asset_id': source['asset_id'],
                          'source_name': source['name'], 'source_sha256': source['sha256'],
                          'moment': moment, 'crop': [x + offset_x, y + offset_y, side, side],
                          'region': region,
                          'face_pixels': [float(x1-x0), float(y1-y0)], 'confidence': confidence,
                          'detected_faces': len(coords),
                          'selection': 'largest detected face across the chosen source'}
                best = (score, raw[y:y+side, x:x+side].copy(), report)
    if best is None:
        raise ValueError('STUDIO_FACE_REFERENCE_NOT_FOUND: В выбранных референсах лицо не найдено. Нужен чёткий портрет. Кадр генерации вместо фото не подставлялся.')
    best[2]['inspected_samples'] = inspected
    atomic_json(target / 'face-reference-selection.json', best[2])
    return best[1]
