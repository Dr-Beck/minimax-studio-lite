"""Exercise the explicit boundary analysis action with a supplied real video."""
import os
import shutil
from pathlib import Path
from unittest.mock import patch

from studio import motion_anchors, motion_workspace
from studio.agent_console import AgentConsole
from studio.service import Service
from studio.portable import distribution_files

root = Path(os.environ['TEMP']) / 'boundary-action'
service = Service(root)
store = service.store
project = store.create({'scene_count': 2, 'scene_duration': 3})
pid = project['id']
project['scenes'][0].update(accepted_take_id='parent', takes=[{'id': 'parent', 'status': 'completed'}])
project = store.save(project, 'qa_boundary_fixture')
folder = store.project_dir(pid) / 'takes/parent'
folder.mkdir(parents=True)
shutil.copyfile(os.environ['POSE_VIDEO'], folder / 'video.mp4')
data = {'revision': project['revision'], 'scene_index': 1, 'scene_id': project['scenes'][1]['id'],
        'take_id': None, 'parent_take_id': 'parent'}
with patch.object(motion_anchors, '_python', return_value=Path(os.environ['POSE_PYTHON'])), \
     patch.object(motion_anchors, 'ASSETS', Path(os.environ['POSE_WEIGHTS'])):
    result = motion_workspace.action(service, pid, data, 'analyze_boundary')
observation = result['boundary']['observation']
assert observation['status'] == 'ok', observation
assert observation['parent_take_id'] == 'parent'
assert abs(observation['duration'] - observation['samples'][-1]['time'] - 1 / observation['source_fps']) < .005
last = observation['samples'][-1]['landmarks']
visible = [p for p in last.values() if min(p['visibility'], p['presence']) >= .65 and 'world' in p]
assert len(visible) >= 10, len(visible)
assert result['boundary']['video_url'].endswith('/takes/parent/video.mp4')
assert store.get(pid)['scenes'][0]['accepted_take_id'] == 'parent'
console = AgentConsole(service)
data['revision'] = result['revision']
with patch.object(console, 'enabled'), patch.object(motion_anchors, '_python', return_value=Path(os.environ['POSE_PYTHON'])), \
     patch.object(motion_anchors, 'ASSETS', Path(os.environ['POSE_WEIGHTS'])):
    agent_result = console.call('studio_do', {'action': 'motion_analyze_boundary', 'project_id': pid,
                                             'request_id': 'qa-boundary', 'payload': data})
assert agent_result['boundary']['observation']['status'] == 'ok'
package = Path(os.environ['TEMP']) / 'package-check'
assets = package / 'studio/motion_pose_assets'
assets.mkdir(parents=True)
for path in Path(os.environ['POSE_WEIGHTS']).iterdir():
    if path.name in (*motion_anchors.WEIGHTS, 'PROVENANCE.md', 'LICENSE'):
        shutil.copyfile(path, assets / path.name)
names = {name for _, name in distribution_files(package, directories=('studio',), include_files=False)}
assert all('studio/motion_pose_assets/' + name in names for name in motion_anchors.WEIGHTS)
print('action=analyze_boundary status=ok samples=%d visible_last=%d parent=unchanged' % (len(observation['samples']), len(visible)))
print('distribution_files=includes_both_pose_models')
print('agent_console=motion_analyze_boundary_ok')
service.closing.set()
service.settings.codex.close()
