import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest

from studio.setup_welcome import mark_shown, should_show


class SetupWelcomeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / 'BUILD.json').write_text('{"edition":"lite"}', encoding='utf8')
        self.store = SimpleNamespace(root=root, data=root / 'data', lock=threading.RLock(),
                                     list=lambda **kwargs: ['existing project'])
        self.store.data.mkdir()

    def launch(self):
        return SimpleNamespace(store=self.store, jobs={})

    def test_once_per_service_even_with_projects_and_legacy_marker(self):
        marker = self.store.data / 'setup-welcome.json'
        marker.write_text(json.dumps(dict(shown=True, parallel_shown=True)), encoding='utf8')
        before = marker.read_bytes()
        first = self.launch()
        self.assertTrue(should_show(first))
        mark_shown(first)
        self.assertFalse(should_show(first))
        self.assertTrue(should_show(self.launch()))
        self.assertEqual(marker.read_bytes(), before)

    def test_skip_other_editions_and_active_jobs(self):
        service = self.launch()
        service.jobs['clip'] = dict(status='running')
        self.assertFalse(should_show(service))
        service.jobs.clear()
        self.assertTrue(should_show(service))
        (self.store.root / 'BUILD.json').write_text('{"edition":"development"}', encoding='utf8')
        self.assertFalse(should_show(service))
