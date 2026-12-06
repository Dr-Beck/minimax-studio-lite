"""The startup probe may replace a staged patch, but must not apply it."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from studio import auto_update, update_download, update_startup, update_trust
from studio.storage import atomic_json


class StartupLatestTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.state = self.root/'runtime/auto-update'
        self.ready = self.state/'ready.json'
        self.build = self.root/'BUILD.json'
        atomic_json(self.build, {'version':'1.10', 'edition':'lite'})
        old = self.release('1.11')
        name = old['version']+'-'+old['archive']['sha256']+'.zip'
        self.old_archive = self.state/'archives'/name
        self.old_archive.parent.mkdir(parents=True)
        self.old_archive.write_bytes(b'1.11')
        atomic_json(self.ready, {'schema':1, 'version':'1.11', 'archive':name,
                                'envelope':base64.b64encode(json.dumps(old).encode()).decode()})
        self.before = self.ready.read_bytes()
        self.next = self.release('1.12')
        self.requests = []
        self.corrupt = False
        auto_update._signed_payload.cache_clear()
        self.addCleanup(auto_update._signed_payload.cache_clear)
        # Only the transport and signature verifier are fixtures. Run the real
        # worker, ZIP digest checks and atomic receipt replacement.
        for mocked in (patch.dict(os.environ, MINIMAX_QA_WORK=''),
                       patch.object(update_download, '_client', return_value=self),
                       patch.object(update_trust, 'validate', side_effect=lambda raw, **kwargs: json.loads(raw))):
            mocked.start()
            self.addCleanup(mocked.stop)

    @staticmethod
    def release(version):
        data = version.encode()
        return {'version':version, 'archive':{'bytes':len(data),
                'sha256':hashlib.sha256(data).hexdigest(), 'url':'https://example.invalid/update.zip'}}

    def open(self, request, timeout):
        self.requests.append(request.full_url)
        if request.full_url == update_trust.LATEST_URL:
            return io.BytesIO(json.dumps(self.next).encode())
        return io.BytesIO(b'0000' if self.corrupt else b'1.12')

    def test_returns_with_latest_verified_receipt_before_application(self):
        update_startup.check(self.root)
        self.assertEqual(len(self.requests), 2)
        ready = json.loads(self.ready.read_bytes())
        self.assertEqual(ready['version'], '1.12')
        self.assertEqual((self.state/'archives'/ready['archive']).read_bytes(), b'1.12')
        self.assertEqual(json.loads(self.build.read_bytes())['version'], '1.10')
        self.assertEqual(self.old_archive.read_bytes(), b'1.11')

    def test_corrupt_replacement_preserves_old_receipt(self):
        self.corrupt = True
        update_startup.check(self.root)
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.ready.read_bytes(), self.before)

    def test_disabled_or_recovering_never_contacts_feed(self):
        atomic_json(self.root/'data/auto-update.json', {'enabled':False})
        update_startup.check(self.root)
        atomic_json(self.root/'data/auto-update.json', {'enabled':True})
        atomic_json(self.state/'transaction.json', {'version':'1.11'})
        update_startup.check(self.root)
        self.assertFalse(self.requests)
        self.assertEqual(self.ready.read_bytes(), self.before)
