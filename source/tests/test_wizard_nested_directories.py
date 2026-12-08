"""Exercise nested installer paths, rollback and junction protection on Windows."""
import hashlib
import os
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]
INSTALLER = SOURCE / 'integrations/release-installer'
HARNESS = r'''
using System;
internal static partial class Installer {
    internal static int Test(string[] args) {
        try { ApplyWizard(args[0], false); return 0; }
        catch (Exception e) { Console.Error.WriteLine(e.ToString()); return 3; }
    }
}
class TestHarness { static int Main(string[] args) { return Installer.Test(args); } }
'''


def digest(data):
    return hashlib.sha256(data).hexdigest()


class WizardNestedDirectoriesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.name != 'nt':
            raise unittest.SkipTest('Windows installer test')
        cls.temp = tempfile.TemporaryDirectory()
        cls.base = Path(cls.temp.name)
        cls.entries = {
            'studio/motion/three_vendor/node_modules/three/package.json': b'{"fixture":true}',
            'studio/motion/three_vendor/node.exe': b'fixture',
            'bundle-manifest.json': b'{}', 'BUILD.json': b'{}',
        }
        harness = cls.base / 'Harness.cs'
        harness.write_text(HARNESS, encoding='utf-8')
        compiler = Path(os.environ['WINDIR']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
        cls.executables = {}
        for broken in (False, True):
            folder = cls.base / ('broken' if broken else 'valid')
            folder.mkdir()
            archive_path = folder / 'wizard.zip'
            with zipfile.ZipFile(archive_path, 'w') as archive:
                rows = []
                for name, value in cls.entries.items():
                    checksum = '0' * 64 if broken and name.endswith('package.json') else digest(value)
                    rows.append(f'{name} - {checksum}\n')
                    archive.writestr(name, value)
                archive.writestr('index', ''.join(rows))
            exe = folder / 'Test.exe'
            subprocess.run([str(compiler), '/nologo', '/codepage:65001', '/main:TestHarness', '/out:' + str(exe),
                            '/r:System.Web.Extensions.dll', '/r:System.IO.Compression.dll', '/r:System.IO.Compression.FileSystem.dll',
                            '/resource:' + str(archive_path) + ',wizard.zip', str(harness),
                            *map(str, INSTALLER.glob('*.cs'))], cwd=folder, check=True, capture_output=True)
            cls.executables[broken] = exe

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(dir=self.base))
        for folder in ('studio/motion', 'frontend', 'integrations/openclaw/minimax-studio'):
            (self.root / folder).mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.root)

    def run_installer(self, broken=False):
        return subprocess.run([str(self.executables[broken]), str(self.root)], capture_output=True, text=True, timeout=30)

    def test_creates_nested_directories_and_installs(self):
        result = self.run_installer()
        self.assertEqual(result.returncode, 0, result.stderr)
        for name, content in self.entries.items():
            self.assertEqual((self.root / name).read_bytes(), content)

    def test_failed_install_removes_only_created_empty_directories(self):
        result = self.run_installer(broken=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / 'studio/motion/three_vendor').exists())
        self.assertTrue((self.root / 'studio/motion').is_dir())

    def test_failed_install_keeps_preexisting_user_directory_and_file(self):
        folder = self.root / 'studio/motion/three_vendor'
        folder.mkdir()
        (folder / 'user.txt').write_text('keep', encoding='utf-8')
        result = self.run_installer(broken=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((folder / 'user.txt').read_text(encoding='utf-8'), 'keep')
        self.assertFalse((folder / 'node_modules').exists())

    def test_existing_junction_rejected_even_when_target_hash_matches(self):
        outside = self.base / ('outside-' + self.root.name)
        (outside / 'node_modules/three').mkdir(parents=True)
        (outside / 'node.exe').write_bytes(self.entries['studio/motion/three_vendor/node.exe'])
        (outside / 'node_modules/three/package.json').write_bytes(self.entries['studio/motion/three_vendor/node_modules/three/package.json'])
        junction = self.root / 'studio/motion/three_vendor'
        result = subprocess.run(['cmd', '/c', 'mklink', '/J', str(junction), str(outside)], capture_output=True, text=True)
        if result.returncode:
            self.skipTest('Creating a test junction is unavailable')
        try:
            result = self.run_installer()
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual((outside / 'node.exe').read_bytes(), self.entries['studio/motion/three_vendor/node.exe'])
        finally:
            os.rmdir(junction)


if __name__ == '__main__':
    unittest.main()
