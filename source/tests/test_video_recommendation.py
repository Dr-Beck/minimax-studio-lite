"""The recommended video pack is INT8, including after compact-only setup."""
from pathlib import Path
import sys, tempfile, unittest
from types import SimpleNamespace
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root if (root/'studio').is_dir() else root/'source'))
from studio import model_downloads as dl, h3_models as h3


class VideoChoice(unittest.TestCase):
    def test_offline_plan_after_compact_only_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'comfy').mkdir()
            (root/'main.py').touch()
            service = SimpleNamespace(store=SimpleNamespace(root=root),
                settings=SimpleNamespace(get=lambda: {'comfy_path': '.', 'h3_video_vae': 'minimax_h3_video_vae_int8_convrot.safetensors'}))
            manager = dl.ModelDownloads(service)
            with patch.object(dl, 'find_model', side_effect=lambda root, category, name, **kw: 'int4' in name):
                base = manager.plan(pack='recommended')['files']
                self.assertEqual(len([f for f in base if f['folder']=='diffusion_models' and 'int8' in f['name']]), 2)
                self.assertFalse(any('int4' in f['name'] for f in base))
                self.assertEqual(len([f for f in base if f['folder']=='loras']), 2)
                self.assertTrue(any('nvfp4' in f['name'] for f in base))
            with patch.object(dl, 'find_model', return_value=None):
                for pack in ('full','compact'):
                    files = manager.plan(pack=pack)['files']
                    self.assertEqual(len([f for f in files if f['folder']=='diffusion_models' and 'int4' in f['name']]), 2)

    def test_keep_compact_usable_but_prefer_int8(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for mode in ('ref2va','fl2va'):
                models = [root/'a_int4.safetensors']
                info = dict(mode_known=True, modes=[mode], experimental_modes=[])
                with patch.object(h3,'resolve_model',return_value=None), patch.object(h3,'model_bases',return_value=[root]), \
                     patch.object(h3,'iter_model_files',return_value=models), patch.object(h3,'safe_model_file',return_value=True), \
                     patch.object(h3,'inspect',return_value=info):
                    self.assertEqual(h3.automatic_model(root,mode)['model'],models[0].name)
                    models.append(root/'other_int8.safetensors')
                    self.assertEqual(h3.automatic_model(root,mode)['model'],models[1].name)
                with patch.object(h3,'resolve_model',return_value=True):
                    self.assertIn('int8',h3.automatic_model(root,mode,device={'memory_total_mb':8192})['model'])

if __name__=='__main__': unittest.main()
