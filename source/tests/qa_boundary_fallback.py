"""CPU graph/asset test for the explicitly selected 15-second frame fallback."""
import copy
import os
import shutil
import subprocess
from pathlib import Path
from unittest.mock import patch

from studio import media_inputs
from studio.motion.video_take import start
from studio.service import Service
from studio.storage import StudioError, read_json

media_inputs.APP_ROOT = Path(os.environ['STUDIO_QA_ROOT'])
service = Service(Path(os.environ['TEMP']) / 'fallback')
store = service.store
project = store.create({'scene_count': 2, 'scene_duration': 15})
pid = project['id']; parent, scene = project['scenes']
parent.update(accepted_take_id='parent', takes=[{'id': 'parent', 'status': 'completed', 'config': {}}])
parent_dir = store.project_dir(pid) / 'takes/parent'; parent_dir.mkdir(parents=True)
shutil.copyfile(os.environ['POSE_VIDEO'], parent_dir / 'video.mp4')
scene['motion'] = {'scene': {'mode': 'free', 'segments': [{'text': 'turn', 'duration': 15}],
    'source_text': '', 'camera_points': [], 'prop': {'type': 'none', 'anchor': 'auto', 'position': [0, 0, 0],
    'yaw_degrees': 0, 'seat_height': .45}, 'pose_edits': []},
    'render': {'status': 'completed', 'token': 'preview', 'main': 'preview.mp4'}}
project['references'] = [{'id': 'motion', 'motion_scene_id': scene['id'], 'kind': 'video',
    'name': 'motion', 'filename': 'motion.mp4', 'duration': 15, 'has_audio': False, 'width': 1024, 'height': 576}]
project = store.save(project, 'qa_fallback_fixture')
before = copy.deepcopy(project['scenes'][1])
data = {'revision': project['revision'], 'scene_index': 1, 'scene_id': scene['id'], 'take_id': None,
        'parent_take_id': 'parent', 'preview_token': 'preview', 'request_id': 'budget'}
try:
    start(service, pid, data)
    raise AssertionError('native context should exceed H3 budget')
except StudioError as exc:
    assert exc.details.get('code') == 'motion_context_budget', exc.details

def launch(project, kind, worker, index, extra):
    service.jobs['fake-job'] = {'id': 'fake-job', 'project_id': pid, 'status': 'queued'}
    return {'job_id': 'fake-job', 'project_id': pid, 'status': 'queued'}

with patch('studio.h3_terms.require'), patch('studio.motion_workspace.apply'), \
     patch.object(service, 'launch', side_effect=launch), patch.object(service, 'persist_job'):
    result = start(service, pid, {**data, 'request_id': 'fallback', 'boundary_frame_fallback': True})
job = service.jobs[result['job_id']]
receipts = list((store.project_dir(pid) / 'takes').glob('*/request.json'))
assert len(receipts) == 1
request = read_json(receipts[0]); spec = request['config']['render_spec']
assert spec['generation_mode'] == 'keyframes' and spec['continuation_method'] == 'none'
assert request['config']['boundary_parent_take_id'] == 'parent'
from studio.take_dependencies import dependencies
assert 'parent' in dependencies({'config': request['config']})
assert spec['timing']['requested_seconds'] == 15 and spec['timing']['sampled_frames'] == 362
assert spec['input_contract']['pictures'][0]['role'] == 'first_frame'
assert spec['input_contract']['videos'][0]['id'] == 'motion'
assert store.get(pid)['scenes'][1] == before
graph = read_json(receipts[0].parent / 'workflow.json')
assert graph['8']['class_type'] == 'MiniMaxH3ReferenceToVideo'
assert graph['40']['class_type'] == 'MiniMaxH3AddGuide'
assert graph['50']['inputs']['asset_id'] == 'motion'
frame = store.project_dir(pid) / 'assets' / spec['input_contract']['pictures'][0]['filename']
ffmpeg = str(media_inputs.APP_ROOT / 'runtime/bin/ffmpeg.exe')
def pixel_digest(args):
    return subprocess.check_output([ffmpeg, '-v', 'error', *args, '-map', '0:v:0', '-an', '-pix_fmt', 'rgb24', '-f', 'md5', '-']).strip()
source_digest = pixel_digest(['-sseof', '-1', '-i', str(parent_dir / 'video.mp4'), '-vf', 'reverse', '-frames:v', '1'])
frame_digest = pixel_digest(['-i', str(frame), '-frames:v', '1'])
assert source_digest == frame_digest, (source_digest, frame_digest)
print('fallback graph=Ref2VA first_frame+motion; parent pixels exact; saved scene unchanged; requested=15 sampled=362')
previous = store.get(pid)
previous['scenes'][1]['takes'].append({'id': 'anchored', 'status': 'completed', 'config': request['config']})
previous = store.save(previous, 'qa_anchored_variant')
with patch('studio.h3_terms.require'), patch('studio.motion_workspace.apply'), \
     patch.object(service, 'launch', side_effect=launch), patch.object(service, 'persist_job'):
    start(service, pid, {**data, 'revision': previous['revision'], 'take_id': 'anchored', 'request_id': 'new-anchored-variant'})
new_receipt = next(file for file in (store.project_dir(pid) / 'takes').glob('*/request.json') if file not in receipts)
assert read_json(new_receipt)['config']['boundary_parent_take_id'] == 'parent'
assert store.get(pid)['scenes'][1]['continuity'] == before['continuity']
print('repeating an anchored variant preserves its camera frame and previous scene settings')
service.closing.set(); service.settings.codex.close()
