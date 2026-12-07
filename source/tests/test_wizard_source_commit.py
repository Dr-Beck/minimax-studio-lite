import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'integrations/release-installer'))
import wizard_overlay
import cuda_base


class WizardSourceCommitTests(unittest.TestCase):
    def test_release_commit_survives_cuda_metadata_specialization(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            manifest = {'files': [], 'directories': [], 'includes_models': False}
            info = {'source_commit': 'a' * 40, 'public_sanitized': True, 'edition': 'lite',
                    'local_overlay_sha256': {}, 'updated': []}
            for name, value in (('BUILD.json', info), ('bundle-manifest.json', manifest)):
                (base / name).write_bytes(wizard_overlay.encode(value))
            hashes = {n: wizard_overlay.sha((base / n).read_bytes()) for n in wizard_overlay.BASE}
            archive = base / 'wizard.zip'
            with patch.object(wizard_overlay, 'BASE', hashes), patch.object(wizard_overlay, 'FILES', ['VERSION']):
                wizard_overlay.build(base, archive, source_commit='B' * 40)
            with zipfile.ZipFile(archive) as z:
                build = json.loads(z.read('BUILD.json'))
                self.assertEqual(build['source_commit'], 'b' * 40)
                self.assertEqual(build['base_source_commit'], 'a' * 40)
                specialized = cuda_base.metadata({n: z.read(n) for n in cuda_base.METADATA})
                cuda = json.loads(specialized['BUILD.json'])
                self.assertEqual(cuda['source_commit'], build['source_commit'])
                self.assertEqual(cuda['base_source_commit'], build['base_source_commit'])
                line = next(s for s in z.read('index').decode().splitlines() if s.startswith('BUILD.json '))
                self.assertEqual(line.rsplit(' ', 1)[1], wizard_overlay.sha(z.read('BUILD.json')))

    def test_rejects_invalid_commit_before_writing(self):
        with self.assertRaises(ValueError):
            wizard_overlay.build('missing', 'missing', source_commit='short')


if __name__ == '__main__':
    unittest.main()
