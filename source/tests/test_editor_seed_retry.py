"""CPU-only POV retry and idempotency checks using actual create()."""
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from studio.exo2ego import Exo2Ego
from studio.clip_edit import resolve_edit_seed
from studio.clip_extension import retry, launch

class Store:
    def __init__(self, path): self.lock=threading.RLock(); self.path=Path(path)
    def get(self, pid): return {'workspace':'clip_edit','revision':1,'clip_editor':{'source':{'video_duration':5}}}
    def project_dir(self, pid): return self.path

class Service:
    def __init__(self,path): self.store=Store(path); self.jobs={}
    def launch(self,p,kind,worker,extra):
        jid='j'+str(len(self.jobs)+1); self.jobs[jid]={'status':'queued',**extra}; return {'job_id':jid,'status':'queued'}

class POVSeedTests(unittest.TestCase):
    def test_failed_retry_manual_seed_and_duplicate_active(self):
        with tempfile.TemporaryDirectory() as temp:
            service=Service(temp); exo=Exo2Ego(service)
            exo._require_install=lambda pid: None
            exo._session=lambda pid,sid: {'id':sid,'status':'ready','revision':1,'selection':{'start':0.,'end':2.},'analysis':{'people':[{'id':'hero'}]}}
            params={'revision':1,'session_id':'s','selection':{'start':0,'end':2},'person':{'id':'hero'},'seed':42}
            prior={'id':'old','session_id':'oldsession','status':'failed','seed':42,'person':{'id':'hero'}}
            with patch('studio.exo2ego.source_path',return_value=Path(temp)/'source.mp4'), patch.object(exo,'_jobs',return_value=[prior]), patch('studio.exo2ego.secrets.randbelow',return_value=42):
                result=exo.create('p',params)
            self.assertEqual(service.jobs[result['job_id']]['seed'],43)
            saved=__import__('json').loads((exo.job_dir('p','s',result['job_id'])/'job.json').read_text(encoding='utf8'))
            self.assertEqual(saved['requested_seed'],42)
            with patch('studio.exo2ego.source_path',return_value=Path(temp)/'source.mp4'), patch.object(exo,'_jobs',return_value=[saved]):
                repeated=exo.create('p',params)
            self.assertEqual(repeated['job_id'],result['job_id'])
            params['seed']=99
            with patch('studio.exo2ego.source_path',return_value=Path(temp)/'source.mp4'), patch.object(exo,'_jobs',return_value=[prior]):
                fresh=exo.create('p',params)
            self.assertEqual(service.jobs[fresh['job_id']]['seed'],99)

    def test_explicit_retake_excludes_completed_seed(self):
        with tempfile.TemporaryDirectory() as temp:
            service=Service(temp); exo=Exo2Ego(service)
            exo._require_install=lambda pid: None
            exo._session=lambda pid,sid: {'id':sid,'status':'ready','revision':1,'selection':{'start':0.,'end':2.},'analysis':{'people':[{'id':'hero'}]}}
            prior={'id':'old','session_id':'s','status':'completed','seed':42}
            params={'revision':1,'session_id':'s','selection':{'start':0,'end':2},'person':{'id':'hero'},'retake':True}
            with patch('studio.exo2ego.source_path',return_value=Path(temp)/'source.mp4'), patch.object(exo,'_jobs',return_value=[prior]), patch('studio.exo2ego.secrets.randbelow',return_value=42):
                result=exo.create('p',params)
            self.assertEqual(service.jobs[result['job_id']]['seed'],43)

class EditorSeedTests(unittest.TestCase):
    def test_edit_attempt_preserves_receipts_and_explicit_new_seed(self):
        import copy
        scene={'seed':42,'seed_mode':'fixed'}
        current={'takes':[{'id':'old','seed':42,'status':'completed'},{'id':'failed','seed':43,'status':'failed'}]}
        original=copy.deepcopy(current)
        job={'id':'new','project_id':'p'}
        with patch('studio.seed_options.secrets.randbelow',return_value=42):
            self.assertEqual(resolve_edit_seed(scene,current,[],job,0),44)
        self.assertEqual(current,original)
        scene['seed']=99
        self.assertEqual(resolve_edit_seed(scene,current,[],job,0),99)

    def test_preparation_failure_before_take_is_remembered(self):
        scene={'seed':42,'seed_mode':'fixed'}; current={'takes':[]}; job={'id':'new','project_id':'p'}
        previous={'id':'old','project_id':'p','scene_index':0,'video_edit':True,'status':'failed',
                  'edit_snapshot':{'scenes':[{'seed':42}]}}
        with patch('studio.seed_options.secrets.randbelow',return_value=42):
            self.assertEqual(resolve_edit_seed(scene,current,[previous],job,0),43)

class ContinuationSeedTests(unittest.TestCase):
    def test_retry_after_preparation_failure_chooses_seed_once_without_changing_mode(self):
        child={'id':'child','revision':1,'clip_extension_preparation':'ready','status':'error','notice':'failed',
               'scenes':[{'seed':42,'seed_mode':'random','takes':[]}]}
        parent={'clip_editor':{'extensions':['child']}}
        class FakeStore:
            lock=threading.RLock()
            def get(self,pid): return child
            def save(self,p,reason): p['revision']+=1
        service=SimpleNamespace(store=FakeStore(),jobs={},clip_editor=SimpleNamespace(checked=lambda pid,payload:parent))
        with patch('studio.seed_options.secrets.randbelow',return_value=42), patch('studio.clip_extension.launch',return_value={'started':True}) as start:
            self.assertEqual(retry(service,'parent',{'extension_project_id':'child'}),{'started':True})
        self.assertEqual(child['scenes'][0]['seed'],43)
        self.assertEqual(child['scenes'][0]['seed_mode'],'random')
        self.assertTrue(start.call_args.kwargs['reuse_seed'])

    def test_writer_and_manual_launch_forward_same_reserved_seed(self):
        child={'id':'child','revision':1,'scenes':[{'prompt':'original'}]}
        service=SimpleNamespace(store=SimpleNamespace(save=lambda *a:None),prepare_prompt=lambda *a,**kw:(a,kw))
        args,kw=launch(service,child,'writer',reuse_seed=True)
        self.assertTrue(args[2]['reuse_seed']); self.assertTrue(kw['auto_render'])
        service.render=lambda *a:a
        with patch('studio.clip_extension.input_contract',return_value={'picture_count':0,'video_count':0,'audio_count':0,'h3_mode':'x'}), patch('studio.clip_extension.validate_h3_prompt'):
            args=launch(service,child,'manual','prompt',reuse_seed=True)
        self.assertTrue(args[2]['reuse_seed'])

class SavedProfileSeedTests(unittest.TestCase):
    def test_saved_profile_retake_does_not_change_live_scene_or_take(self):
        from studio.seed_options import resolve_saved_profile_seed
        import copy
        live={'seed':42,'takes':[{'id':'ok','status':'completed','seed':42},{'id':'failed','status':'failed','seed':43}]}
        original=copy.deepcopy(live); profile={'seed':42,'seed_mode':'fixed'}
        with patch('studio.seed_options.secrets.randbelow',return_value=42):
            self.assertEqual(resolve_saved_profile_seed(profile,live,retake=True),44)
        self.assertEqual(profile['seed'],44); self.assertEqual(live,original)
        for parent in (False,True):
            profile={'seed':42,'seed_mode':'random'}
            with patch('studio.seed_options.secrets.randbelow',return_value=42):
                self.assertEqual(resolve_saved_profile_seed(profile,live,reuse_seed=True,parent=parent),44)
            success={'takes':[{'id':'ok','status':'completed','seed':42}]}
            profile={'seed':42,'seed_mode':'random'}
            self.assertEqual(resolve_saved_profile_seed(profile,success,reuse_seed=True,parent=parent),42)
        profile={'seed':42,'seed_mode':'fixed'}
        with patch('studio.seed_options.secrets.randbelow',return_value=42):
            self.assertEqual(resolve_saved_profile_seed(profile,live,retake=True,reuse_seed=True),44)
        profile={'seed':42,'seed_mode':'fixed'}
        with patch('studio.seed_options.secrets.randbelow',return_value=42):
            self.assertEqual(resolve_saved_profile_seed(profile,live,parent=True),44)

class ReservedHistoryTests(unittest.TestCase):
    def test_no_takes_retries_exclude_carried_seed_history(self):
        from studio.seed_options import resolve_video_attempt
        scene={'seed':42,'seed_mode':'fixed','takes':[],'_retake_seed_history':[42,43]}
        with patch('studio.seed_options.secrets.randbelow',return_value=42):
            self.assertEqual(resolve_video_attempt(scene),44)
        scene['seed']=99
        self.assertEqual(resolve_video_attempt(scene),99)
        failed={'seed':42,'seed_mode':'fixed','takes':[{'seed':42,'status':'failed'}]}
        with patch('studio.seed_options.secrets.randbelow',return_value=42):
            self.assertEqual(resolve_video_attempt(failed,reuse_seed=True),43)

if __name__=='__main__': unittest.main()
