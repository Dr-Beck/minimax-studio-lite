"""One-render frame continuation without mutating the saved scene settings."""
import copy
import json
import re

from ..storage import StudioError, atomic_json, contained, identifier, read_json, uid


def extract(service, project, index, parent):
    from ..media_inputs import INPUT_OPTIONS, run_media
    if not index or not parent:
        raise StudioError('Для продолжения от кадра выберите готовый родительский дубль.', 409)
    previous = project['scenes'][index - 1]
    take = next((t for t in previous.get('takes', []) if t.get('id') == parent and t.get('status') == 'completed'), None)
    if not take:
        raise StudioError('Родительский дубль недоступен.', 409)
    root = service.store.project_dir(project['id'])
    folder = contained(root, 'takes/' + identifier(parent))
    video = folder / ('composite.mp4' if take.get('composite') else 'video.mp4')
    if not video.is_file():
        raise StudioError('Видео родителя недоступно для извлечения последнего кадра.', 409)
    aid = uid()
    assets = root / 'assets'; assets.mkdir(parents=True, exist_ok=True)
    frame = contained(assets, aid + '.png')
    try:
        # Reverse only the last second of decoded video, selecting the actual
        # final displayed frame without rescaling or hashing the source.
        run_media(['ffmpeg.exe', '-v', 'error', '-nostdin', *INPUT_OPTIONS,
                   '-sseof', '-1', '-i', video, '-map', '0:v:0', '-vf', 'reverse',
                   '-frames:v', '1', '-pix_fmt', 'rgb24', '-update', '1', '-y', frame], root=service.store.root, timeout=60)
        info = json.loads(run_media(['ffprobe.exe', '-v', 'error', *INPUT_OPTIONS,
                                    '-show_streams', '-show_format', '-of', 'json', frame],
                                   root=service.store.root, timeout=30))
        stream = next((s for s in info.get('streams', []) if s.get('codec_type') == 'video'), {})
        width, height = int(stream.get('width', 0)), int(stream.get('height', 0))
        if not frame.is_file() or not width or not height:
            raise StudioError('Не удалось получить последний кадр родителя.', 409)
        asset = {'id': aid, 'filename': frame.name, 'name': 'Последний кадр предыдущей части',
                 'kind': 'image', 'width': width, 'height': height, 'duration': 0, 'has_audio': False,
                 'description': 'Actual last frame of the previous part. Preserve the person, clothing, location and viewpoint while continuing with the motion video.',
                 'boundary_parent_take_id': parent}
        atomic_json(assets / (aid + '.json'), asset)
        return asset
    except Exception:
        frame.unlink(missing_ok=True)
        raise


def snapshot(project, index, asset_id, store, prompt):
    from ..h3_prompt import ref_keyframe_anchors
    from ..media_inputs import input_contract
    from ..render_spec import render_timing
    result = copy.deepcopy(project)
    scene = result['scenes'][index]
    old_labels = input_contract(result, index)['labels']
    asset = read_json(store.project_dir(project['id']) / 'assets' / (identifier(asset_id) + '.json'), {})
    if not asset or not asset.get('boundary_parent_take_id'):
        raise StudioError('Кадр продолжения не найден. Подготовьте его заново.', 409)
    original_mode = scene.get('generation_mode', 'standard')
    media = scene.get('media', {})
    if original_mode == 'keyframes' and media.get('first_frame'):
        original_first = copy.deepcopy(media['first_frame'])
        original_first['reference_scene_id'] = scene['id']
        if not any(row.get('id') == original_first.get('id') for row in result.get('references', [])):
            result.setdefault('references', []).append(original_first)
    retained_last = copy.deepcopy(media.get('last_frame')) if original_mode == 'keyframes' else None
    scene['generation_mode'] = 'keyframes'
    scene['keyframe_model'] = 'ref2va'
    scene['continuity'] = 'none'
    scene['media'] = {'first_frame': asset, **({'last_frame': retained_last} if retained_last else {})}
    labels = input_contract(result, index)['labels']
    by_id = {row['asset_id']: row['label'] for row in labels}
    mapping = {row['label']: by_id[row['asset_id']] for row in old_labels if row['asset_id'] in by_id}
    if any(row['label'] not in mapping for row in old_labels):
        raise StudioError('Не удалось сохранить все роли исходных материалов в продолжении от кадра.', 409)
    def relabel(match):
        return '<' + mapping.get(match.group(1), match.group(1)) + '>'
    prompt = re.sub(r'<((?:Picture|Video|Audio)\s+\d+)>', relabel, prompt)
    pictures = [row for row in labels if row.get('kind') == 'image']
    anchors = ref_keyframe_anchors(render_timing(scene['duration'])['last_sampled_frame_seconds'], pictures)
    for field in ('subject_definitions', 'detailed_description'):
        pattern = re.compile(r'(?im)^(' + field + r'\s*:)\s*')
        prompt, count = pattern.subn(lambda m: m.group(1) + '\n' + anchors + '\n', prompt, count=1)
        if count != 1:
            raise StudioError('Промпт не содержит раздела ' + field + '. Откройте и уточните промпт.', 409)
    scene['prompt'] = prompt
    scene['motion_boundary_parent_take_id'] = asset['boundary_parent_take_id']
    return result
