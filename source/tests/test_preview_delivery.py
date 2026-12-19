"""Offline packaging only. No Studio instance, model server, downloads or GPU."""
import hashlib
import io
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE))
from studio import cumulative_patch, lite_from_full, patch_installer, preview_decoder as decoder
from studio.distribution_layout import destination
from studio.lite_models import LITE_BUNDLED_MODELS
from studio.overlay_update import bases_folder
from studio.portable import distribution_files
from studio.storage import atomic_json, read_json
from studio.update_download import extract
from studio.verify_lite_release import verify


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def row(root, name):
    path = root / name
    return {'path': name, 'bytes': path.stat().st_size, 'sha256': patch_installer.digest(path)}


class PreviewDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=os.environ['MINIMAX_QA_WORK'])
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.code, self.resources = self.root / 'source', self.root / 'resources'
        self.raw = self.resources / decoder.RAW_PATH
        self.asset = decoder.PREVIEW_ASSET
        # Exercise the actual pinned decoder if the publisher supplied a local copy.
        path = os.environ.get('MINIMAX_QA_DECODER')
        data = Path(path).read_bytes() if path else b'fixture decoder'
        write(self.raw, data)
        expected = decoder.SMALL_MODELS[self.asset]
        if not path:
            archive = io.BytesIO()
            info = zipfile.ZipInfo(decoder.MEMBER)
            info.create_system, info.external_attr = 0, 0x20
            with zipfile.ZipFile(archive, 'w') as stream:
                stream.writestr(info, data)
            expected = hashlib.sha256(archive.getvalue()).hexdigest()
            self.enterContext(patch.multiple(decoder, RAW_SIZE=len(data), RAW_SHA256=hashlib.sha256(data).hexdigest(),
                                             PACKAGE_SIZE=len(archive.getvalue())))
        self.enterContext(patch.dict(decoder.SMALL_MODELS, {self.asset: expected}, clear=True))
        self.enterContext(patch.dict(LITE_BUNDLED_MODELS, {}, clear=True))
        self.enterContext(patch('urllib.request.urlopen', side_effect=AssertionError('unexpected network')))
        self.enterContext(patch.object(patch_installer, 'ensure_idle'))  # No process enumeration in unit tests.
        write(self.code / decoder.PREVIEW_LICENSE, (SOURCE / decoder.PREVIEW_LICENSE).read_bytes())
        write(self.code / decoder.NODE, b'# fixture preview node')
        write(self.code / 'studio/patch_installer.py', (SOURCE / 'studio/patch_installer.py').read_bytes())

    def test_exact_package_only_and_read_without_extraction(self):
        write(self.code / 'studio/preview_assets/other.safetensors', b'not a decoder')
        write(self.code / 'studio/preview_assets/other.zip', b'not a decoder')
        entries = list(distribution_files(self.code, directories=('studio',), include_files=False, resource_root=self.resources))
        self.assertEqual({name for _, name in entries}, {self.asset, decoder.PREVIEW_LICENSE, 'studio/patch_installer.py'})
        package = next(p for p, n in entries if n == self.asset)
        self.assertEqual(decoder.read_weights(package), self.raw.read_bytes())
        self.assertFalse((self.code / decoder.RAW_PATH).exists())
        self.assertFalse((self.resources / self.asset).exists())
        self.assertTrue(patch_installer.permitted(self.asset))
        for path in (decoder.RAW_PATH, 'studio/preview_assets/other.zip', 'studio/preview_assets/taeh3.safetensors',
                     'engine/models/vae_approx/unknown.onnx', 'studio/preview_assets/../taeh3.zip'):
            self.assertFalse(patch_installer.permitted(path))
        self.raw.write_bytes(b'wrong size')
        with self.assertRaises(ValueError):
            decoder.package(self.code, self.resources)
        decoder.verify_package(package)
        write(self.code / self.asset, package.read_bytes())
        self.assertEqual(decoder.package(self.code), self.code / self.asset)
        with (self.code / self.asset).open('r+b') as out:
            out.write(b'XX')
        with self.assertRaises(ValueError):
            decoder.package(self.code)

    def test_full_lite_cumulative_and_legacy_application(self):
        full = destination(self.root, 'full')
        lite = destination(self.root, 'lite')
        write(self.code / 'VERSION', b'1.189')
        write(full / 'VERSION', b'1.189')
        write(full / 'DISTRIBUTION_VERSION', b'1.0')
        names = ['VERSION', 'DISTRIBUTION_VERSION', 'integrations/release/model-allowlist.json']
        atomic_json(full / names[2], {'files': []})
        for source, name in distribution_files(self.code, directories=('studio', 'engine/custom_nodes/studio_bridge'),
                                                include_files=False, resource_root=self.resources):
            (full / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, full / name)
            names.append(name)
        manifest = {'schema': 1, 'includes_models': True, 'public_sanitized': True, 'files': [row(full, n) for n in names]}
        build = {'edition': 'full', 'version': '1.189', 'distribution_version': '1.0', 'source_commit': 'fixture'}
        atomic_json(full / 'bundle-manifest.json', manifest)
        atomic_json(full / 'BUILD.json', build)
        lite_from_full.build(full, lite, strict_tree=True)
        verify(full, lite, hash_lite=True)
        for edition in ('full', 'lite'):
            atomic_json(bases_folder(self.root) / (edition + '.json'), {'edition': edition, 'version': '1.188', 'files': []})
        result = cumulative_patch.publish(self.root, self.code, minimum='1.188')
        package = extract(result['path'], self.root / 'package')
        entries = read_json(package / 'patch.json')['files']
        self.assertEqual([r['editions'] for r in entries if r['path'] == self.asset], [['full', 'lite']])
        self.assertFalse(any(r['path'].endswith('.safetensors') for r in entries))
        for edition in ('full', 'lite'):
            installed = self.root / ('installed-' + edition)
            write(installed / 'MiniMax Studio.exe', b'fixture')
            write(installed / decoder.RAW_PATH, b'user-owned')
            atomic_json(installed / 'BUILD.json', dict(build, edition=edition, version='1.188'))
            atomic_json(installed / 'bundle-manifest.json', {'files': []})
            patch_installer.apply(package, installed)
            self.assertEqual(decoder.read_weights(installed / self.asset), self.raw.read_bytes())
            self.assertEqual((installed / decoder.RAW_PATH).read_bytes(), b'user-owned')
        with (lite / self.asset).open('r+b') as out:
            out.write(b'XX')
        with self.assertRaisesRegex(ValueError, 'TAEH3'):
            verify(full, lite, hash_lite=False)
        with self.assertRaisesRegex(ValueError, 'TAEH3'):
            cumulative_patch.publish(self.root, self.code, minimum='1.188')
        write(full / decoder.PREVIEW_LICENSE, b'')
        with self.assertRaisesRegex(ValueError, 'TAEH3'):
            decoder.check_release(full, {r['path']: r for r in manifest['files']})

    def test_old_release_and_missing_resource(self):
        decoder.check_release(self.code, {'VERSION': {}})
        with self.assertRaisesRegex(ValueError, 'TAEH3'):
            decoder.check_release(self.code, {decoder.NODE: {}})
        with self.assertRaisesRegex(ValueError, 'TAEH3'):
            decoder.package(self.code)
