"""Regression tests for receipts crossing a desktop restart."""
import base64
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from studio import auto_update as updater


class UpdateRefreshTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.service = SimpleNamespace(store=SimpleNamespace(root=self.root),
                                       agent_mode=False, closing=threading.Event())
        self.addCleanup(self.service.closing.set)
        self.base = self.root/'runtime/auto-update'
        self.ready = self.base/'ready.json'
        self.transaction = self.base/'transaction.json'
        self.archives = self.base/'archives'
        self.archives.mkdir(parents=True)
        self.build('1.165')
        self.mock(patch.dict(os.environ, MINIMAX_QA_WORK=''))
        # Simulate the signed source offline. Keep receipt parsing, version
        # comparison, scheduling, state changes and atomic file writes real.
        updater._signed_payload.cache_clear()
        self.addCleanup(updater._signed_payload.cache_clear)
        self.mock(patch.object(updater.update_trust, 'validate',
                               side_effect=lambda raw, **kw: json.loads(raw)))
        self.check = self.mock(patch.object(updater.update_download, 'check',
                                           return_value=self.release('1.167')))
        self.download = self.mock(patch.object(updater.update_download, 'download',
                                              side_effect=self.fetch))

    def mock(self, manager):
        result = manager.start()
        self.addCleanup(manager.stop)
        return result

    def build(self, version):
        updater.atomic_json(self.root/'BUILD.json', dict(edition='lite', version=version))

    @staticmethod
    def release(version):
        data = version.encode()
        payload = dict(version=version, archive=dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest()))
        return payload, json.dumps(payload).encode()

    def fetch(self, payload, folder, **kwargs):
        archive = folder/(payload['version']+'-'+payload['archive']['sha256']+'.zip')
        archive.write_bytes(payload['version'].encode())
        return archive

    def stage(self, version):
        payload, raw = self.release(version)
        archive = self.fetch(payload, self.archives)
        updater.atomic_json(self.ready, dict(schema=1, archive=archive.name, version=version,
                                             envelope=base64.b64encode(raw).decode()))
        return archive

    def run_check(self, client):
        client.begin(automatic=True)
        client.worker.join(3)
        self.assertFalse(client.worker.is_alive())
        return client.status()

    def test_startup_waits_for_health_cleanup_and_then_fetches_next(self):
        self.stage('1.165')
        self.transaction.write_text('{}')
        client = updater.AutoUpdate(self.service)
        self.assertIsNone(client.status()['version'])
        waiting = threading.Event()
        real_wait = self.service.closing.wait

        def observed_wait(timeout):
            waiting.set()
            return real_wait(timeout)

        with patch.object(self.service.closing, 'wait', observed_wait):
            client.begin(automatic=True)
            self.assertTrue(waiting.wait(2))
            self.check.assert_not_called()
            self.assertTrue(self.ready.exists())
            self.ready.unlink()
            self.transaction.unlink()
            client.worker.join(3)
        self.assertEqual(client.status()['version'], '1.167')
        self.assertEqual(json.loads(self.ready.read_bytes())['version'], '1.167')
        self.check.assert_called_once_with('1.165', 'lite')

    def test_current_or_older_receipt_never_prompts_restart(self):
        for version in ('1.165', '1.99'):
            self.stage(version)
            status = updater.AutoUpdate(self.service).status()
            self.assertEqual(status['state'], 'idle')
            self.assertIsNone(status['version'])

    def test_disk_changes_invalidate_cached_ready(self):
        archive = self.stage('1.166')
        client = updater.AutoUpdate(self.service)
        self.assertEqual(client.status()['state'], 'ready')
        archive.unlink()
        self.assertEqual(client.status()['state'], 'idle')
        self.stage('1.166')
        client = updater.AutoUpdate(self.service)
        self.ready.unlink()
        self.assertIsNone(client.status()['version'])

    def test_newer_release_supersedes_pending_receipt(self):
        previous = self.stage('1.166')
        client = updater.AutoUpdate(self.service)
        self.assertEqual(client.status()['version'], '1.166')
        result = self.run_check(client)
        self.assertEqual((result['state'], result['version']), ('ready', '1.167'))
        self.assertTrue(previous.is_file())
        self.assertEqual(json.loads(self.ready.read_bytes())['version'], '1.167')

    def test_pending_survives_offline_and_failed_replacement(self):
        self.stage('1.166')
        original = self.ready.read_bytes()
        client = updater.AutoUpdate(self.service)
        self.check.side_effect = OSError('offline')
        self.assertEqual(self.run_check(client)['version'], '1.166')
        self.check.side_effect = None
        self.download.side_effect = ValueError('bad ZIP')
        result = self.run_check(client)
        self.assertEqual((result['state'],result['version']), ('ready','1.166'))
        self.assertEqual(original, self.ready.read_bytes())

    def test_older_feed_cannot_replace_newer_staged_patch(self):
        self.stage('1.168')
        client = updater.AutoUpdate(self.service)
        self.assertEqual(self.run_check(client)['version'], '1.168')
        self.download.assert_not_called()

    def test_unchanged_release_keeps_ready_without_another_download(self):
        self.stage('1.167')
        client = updater.AutoUpdate(self.service)
        self.assertEqual(self.run_check(client)['state'], 'ready')
        self.check.assert_called_once()
        self.download.assert_not_called()

    def record(self, status, version='1.166'):
        payload, _ = self.release(version)
        updater.atomic_json(self.base/'last-result.json', dict(
            status=status, version=version, sha256=payload['archive']['sha256'],
            message='private filename and confidential error details'))

    def test_deferred_patch_can_be_retried_without_exposing_private_error(self):
        self.stage('1.166')
        self.record('deferred')
        client = updater.AutoUpdate(self.service)
        status = client.status()
        self.assertEqual((status['state'],status['install_issue']), ('ready','deferred'))
        self.assertNotIn('private filename', str(status))
        self.assertIsNone(self.run_check(client)['install_issue'])

    def test_rejected_version_is_explained_and_next_release_still_stages(self):
        self.record('rejected')
        client = updater.AutoUpdate(self.service)
        self.check.return_value = self.release('1.166')
        status = self.run_check(client)
        self.assertEqual((status['state'],status['install_issue']), ('error','rejected'))
        self.assertNotIn('private filename', str(status))
        self.download.assert_not_called()
        self.check.return_value = self.release('1.167')
        status = self.run_check(client)
        self.assertEqual((status['state'],status['install_issue']), ('ready',None))

    def test_old_failure_does_not_follow_already_installed_version(self):
        self.record('rejected','1.165')
        client = updater.AutoUpdate(self.service)
        self.assertIsNone(client.status()['install_issue'])

    def test_rollback_failure_is_visible_and_does_not_request_restart(self):
        self.stage('1.166')
        self.record('rollback_failed')
        client = updater.AutoUpdate(self.service)
        status = self.run_check(client)
        self.assertEqual((status['state'],status['install_issue']), ('error','rollback_failed'))
        self.assertNotIn('private filename', str(status))
        self.download.assert_not_called()

    def test_malformed_receipt_does_not_block_repair(self):
        self.ready.write_text('{')
        client = updater.AutoUpdate(self.service)
        self.assertEqual(client.status()['state'], 'idle')
        self.assertEqual(self.run_check(client)['version'], '1.167')

    def test_close_after_atomic_write_keeps_receipt(self):
        client = updater.AutoUpdate(self.service)
        store = updater.atomic_json

        def close_after_write(path, data):
            store(path, data)
            if path == self.ready:
                self.service.closing.set()

        with patch.object(updater, 'atomic_json', side_effect=close_after_write):
            self.run_check(client)
        self.assertEqual(json.loads(self.ready.read_bytes())['version'], '1.167')
