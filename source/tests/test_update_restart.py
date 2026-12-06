import json
import os
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace as Obj
import unittest

from studio.storage import StudioError
from studio.update_restart import request_restart


class RestartTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.signal = root / 'runtime/auto-update' / ('restart-%d.json' % os.getppid())
        self.signal.parent.mkdir(parents=True)
        self.status = dict(enabled=True, state='ready', version='1.167')
        self.service = Obj(desktop_owner=os.getppid(), desktop_mode=True, jobs={},
                           auto_update=Obj(lock=threading.RLock(), status=lambda: self.status),
                           engine=Obj(status=lambda: dict(status='offline')),
                           store=Obj(root=root, lock=threading.RLock()))
        self.server = Obj(service=self.service)

    def test_never_closes_busy_or_unready_window(self):
        for key, value in [('enabled', False), ('state', 'idle'), ('version', '1.168')]:
            previous = self.status[key]
            self.status[key] = value
            with self.assertRaises(StudioError):
                request_restart(self.server, '1.167')
            self.status[key] = previous
        self.service.jobs['video'] = dict(status='running')
        with self.assertRaises(StudioError):
            request_restart(self.server, '1.167')
        self.assertFalse(self.signal.exists())

    def test_handoff_only_to_owner(self):
        seen = []
        def launcher():
            for response in ('windows', 'closing'):
                for _ in range(150):
                    if self.signal.exists():
                        break
                    time.sleep(.02)
                seen.append(json.loads(self.signal.read_bytes()))
                self.signal.unlink()
                self.signal.with_name(self.signal.name + '.reply').write_text(response)
        worker = threading.Thread(target=launcher, daemon=True)
        worker.start()
        with self.assertRaises(StudioError):
            request_restart(self.server, '1.167')
        self.assertEqual(request_restart(self.server, '1.167'), {'requested': True})
        worker.join(2)
        self.assertEqual([item['backend'] for item in seen], [os.getpid()] * 2)
        self.assertEqual([item['version'] for item in seen], ['1.167'] * 2)
