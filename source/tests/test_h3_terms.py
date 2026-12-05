import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / 'source'
if not (SOURCE/'studio').is_dir(): SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE))
from studio import h3_terms
from studio.storage import StudioError
from studio.engine import Engine

class TermsTests(unittest.TestCase):
    def test_explicit_acceptance_and_bom(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(h3_terms.accepted(d))
            with self.assertRaises(StudioError): h3_terms.require(d)
            for payload in ({}, {'accept': True}, {'accept': 'true', 'version': h3_terms.VERSION}):
                with self.assertRaises(StudioError): h3_terms.accept(d, payload)
            self.assertFalse(h3_terms.accepted(d))
            h3_terms.accept(d, {'accept': True, 'version': h3_terms.VERSION})
            self.assertTrue(h3_terms.accepted(d))
            marker = Path(d) / 'data/private/h3-terms-v1.accepted'
            marker.write_bytes(('\ufeff  ' + h3_terms.VERSION + '  \n').encode('utf-8'))
            self.assertTrue(h3_terms.accepted(d))
            marker.write_text('other', encoding='utf-8')
            self.assertFalse(h3_terms.accepted(d))

    def test_h3_lora_download_requires_consent_before_start(self):
        from types import SimpleNamespace
        from studio.lora_downloads import LoraDownloads
        with tempfile.TemporaryDirectory() as d:
            manager = LoraDownloads(SimpleNamespace(store=SimpleNamespace(root=Path(d))))
            with self.assertRaises(StudioError) as error:
                manager.start('plan')
            self.assertEqual(error.exception.details['code'], 'h3_terms_required')
            self.assertEqual(manager.status()['status'], 'idle')

    def test_http_status_and_explicit_accept(self):
        from types import SimpleNamespace
        from studio.http import Handler
        with tempfile.TemporaryDirectory() as d:
            handler = object.__new__(Handler)
            handler.server = SimpleNamespace(service=SimpleNamespace(store=SimpleNamespace(root=Path(d))))
            handler.path = '/api/h3-terms'
            handler.command = 'GET'
            handler.send_json = lambda value, status=200: value
            self.assertFalse(handler.route()['accepted'])
            handler.path = '/api/h3-terms/accept'
            handler.command = 'POST'
            handler.json_body = lambda: {'accept': False, 'version': h3_terms.VERSION}
            with self.assertRaises(StudioError): handler.route()
            handler.json_body = lambda: {'accept': True, 'version': h3_terms.VERSION}
            self.assertTrue(handler.route()['accepted'])
            handler.path = '/api/h3-terms'
            handler.command = 'GET'
            self.assertTrue(handler.route()['accepted'])

    def test_h3_submission_blocked_but_unrelated_allowed(self):
        with tempfile.TemporaryDirectory() as d:
            store = type('Store', (), {'root': Path(d)})()
            settings = type('Settings', (), {'get': lambda self: {'comfy_url':'http://localhost'}})()
            engine = Engine(store, settings)
            graph = {'prompt': {'1': {'class_type': 'MiniMaxH3AddGuide', 'inputs': {}}}}
            other = {'prompt': {'1': {'class_type': 'RIFE', 'inputs': {}}}}
            with patch('studio.engine.request_json', return_value={'ok': True}) as request:
                with self.assertRaises(StudioError): engine.call('/prompt', graph)
                request.assert_not_called()
                self.assertEqual(engine.call('/prompt', other), {'ok': True})
                h3_terms.accept(d, {'accept':True, 'version':h3_terms.VERSION})
                self.assertEqual(engine.call('/prompt', graph), {'ok': True})

if __name__ == '__main__': unittest.main()
