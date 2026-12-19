import hashlib
import importlib.util
import os
from pathlib import Path
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('install_preview_decoder', ROOT / 'scripts/install_preview_decoder.py')
installer = importlib.util.module_from_spec(spec); spec.loader.exec_module(installer)


class InstallerTests(unittest.TestCase):
    def test_local_weights_and_bad_input_preserves_installed_file(self):
        qa = Path(os.environ['MINIMAX_QA_WORK']) / 'preview-decoder-test'
        qa.mkdir(parents=True, exist_ok=True)
        source = qa / 'source.safetensors'
        data = bytes(range(256)) * 29
        source.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        with patch.object(installer, 'SIZE', len(data)), patch.object(installer, 'SHA256', digest), \
             patch.object(installer.urllib.request, 'urlopen', side_effect=AssertionError('unexpected network')):
            target = installer.install(qa, source)
            self.assertEqual(target.stat().st_size, installer.SIZE)
            bad = qa / 'bad.safetensors'; bad.write_bytes(b'bad')
            with self.assertRaises(ValueError):
                installer.install(qa, bad)
            self.assertEqual(target.stat().st_size, installer.SIZE)
            self.assertFalse(list(target.parent.glob('.taeh3-*.tmp')))
            self.assertEqual(hashlib.sha256(target.read_bytes()).hexdigest(), digest)

if __name__ == '__main__': unittest.main()
