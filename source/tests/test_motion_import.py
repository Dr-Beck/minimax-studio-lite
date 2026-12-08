import io
import sys
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio.storage import Store
from studio import motion_import, motion_workspace

class FakeProcess:
    def __init__(self, command, **kwargs):
        Path(command[command.index('--output') + 1]).write_bytes(b'normalized')
        Path(command[command.index('--metadata') + 1]).write_text(json.dumps({'fps':25,'frame_count':101,'duration_seconds':4,'format':'NPZ','skeleton':'SOMA77','warnings':[]}))
    def wait(self, timeout=None): return 0
    def poll(self): return 0

def fake_render(motion, scene, folder, *args, **kwargs):
    path = folder / 'main-123456789abc.mp4'
    path.write_bytes(b'preview')
    return {'main': str(path)}

class MotionImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(Path(self.tmp.name))
        self.service = SimpleNamespace(store=self.store)
        self.project = self.store.create({'title':'Импорт', 'scene_count':1})
        self.pid = self.project['id']
    def run_import(self, render=fake_render):
        data={'revision':self.store.get(self.pid)['revision'],'filename':'танец.npz','scene_index':0}
        with patch.object(motion_import, '_render_config', return_value=Path(self.tmp.name)), patch('studio.motion_import.subprocess.Popen', FakeProcess), patch('studio.motion.generic_scene.render_motion', side_effect=render):
            motion_import.start(self.service,self.pid,data,io.BytesIO(b'source'),6)
            for thread in list(self.service._motion_threads): thread.join(10)
        return motion_workspace.view(self.service,self.pid)
    def test_agent_import_media_portrait(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest('Pillow unavailable')
        from studio.agent_console import AgentConsole
        portrait = Path(self.tmp.name) / 'portrait.png'
        Image.new('RGB', (32, 32), 'red').save(portrait)
        self.service.checked = lambda pid, data: self.store.get(pid)
        console = AgentConsole(self.service)
        import subprocess, shutil
        executable = shutil.which('ffprobe.exe')
        if not executable: self.skipTest('ffprobe unavailable')
        def probe_media(args, **kwargs):
            return subprocess.check_output([str(Path(executable).parent / args[0]), *map(str, args[1:])])
        with patch('studio.media_inputs.run_media', side_effect=probe_media):
            result = console.dispatch('import_media', self.pid, {'path':str(portrait), 'revision':self.project['revision'], 'purpose':'reference', 'description':'Portrait reference'})
        self.assertEqual(result['asset']['kind'], 'image')
        self.assertEqual(len(self.store.get(self.pid)['references']), 1)

    def test_cancel_preserves_previous_scene(self):
        import subprocess, time
        self.run_import()
        previous = self.store.get(self.pid)['scenes'][0]['motion']['motion_path']
        class BlockingProcess:
            def __init__(self, *args, **kwargs): self.stopped = False
            def wait(self, timeout=None):
                if self.stopped: return 1
                time.sleep(.02)
                raise subprocess.TimeoutExpired('worker', timeout)
            def poll(self): return 1 if self.stopped else None
            def terminate(self): self.stopped = True
        data={'revision':self.store.get(self.pid)['revision'],'filename':'next.npz','scene_index':0}
        with patch.object(motion_import,'_render_config',return_value=Path(self.tmp.name)), patch('studio.motion_import.subprocess.Popen', BlockingProcess):
            result=motion_import.start(self.service,self.pid,data,io.BytesIO(b'source'),6)
            motion_workspace.action(self.service,self.pid,{'revision':result['revision'],'scene_index':0},'cancel')
            for thread in list(self.service._motion_threads): thread.join(10)
        state=motion_workspace.view(self.service,self.pid)
        self.assertEqual(state['generation']['status'],'cancelled')
        self.assertEqual(self.store.get(self.pid)['scenes'][0]['motion']['motion_path'],previous)

    def test_duplicate_keeps_original_and_motion_after_preview_removed(self):
        self.run_import()
        from studio.motion.library import duplicate
        project=self.store.get(self.pid)
        project['scenes'][0]['motion'].pop('render')
        project=self.store.save(project,'test_remove_preview')
        result=duplicate(self.service,self.pid,{'revision':project['revision'],'scene_index':0,'request_id':'copy1'})
        target=self.store.get(result['project_id'])
        motion=target['scenes'][0]['motion']
        target_dir=self.store.project_dir(target['id'])
        self.assertEqual((target_dir/motion['import']['source_path']).read_bytes(),b'source')
        self.assertEqual((target_dir/motion['motion_path']).read_bytes(),b'normalized')

    def test_video_routes_long_and_preserves_fractional_duration(self):
        from studio.motion.video_take import start
        self.run_import()
        self.service.jobs = {'job1': {'id':'job1','status':'queued'}}
        self.service.persist_job = lambda job: None
        def apply(service,pid,data):
            project=service.store.get(pid); scene=project['scenes'][0]
            project['references']=[{'id':'asset1','kind':'video','motion_scene_id':scene['id']}]
            service.store.save(project,'test_apply')
            return {}
        for duration in (4.93,6.03,18.2):
            project=self.store.get(self.pid)
            project['scenes'][0]['motion']['import']['duration_seconds']=duration
            project=self.store.save(project,'test_duration')
            with patch('studio.motion_workspace.apply', side_effect=apply) as applied, patch('studio.long_motion_worker.start', return_value={'job_id':'job1'}) as long_start, patch('studio.quick_render.dispatch', return_value={'job_id':'job1','status':'queued'}) as quick, patch('studio.motion.video_take.input_contract', return_value={'labels':[{'label':'Video 1','asset_id':'asset1'}]}):
                start(self.service,self.pid,{'revision':project['revision'],'request_id':'test'+str(duration).replace('.','')})
                if duration>15:
                    self.assertTrue(long_start.called)
                    self.assertEqual(applied.call_args.args[2]['_long_motion_range'],{'start':0,'end':duration})
                else:
                    self.assertFalse(long_start.called)
                    self.assertEqual(quick.call_args.args[3]['motion_duration'],duration)

    def test_replace_undo_and_mode_keep_original_files(self):
        self.run_import()
        original=self.store.get(self.pid)['scenes'][0]['motion']
        old_path=original['motion_path']; old_source=original['import']['source_path']
        self.run_import()
        project=self.store.get(self.pid)
        changed=project['scenes'][0]['motion']
        self.assertNotEqual(changed['motion_path'],old_path)
        motion_workspace.action(self.service,self.pid,{'revision':project['revision']},'undo')
        restored=self.store.get(self.pid)['scenes'][0]['motion']
        self.assertEqual(restored['motion_path'],old_path)
        self.assertEqual(restored['import']['source_path'],old_source)
        self.assertTrue((self.store.project_dir(self.pid)/old_source).is_file())
        project=self.store.get(self.pid)
        motion_workspace.action(self.service,self.pid,{'revision':project['revision'],'mode':'phone'},'mode')
        project=self.store.get(self.pid)
        motion_workspace.action(self.service,self.pid,{'revision':project['revision'],'mode':'free'},'mode')
        restored=self.store.get(self.pid)['scenes'][0]['motion']
        self.assertEqual(restored['motion_path'],old_path)
        self.assertEqual(restored['import']['source_path'],old_source)

    def test_repeated_ranges_use_complete_original(self):
        self.run_import()
        for start_at,end_at in ((.5,2), (1,3)):
            p=self.store.get(self.pid)
            with patch.object(motion_import,'_render_config',return_value=Path(self.tmp.name)), patch('studio.motion_import.subprocess.Popen',FakeProcess), patch('studio.motion.generic_scene.render_motion',side_effect=fake_render):
                motion_workspace.action(self.service,self.pid,{'revision':p['revision'],'start':start_at,'end':end_at},'import_range')
                for thread in list(self.service._motion_threads): thread.join(10)
            state=self.store.get(self.pid)['scenes'][0]['motion']
            self.assertEqual((self.store.project_dir(self.pid)/state['import']['source_path']).read_bytes(),b'source')
            self.assertEqual(state['import']['source_start'],start_at)
            self.assertEqual(state['import']['source_end'],end_at)

    def test_receive_does_not_hold_project_lock(self):
        class CheckStream(io.BytesIO):
            def read(inner, size=-1):
                self.assertFalse(self.store.lock._is_owned())
                return super().read(size)
        with patch.object(motion_import,'_render_config',return_value=Path(self.tmp.name)), patch('studio.motion_import.subprocess.Popen',FakeProcess), patch('studio.motion.generic_scene.render_motion',side_effect=fake_render):
            motion_import.start(self.service,self.pid,{'revision':self.project['revision'],'filename':'test.npz'},CheckStream(b'source'),6)
            for thread in list(self.service._motion_threads): thread.join(10)
        self.assertEqual(motion_workspace.view(self.service,self.pid)['generation']['status'],'completed')

    def test_cancel_pending_selection_only_removes_owned_source(self):
        p=self.store.get(self.pid); scene=p['scenes'][0]; token='a'*24
        folder=self.store.project_dir(self.pid)/'motion'/scene['id']/token
        folder.mkdir(parents=True); source=folder/'source.fbx'; source.write_bytes(b'pending')
        scene['motion']={'generation':{'status':'needs_selection','operation':'import','token':token,'pending_path':str(source.relative_to(self.store.project_dir(self.pid)))}}
        p=self.store.save(p,'fixture')
        motion_workspace.action(self.service,self.pid,{'revision':p['revision']},'cancel')
        self.assertFalse(source.exists())
        self.assertEqual(motion_workspace.view(self.service,self.pid)['generation']['status'],'cancelled')

    def test_import_only_installer_skips_model_downloads(self):
        from studio import motion_install
        root=Path(self.tmp.name)/'new-install'
        (root/'tools').mkdir(parents=True)
        (root/'tools'/'uv.exe').write_bytes(b'fake')
        # Installer accepts only an empty or explicitly marked owned folder.
        (root/'.studio-kimodo-install').touch()
        with patch.object(motion_install,'_archive'), patch.object(motion_install,'_patch_encoder'), patch.object(motion_install,'_run') as command, patch.object(motion_install,'_download_snapshots') as models:
            motion_install._install(root,lambda message: None,import_only=True)
        models.assert_not_called()
        commands=' '.join(str(call.args[0]) for call in command.call_args_list)
        self.assertIn('pytorch.org/whl/cpu', commands)
        for forbidden in ('pytorch.org/whl/cu128', 'bitsandbytes', 'kimodo_mcp', 'py-soma-x', 'viser'):
            self.assertNotIn(forbidden, commands)

    def test_import_environment_does_not_replace_selected_kimodo(self):
        from studio.motion_config import get, _path
        from studio.storage import atomic_json
        old=Path(self.tmp.name)/'existing'; old.mkdir()
        fresh=Path(self.tmp.name)/'import-only'
        for item in ('env/Scripts/python.exe','mcp-env/Scripts/python.exe'):
            dest=fresh/item;dest.parent.mkdir(parents=True,exist_ok=True);dest.touch()
        (fresh/'source/kimodo').mkdir(parents=True)
        for item in ('source/kimodo/assets/skeletons/somaskel77/joints.p','source/kimodo/assets/skeletons/somaskel77/skin_standard.npz','source/kimodo/assets/skeletons/somaskel30/joints.p'):
            dest=fresh/item;dest.parent.mkdir(parents=True,exist_ok=True);dest.touch()
        for env,modules in (('env',('torch','numpy','scipy','einops')),('mcp-env',('av','cv2','moderngl','numpy','scipy','trimesh','PIL'))):
            for name in modules:(fresh/env/'Lib/site-packages'/name).mkdir(parents=True)
        atomic_json(_path(self.service),{'root':str(old),'import_root':str(fresh)})
        config=get(self.service)
        self.assertEqual(config['root'],str(old))
        self.assertEqual(config['import_root'],str(fresh))
        self.assertTrue(config['import_ready'])

    def test_automatic_take_only_when_unambiguous(self):
        choose=motion_import._automatic_take
        self.assertEqual(choose([{'name':'dance','duration':18.2},{'name':'empty','duration':0}]),'dance')
        self.assertIsNone(choose([{'name':'dance','duration':18.2},{'name':'other','duration':None}]))
        self.assertIsNone(choose([{'name':'first','duration':4},{'name':'second','duration':5}]))
        self.assertIsNone(choose([{'name':'first','duration':0},{'name':'second','duration':0}]))

    def test_repeated_video_reuses_motion_reference_and_preserves_portrait(self):
        from studio.motion.video_take import start
        self.run_import()
        p=self.store.get(self.pid)
        p['references']=[{'id':'portrait','kind':'image','filename':'portrait.png'}]
        p=self.store.save(p,'portrait')
        self.service.jobs={'job1':{'id':'job1','status':'queued'}}
        self.service.persist_job=lambda job:None
        def upload(store,pid,revision,path,name,purpose,**options):
            project=store.get(pid)
            asset={'id':'motion_asset','kind':'video','filename':'motion.mp4','motion_scene_id':options['motion_scene_id'],'upload_id':options['upload_id']}
            project['references'].append(asset);store.save(project,'upload')
            return asset
        labels={'labels':[{'label':'Picture 1','asset_id':'portrait'},{'label':'Video 1','asset_id':'motion_asset'}]}
        with patch('studio.media_inputs.upload_asset',side_effect=upload) as added, patch('studio.media_inputs.asset_path',return_value=Path(self.tmp.name)), patch('studio.motion.video_take.input_contract',return_value=labels), patch('studio.quick_render.dispatch',return_value={'job_id':'job1','status':'queued'}):
            # asset_path must resolve to an existing file for the idempotent path.
            motion_file=Path(self.tmp.name)/'existing.mp4';motion_file.write_bytes(b'video')
            with patch('studio.media_inputs.asset_path',return_value=motion_file):
                for request in ('video1','video2'):
                    p=self.store.get(self.pid)
                    start(self.service,self.pid,{'revision':p['revision'],'request_id':request})
        references=self.store.get(self.pid)['references']
        self.assertEqual(len([r for r in references if r.get('motion_scene_id')]),1)
        self.assertTrue(any(r['id']=='portrait' for r in references))
        self.assertEqual(added.call_count,1)

    def test_agent_install_import_schema_and_dispatch(self):
        import threading
        from studio.agent_console import AgentConsole
        self.service.settings=SimpleNamespace(get=lambda:{'agent_control_enabled':True}, local_writer=SimpleNamespace())
        self.service.closing=threading.Event()
        self.service.jobs={}
        console=AgentConsole(self.service)
        schema=console.catalog(topic='action',name='motion_install')
        self.assertIn('mode',schema['payload_fields'])
        with patch('studio.motion_install.start',return_value={'import_ready':True}) as install:
            result=console.call('studio_do',{'action':'motion_install','request_id':'install_import','payload':{'mode':'import'}})
        self.assertTrue(result['import_ready'])
        install.assert_called_once_with(self.service,{'mode':'import'})

    def test_render_import_ignores_changed_text_segments(self):
        from studio import motion_free_workspace as free
        self.run_import()
        project=self.store.get(self.pid)
        state=project['scenes'][0]['motion']
        state['scene']['segments']=[{'text':'Changed text', 'duration':4}]
        project=self.store.save(project,'test_changed_segments')
        with patch.object(free,'_render_config',return_value=Path(self.tmp.name)), patch('studio.motion.from_text.generate',side_effect=AssertionError('unexpected generation')), patch('studio.motion.generic_scene.render_motion',side_effect=fake_render):
            free.render(self.service,self.pid,{'revision':project['revision']})
            for thread in list(self.service._motion_threads): thread.join(10)
        self.assertEqual(motion_workspace.view(self.service,self.pid)['generation']['status'],'completed')

    def test_import_persists_and_failed_replace_preserves_scene(self):
        result=self.run_import()
        self.assertEqual(result['generation']['status'],'completed')
        self.assertEqual(result['import']['duration_seconds'],4)
        state=self.store.get(self.pid)['scenes'][0]['motion']
        original=self.store.project_dir(self.pid)/state['import']['source_path']
        normalized=self.store.project_dir(self.pid)/state['motion_path']
        self.assertEqual(original.read_bytes(),b'source')
        self.assertEqual(normalized.read_bytes(),b'normalized')
        def fail(*args,**kwargs): raise ValueError('bad render')
        failed=self.run_import(fail)
        self.assertEqual(failed['generation']['status'],'failed')
        state2=self.store.get(self.pid)['scenes'][0]['motion']
        self.assertEqual(state2['motion_path'],state['motion_path'])
        self.assertEqual(state2['render'],state['render'])
        self.assertEqual(original.read_bytes(),b'source')

if __name__ == '__main__': unittest.main()
