import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from studio.discovery import Discovery


class EngineSelectionTest(unittest.TestCase):
    def test_selection_and_files_refresh_independently_of_server_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            local, other = root / 'Studio', root / 'Other'
            settings = dict(comfy_path='Studio/../Studio', python_path='runtime/python.exe')
            discovery = Discovery(SimpleNamespace(store=SimpleNamespace(root=root),
                                                 settings=SimpleNamespace(get=lambda: settings)))

            def inspect(root, path, python, encoder):
                return dict(path=str(path), python_path=python, ready=(path / 'ready').exists())

            with patch('studio.discovery.installation_paths', return_value=[other, local]), \
                    patch('studio.discovery.inspect_installation', side_effect=inspect), \
                    patch('studio.discovery.discover_servers', return_value=[]):
                first = discovery.scan()['installations']
                self.assertEqual([False, True], [i['selected'] for i in first])
                self.assertFalse(first[1]['ready'])
                local.mkdir()
                (local / 'ready').touch()
                discovery.servers()
                self.assertTrue(discovery.scan()['installations'][1]['ready'])
                settings['comfy_path'] = str(other)
                changed = discovery.scan()['installations']
                self.assertEqual([True, False], [i['selected'] for i in changed])
                self.assertEqual(['runtime/python.exe', ''], [i['python_path'] for i in changed])
