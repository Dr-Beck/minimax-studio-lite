import tempfile
import unittest
from pathlib import Path
from studio.storage import Store, StudioError

class DraftSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name))

    def test_create_retry_is_idempotent_after_reopen(self):
        first = self.store.create({'scene_count': 1, 'request_id': 'example-123'})
        second = Store(Path(self.temp.name)).create({'scene_count': 1, 'request_id': 'example-123'})
        self.assertEqual(first['id'], second['id'])
        self.assertEqual(len(self.store.list()), 1)

    def test_retry_rejects_changed_payload_and_trashed_project(self):
        payload = {'scene_count': 1, 'request_id': 'example-456'}
        project = self.store.create(payload)
        with self.assertRaises(StudioError):
            self.store.create({'scene_count': 2, 'request_id': 'example-456'})
        self.store.set_trashed(project['id'], project['revision'], True)
        with self.assertRaises(StudioError) as exc:
            self.store.create(payload)
        self.assertEqual(exc.exception.details['code'], 'create_request_closed')
        self.assertEqual(len(self.store.list(trashed=True)), 1)

    def test_completed_receipt_does_not_recreate_deleted_project(self):
        import shutil
        payload = {'scene_count': 1, 'request_id': 'example-deleted'}
        project = self.store.create(payload)
        shutil.rmtree(self.store.project_dir(project['id']))
        with self.assertRaises(StudioError):
            self.store.create(payload)
        self.assertEqual(self.store.list(), [])

    def test_interrupted_receipt_recovers_existing_project(self):
        from unittest.mock import patch
        import studio.storage as storage
        payload = {'scene_count': 1, 'request_id': 'example-interrupted'}
        original = storage.atomic_json
        def interrupted(path, data):
            if 'create-requests' in str(path) and data.get('complete'):
                raise OSError('simulated interruption after project write')
            return original(path, data)
        with patch.object(storage, 'atomic_json', side_effect=interrupted):
            with self.assertRaises(OSError): self.store.create(payload)
        first = self.store.list()[0]['id']
        self.assertEqual(self.store.create(payload)['id'], first)
        self.assertEqual(len(self.store.list()), 1)

    def test_retry_receipt_does_not_read_every_project(self):
        payload = {'scene_count': 1, 'request_id': 'example-789'}
        project = self.store.create(payload)
        from unittest.mock import patch
        with patch.object(self.store, 'list', side_effect=AssertionError('unexpected library scan')):
            self.assertEqual(self.store.create(payload)['id'], project['id'])

    def test_invalid_multiple_scene_update_is_atomic(self):
        p = self.store.create({'scene_count': 2})
        with self.assertRaises(StudioError):
            self.store.update(p['id'], {'revision': p['revision'], 'title': 'Changed', 'scenes': [{'index': 0, 'prompt': 'test'}, {'index': 0, 'prompt': 'other'}]})
        self.assertEqual(self.store.get(p['id']), p)

    def test_scene_id_mismatch_and_revision_conflict_are_atomic(self):
        p = self.store.create({'scene_count': 2})
        with self.assertRaises(StudioError):
            self.store.update(p['id'], {'revision': p['revision'], 'scenes': [{'index': 0, 'id': p['scenes'][1]['id'], 'prompt': 'test'}]})
        with self.assertRaises(StudioError):
            self.store.update(p['id'], {'revision': p['revision']-1, 'title': 'Changed'})
        self.assertEqual(self.store.get(p['id']), p)
