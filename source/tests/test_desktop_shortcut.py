import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from studio import desktop_shortcut as shortcuts


@unittest.skipUnless(os.name == 'nt', 'Windows shortcuts')
class ShortcutTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.qa = Path(temp.name).resolve()
        self.root = self.qa / "Папка & проект's" / 'MiniMax Studio'
        self.root.mkdir(parents=True)
        self.exe = self.root / 'MiniMax Studio.exe'
        self.exe.touch()
        self.desktop = self.qa / 'Desktop/MiniMax Studio.lnk'
        self.programs = self.qa / 'Programs/MiniMax Studio.lnk'
        env = patch.dict(os.environ, MINIMAX_QA_WORK=str(self.qa))
        env.start()
        self.addCleanup(env.stop)

    def inspect(self, path):
        self.assertTrue(path.is_file())
        script = r'''
        [Console]::OutputEncoding = [Text.Encoding]::UTF8
        $s = New-Object -ComObject WScript.Shell
        $l = $s.CreateShortcut($env:TEST_LINK)
        @($l.TargetPath, $l.WorkingDirectory, $l.IconLocation, $l.Arguments) | ConvertTo-Json
        '''
        raw = subprocess.check_output(
            ['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script],
            env=dict(os.environ, TEST_LINK=str(path)), creationflags=subprocess.CREATE_NO_WINDOW)
        target, cwd, icon, args = json.loads(raw.decode('utf-8-sig'))
        self.assertEqual(Path(target), self.exe)
        self.assertEqual(Path(cwd), self.root)
        self.assertEqual(Path(icon.rsplit(',', 1)[0]), self.exe)
        self.assertFalse(args)

    def test_update_creates_both_and_only_explicit_install_restores(self):
        self.assertTrue(shortcuts.ensure_on_launch(self.root))
        self.inspect(self.desktop)
        self.inspect(self.programs)
        self.desktop.unlink()
        self.assertTrue(shortcuts.ensure_on_launch(self.root))
        self.assertFalse(self.desktop.exists())
        script = self.root / 'studio/desktop_shortcut.py'
        script.parent.mkdir()
        shutil.copyfile(shortcuts.__file__, script)
        subprocess.run([sys.executable, '-I', '-B', str(script), '--install'], check=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)
        self.inspect(self.desktop)
        self.assertEqual(list(self.programs.parent.iterdir()), [self.programs])

    def test_foreign_link_kept_without_duplicates(self):
        other = self.qa / 'Другой проект'
        other.mkdir()
        (other / self.exe.name).touch()
        shortcuts._create(self.desktop.parent, other / self.exe.name)
        original = self.desktop.read_bytes()
        self.assertTrue(shortcuts.install(self.root, restore=True))
        self.assertTrue(shortcuts.install(self.root, restore=True))
        self.assertEqual(self.desktop.read_bytes(), original)
        self.inspect(self.desktop.with_name('MiniMax Studio (2).lnk'))
        self.assertEqual(len(list(self.desktop.parent.glob('*.lnk'))), 2)

    def test_partial_failure_retries_only_missing_location(self):
        with patch.object(shortcuts, '_create', side_effect=[None, OSError()]):
            self.assertFalse(shortcuts.ensure_on_launch(self.root))
        with patch.object(shortcuts, '_create') as create:
            self.assertTrue(shortcuts.ensure_on_launch(self.root))
            create.assert_called_once_with(self.programs.parent, self.exe)

    def test_qa_refuses_other_roots_and_empty_override(self):
        with patch.object(shortcuts, '_create') as create:
            for invalid in ('', str(self.qa / 'other')):
                with patch.dict(os.environ, MINIMAX_QA_WORK=invalid):
                    self.assertFalse(shortcuts.ensure_on_launch(self.root))
            create.assert_not_called()
