import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from studio import engine_cache as ec


class CacheTests(unittest.TestCase):
    def setUp(self):
        base = Path(__file__).resolve().parents[1]/'runtime/tmp'
        base.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=base)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = self.root/'cache'
        self.cache.mkdir()
        self.state = self.cache/'state.json'
        self.src = self.root/'probe.py'
        self.src.write_text('value = 1')
        prefix = patch.object(sys, 'pycache_prefix', str(self.cache))
        prefix.start()
        self.addCleanup(prefix.stop)
        self.dest = Path(importlib.util.cache_from_source(str(self.src)))

    def build(self, sources=None):
        ec._build(self.cache, self.state, 'v1', sources or [self.src], threading.Event())
        return ec._read(self.state)

    def test_repeat_and_same_size_same_time_update(self):
        self.assertEqual(self.build()['written'], 1)
        self.assertEqual(self.build()['written'], 0)
        before = self.src.stat()
        self.src.write_text('value = 2')
        os.utime(self.src, ns=(before.st_atime_ns, before.st_mtime_ns))
        spec = importlib.util.spec_from_file_location('probe', self.src)
        # CPython detects the change even before maintenance gets a turn.
        with patch.object(sys, 'dont_write_bytecode', True):
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            self.assertEqual(mod.value, 2)
        self.assertEqual(self.build()['written'], 1)
        self.assertEqual(len(list(self.cache.rglob('*.pyc'))), 1)

    def test_damaged_payload_repaired_on_refresh(self):
        self.build()
        original = self.dest.read_bytes()
        self.dest.write_bytes(original[:16] + bytes(len(original)-16))
        self.assertEqual(self.build()['written'], 1)
        self.assertEqual(self.dest.read_bytes(), original)

    def test_removed_module_pruned_only_inside_cache(self):
        other = self.root/'other.py'
        other.write_text('x=3')
        self.build([self.src, other])
        old = Path(importlib.util.cache_from_source(str(other)))
        keep = self.root/old.name
        keep.write_bytes(b'outside')
        unknown = self.cache/'unrelated.pyc'
        unknown.write_bytes(b'private')
        other.unlink()
        self.build()
        ec._prune(self.cache, ['../'+keep.name], {})
        self.assertFalse(old.exists())
        self.assertEqual(keep.read_bytes(), b'outside')
        self.assertTrue(unknown.exists())

    def test_low_space_and_denied_write_retry(self):
        self.build()
        self.dest.unlink()
        with patch.object(ec.shutil, 'disk_usage') as usage:
            usage.return_value.free = 1
            self.assertIsNone(self.build()['ready'])
            self.assertFalse(self.dest.exists())
        with patch.object(ec.py_compile, 'compile', side_effect=PermissionError()):
            self.assertEqual(self.build()['errors'], 1)
        self.assertEqual(self.build()['ready'], 'v1')

    def test_compile_does_not_execute_module_and_bad_source_is_optional(self):
        self.src.write_text("raise RuntimeError('must never execute')")
        self.assertEqual(self.build()['errors'], 0)
        self.src.write_text('def broken(')
        self.assertIsNone(self.build()['ready'])

    def test_partial_run_resumes_without_duplicate(self):
        event = threading.Event()
        def sources():
            yield self.src
            event.set()
            yield self.src
        ec._build(self.cache, self.state, 'v1', sources(), event)
        self.assertIsNone(ec._read(self.state)['ready'])
        self.assertEqual(self.build()['written'], 0)

    def test_stop_and_replace_serialized(self):
        seen = []
        started = threading.Event()
        finished = threading.Event()
        def prepare(root, python, comfy, refresh, cancel):
            seen.append(python.name)
            if python.name == 'old':
                started.set()
                cancel.wait(3)
            else:
                finished.set()
        with patch.object(ec, '_prepare', side_effect=prepare):
            ec.schedule(self.root, 'old', 'comfy')
            self.assertTrue(started.wait(2))
            ec.schedule(self.root, 'old', 'comfy')
            ec.stop(self.root)
            ec.schedule(self.root, 'new', 'comfy')
            self.assertTrue(finished.wait(2))
        self.assertEqual(seen, ['old', 'new'])

    def test_version_change_invalidates_ready_marker(self):
        def signature():
            return ec._signature(self.root, self.root/'python.exe', self.root)
        before = signature()
        (self.root/'VERSION').write_text('2.0')
        self.assertNotEqual(signature(), before)
