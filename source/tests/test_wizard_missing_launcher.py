"""Exercise the real Windows installer transaction with synthetic fixtures only."""
import hashlib
import json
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
        Console.OutputEncoding=System.Text.Encoding.UTF8;
        System.Threading.Thread.CurrentThread.CurrentUICulture = System.Globalization.CultureInfo.GetCultureInfo("en-US");
        try {
            string path=ExistingLite(args[0]);
            if(path==null) { Console.WriteLine("NOT_FOUND"); return 2; }
            Console.WriteLine("FOUND " + CheckInstalled(path));
            if(args.Length>1 && args[1]=="apply") ApplyWizard(path,true);
            return 0;
        } catch(Exception e) { Console.Error.WriteLine(e.Message); return 3; }
    }
}
class TestHarness { static int Main(string[] args) { return Installer.Test(args); } }
'''


def sha(data):
    return hashlib.sha256(data).hexdigest()


class WizardMissingLauncherTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.name != 'nt':
            raise unittest.SkipTest('Windows installer test')
        cls.temp = tempfile.TemporaryDirectory()
        cls.base = Path(cls.temp.name)
        cls.old_launcher = b'synthetic old launcher; not executable'
        cls.new_launcher = b'synthetic new launcher; not executable'
        cls.before = {'VERSION': b'1.173\n', 'MiniMax Studio.exe': cls.old_launcher,
                      'BUILD.json': json.dumps({'edition': 'lite', 'public_sanitized': True, 'version': '1.173'}).encode()}
        cls.after = {'VERSION': b'1.174\n', 'MiniMax Studio.exe': cls.new_launcher,
                     'BUILD.json': json.dumps({'edition': 'lite', 'public_sanitized': True, 'version': '1.174'}).encode()}
        inventory = {'files': [{'path': 'untouched.dat', 'bytes': 3, 'sha256': sha(b'abc')}], 'directories': []}
        manifest = json.dumps(inventory).encode()
        cls.before['bundle-manifest.json'] = manifest
        cls.after['bundle-manifest.json'] = manifest
        order = ['VERSION', 'MiniMax Studio.exe', 'bundle-manifest.json', 'BUILD.json']
        with zipfile.ZipFile(cls.base / 'wizard.zip', 'w') as archive:
            for name in order:
                archive.writestr(name, cls.after[name])
            archive.writestr('index', ''.join(f'{name} {sha(cls.before[name])} {sha(cls.after[name])}\n' for name in order))
        (cls.base / 'Harness.cs').write_text(HARNESS, encoding='utf-8')
        csc = Path(os.environ['WINDIR']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
        cls.exe = cls.base / 'Test.exe'
        subprocess.run([str(csc), '/nologo', '/codepage:65001', '/main:TestHarness', '/out:' + str(cls.exe),
                        '/r:System.Web.Extensions.dll', '/r:System.IO.Compression.dll', '/r:System.IO.Compression.FileSystem.dll',
                        '/resource:' + str(cls.base / 'wizard.zip') + ',wizard.zip', str(cls.base / 'Harness.cs'),
                        *map(str, INSTALLER.glob('*.cs'))], cwd=cls.base, check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(dir=self.base))
        for folder in ('studio', 'frontend', 'integrations/openclaw/minimax-studio', 'runtime/python'):
            (self.root / folder).mkdir(parents=True, exist_ok=True)
        for file in ('python.exe', 'pythonw.exe'):
            (self.root / 'runtime/python' / file).write_bytes(b'synthetic runtime; never executed')
        for name, value in self.before.items():
            (self.root / name).write_bytes(value)

    def tearDown(self):
        shutil.rmtree(self.root)

    def run_installer(self, *args):
        return subprocess.run([str(self.exe), str(self.root), *args], capture_output=True, text=True, encoding='utf-8', timeout=20)

    def test_missing_old_launcher_updates_to_new_version(self):
        (self.root / 'MiniMax Studio.exe').unlink()
        result = self.run_installer('apply')
        self.assertEqual(result.returncode, 0, (result.stdout, result.stderr))
        self.assertEqual((self.root / 'MiniMax Studio.exe').read_bytes(), self.new_launcher)
        self.assertEqual((self.root / 'VERSION').read_bytes(), self.after['VERSION'])

    def test_missing_current_or_newer_launcher_is_not_repaired(self):
        for version in ('1.174', '1.175'):
            (self.root / 'MiniMax Studio.exe').unlink(missing_ok=True)
            (self.root / 'VERSION').write_text(version, encoding='utf-8')
            (self.root / 'BUILD.json').write_text(json.dumps({'edition': 'lite', 'public_sanitized': True, 'version': version}), encoding='utf-8')
            result = self.run_installer('apply')
            self.assertEqual(result.returncode, 3, (result.stdout, result.stderr))
            self.assertIn('protection history', result.stderr.lower())
            self.assertFalse((self.root / 'MiniMax Studio.exe').exists())

    def test_missing_launcher_with_newer_version_file_is_not_repaired(self):
        (self.root / 'MiniMax Studio.exe').unlink()
        (self.root / 'VERSION').write_text('1.174', encoding='utf-8')
        result = self.run_installer('apply')
        self.assertEqual(result.returncode, 3, (result.stdout, result.stderr))
        self.assertFalse((self.root / 'MiniMax Studio.exe').exists())

    def test_missing_launcher_in_non_lite_folder_is_not_updated(self):
        (self.root / 'MiniMax Studio.exe').unlink()
        (self.root / 'BUILD.json').write_text(json.dumps({'edition': 'full', 'public_sanitized': True, 'version': '1.173'}), encoding='utf-8')
        result = self.run_installer('apply')
        self.assertEqual(result.returncode, 3, (result.stdout, result.stderr))
        self.assertFalse((self.root / 'MiniMax Studio.exe').exists())

    def test_changed_launcher_is_not_overwritten(self):
        launcher = self.root / 'MiniMax Studio.exe'
        launcher.write_bytes(b'changed by user')
        result = self.run_installer('apply')
        self.assertEqual(result.returncode, 3, (result.stdout, result.stderr))
        self.assertEqual(launcher.read_bytes(), b'changed by user')
        self.assertEqual((self.root / 'VERSION').read_bytes(), self.before['VERSION'])

    def test_missing_launcher_needs_matching_inventory(self):
        (self.root / 'MiniMax Studio.exe').unlink()
        (self.root / 'bundle-manifest.json').write_text(json.dumps({'files': [{'path': 'unrelated', 'bytes': 1, 'sha256': 'x'}]}), encoding='utf-8')
        result = self.run_installer('apply')
        self.assertEqual(result.returncode, 3, (result.stdout, result.stderr))
        self.assertFalse((self.root / 'MiniMax Studio.exe').exists())
        self.assertEqual((self.root / 'VERSION').read_bytes(), self.before['VERSION'])

    def test_missing_launcher_is_not_a_license_to_overwrite_changed_files(self):
        (self.root / 'MiniMax Studio.exe').unlink()
        (self.root / 'VERSION').write_text('1.172', encoding='utf-8')
        result = self.run_installer('apply')
        self.assertEqual(result.returncode, 3, (result.stdout, result.stderr))
        self.assertFalse((self.root / 'MiniMax Studio.exe').exists())
        self.assertEqual((self.root / 'VERSION').read_text(encoding='utf-8'), '1.172')


if __name__ == '__main__':
    unittest.main()
