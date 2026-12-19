import os
import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio.agent_console import AgentConsole, TOOLS
from studio.agent_wait import compact
from studio.storage import StudioError
import studio.render_preview as preview


class PreviewRevisionTests(unittest.TestCase):
    def make_console(self):
        c = AgentConsole.__new__(AgentConsole)
        c.service = SimpleNamespace(jobs={}, settings=SimpleNamespace(local_writer=SimpleNamespace()), closing=threading.Event())
        c.store = SimpleNamespace()
        c.job = lambda _: {'owned': True, 'project_id': 'p'}
        c.enabled = lambda: None
        c.private = Path(os.environ['MINIMAX_QA_WORK']) / self.id()
        c.lock = threading.RLock(); c.inflight = {}
        return c

    def test_read_edit_context_owned_and_project(self):
        c = self.make_console()
        value = {'project_id':'p', 'scene_index':0, 'take_id':'t', 'prompt':'exact', 'seed':123}
        with patch.object(preview, 'edit_context', return_value=value, create=True) as read:
            self.assertEqual(c._read('preview_edit', 'p', job_id='j'), value)
            read.assert_called_once_with(c.service, 'j')
            with self.assertRaises(StudioError): c._read('preview_edit', 'other', job_id='j')
            c.job = lambda _: {'owned':False, 'project_id':'p'}
            with self.assertRaises(StudioError): c._read('preview_edit', 'p', job_id='j')
            self.assertEqual(read.call_count, 1)
        read_tool = next(t for t in TOOLS if t['name'] == 'studio_read')
        self.assertIn('preview_edit', read_tool['inputSchema']['properties']['kind']['enum'])

    def test_revise_modes_and_boundaries(self):
        c = self.make_console()
        with patch.object(preview, 'revise', return_value={'job_id':'j','status':'revising','revision_job_id':None}, create=True) as revise:
            for payload in ({'mode':'prompt','prompt':'revised exact', 'feedback':'move left'}, {'mode':'seed','seed':42}):
                result = c.dispatch('preview_revise', 'p', {'job_id':'j', **payload})
                self.assertEqual(result['job_id'], 'j')
                revise.assert_called_with(c.service, 'j', payload)
            count = revise.call_count
            with self.assertRaises(StudioError): c.dispatch('preview_revise', 'p', {'job_id':'j','mode':'writer','feedback':'fix'})
            with self.assertRaises(StudioError): c.dispatch('preview_revise', 'other', {'job_id':'j','mode':'seed'})
            c.job = lambda _: {'owned':False, 'project_id':'p'}
            with self.assertRaises(StudioError): c.dispatch('preview_revise', 'p', {'job_id':'j','mode':'seed'})
            self.assertEqual(revise.call_count, count)

    def test_real_service_contract_without_starting_render(self):
        c = self.make_console()
        job = {'id':'j', 'project_id':'p', 'owned':True, 'status':'running', 'scene_index':0,
               'take_id':'t', 'preview_revision':1, 'preview':{'state':'ready'}, 'render_snapshot':{}}
        project = {'id':'p', 'revision':1, 'scenes':[{'takes':[{'id':'t','seed':1}]}]}
        job['render_snapshot'] = project
        c.service.jobs = {'j':job}
        c.service.agent_mode = True
        c.service.store = SimpleNamespace(lock=threading.RLock(), get=lambda _:project, project_dir=lambda _:Path('.'))
        c.service.persist_job = lambda _: None
        c.job = lambda _:job
        thread = SimpleNamespace(start=lambda:None)
        with patch.object(preview, 'read_json', return_value={'scene':{'prompt':'old','seed':1}}), \
             patch.object(preview, 'decide', return_value={}), \
             patch.object(preview.threading, 'Thread', return_value=thread):
            value = c._read('preview_edit', 'p', job_id='j')
            self.assertEqual(value['prompt'], 'old')
            prompt = 'integrated_multimodal_description: [Shot 1] Clouds move.\n\noverall_soundscape: Wind.\n\nnon_diegetic_music: N/A'
            data = {'job_id':'j','mode':'prompt','prompt':prompt,'seed':2}
            first = c.dispatch('preview_revise', 'p', data)
            self.assertEqual(first, {'job_id':'j','status':'revising','revision_job_id':None,'attempt':1})
            self.assertEqual(c.dispatch('preview_revise', 'p', data), first)
            self.assertEqual(job['preview_retake']['source']['take_id'], 't')
            with self.assertRaises(StudioError):
                c.dispatch('preview_revise', 'p', {**data,'prompt':'other'})

    def test_receipt_replayed_and_compact_keeps_link(self):
        c = self.make_console()
        args = {'action':'preview_revise','request_id':'same','project_id':'p','payload':{'job_id':'old','mode':'seed','seed':3},'summary':True}
        receipt = {'job_id':'old','status':'revising','revision_job_id':None}
        with patch.object(preview, 'revise', return_value=receipt, create=True) as revise:
            self.assertEqual(c.call('studio_do', args), receipt)
            self.assertEqual(c.call('studio_do', args), receipt)
            self.assertEqual(revise.call_count, 1)
            with self.assertRaises(StudioError):
                c.call('studio_do', {**args, 'payload':{'job_id':'old','mode':'seed','seed':4}})
        link = {'state':'started','render_job_id':'new'}
        self.assertEqual(compact('job', {'job_id':'old','preview_retake':link})['preview_retake'], link)

if __name__ == '__main__': unittest.main()
