"""The first video kit and explicit model downloads use separate, pinned lists."""
import os
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
if not (ROOT / 'studio').is_dir():
    ROOT = ROOT / 'source'
sys.path.insert(0, str(ROOT))
from studio import model_downloads as dl

EXTRA = {
    'ref2va': 'minimax_h3_ref2va_pruned_int4_convrot.safetensors',
    'fl2va': 'minimax_h3_fl2va_pruned_int4_convrot.safetensors',
    'encoder': 'qwen3vl_32b_minimax_h3_int8_convrot.safetensors',
    'vae': 'minimax_h3_video_vae_fp16.safetensors',
}


class ModelSelection(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root/'comfy').mkdir()
        (root/'main.py').touch()
        settings = SimpleNamespace(get=lambda: dict(comfy_path='.', h3_video_vae=EXTRA['vae']), update=Mock())
        self.service = SimpleNamespace(store=SimpleNamespace(root=root, lock=threading.RLock()),
                                       settings=settings, discovery=SimpleNamespace(cached=None), jobs={})
        self.manager = dl.ModelDownloads(self.service)

    def test_standard_omits_four_alternatives_even_if_old_settings_select_fp16(self):
        with patch.object(dl, 'find_model', return_value=None):
            plan = self.manager.plan(pack='standard')
        self.assertEqual(plan['bytes'], 63620700367)
        self.assertEqual(len(plan['files']), 7)
        self.assertEqual({row[1] for row in dl.full_catalog()} - {f['name'] for f in plan['files']},
                         set(EXTRA.values()))
        self.assertTrue(any('audio_vae' in f['name'] for f in plan['files']))
        self.assertEqual(sum(f['folder'] == 'loras' for f in plan['files']), 2)

    def test_picker_lists_only_selectable_weights_and_plans_independent_files(self):
        options = dl.selectable_models()
        self.assertEqual({f['field']:f['name'] for f in options if f['name'] in EXTRA.values()}, EXTRA)
        self.assertFalse(any('audio_vae' in f['name'] or 'turbo' in f['name'] for f in options))
        with patch.object(dl, 'find_model', return_value=None):
            for name in EXTRA.values():
                plan = self.manager.plan(pack=[name])
                self.assertEqual([f['name'] for f in plan['files']], [name])
        with patch.object(dl, 'find_model', side_effect=lambda _, folder, name, **kw: name == EXTRA['vae']):
            plan = self.manager.plan(pack=[EXTRA['vae'], EXTRA['ref2va']])
            self.assertEqual([f['name'] for f in plan['files']], [EXTRA['ref2va']])

    def test_arbitrary_names_are_rejected(self):
        for pack in ([], [1], [{}], ['../x.safetensors'], ['https://example.org/x']):
            with self.assertRaises(dl.StudioError):
                self.manager.plan(pack=pack)

    def test_picker_download_never_updates_settings_and_rejects_stale_cancel(self):
        # Run the worker synchronously, without touching the network or allocating a model.
        def sync_thread(*, target, args, **kwargs):
            return SimpleNamespace(start=lambda: target(*args))
        with patch('studio.h3_terms.require'), patch.object(dl, 'find_model', return_value=None), \
             patch.object(dl, 'space_needed', return_value=0), patch.object(dl.threading, 'Thread', sync_thread), \
             patch.object(dl, 'download_parallel') as transfer:
            first = self.manager.start('', pack=[EXTRA['vae']])
            self.assertEqual(self.manager.status()['status'], 'ready')
            self.assertEqual(transfer.call_args.args[4],16)
            transfer.side_effect = dl.StudioError('offline')
            second = self.manager.start('', pack=[EXTRA['encoder']])
            self.assertEqual(self.manager.status()['status'], 'error')
            self.assertNotEqual(first['transfer_id'], second['transfer_id'])
            with self.assertRaises(dl.StudioError):
                self.manager.stop(first['transfer_id'])
            self.assertFalse(self.manager.cancel.is_set())
            self.service.settings.update.assert_not_called()


@unittest.skipUnless(os.getenv('STUDIO_TEST_PICKER_BROWSER') == '1', 'Opt-in headless Chrome test')
class PickerBrowser(unittest.TestCase):
    """Exercise the shipped UI. Route every request locally, including failures and cancellation."""
    def test_apply_after_download_only(self):
        from playwright.sync_api import sync_playwright, expect
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='chrome', headless=True)
            try:
                for outcome in ('success', 'error', 'cancelled', 'changed', 'replaced'):
                    with self.subTest(outcome=outcome):
                        page = browser.new_page()
                        try:
                            self.exercise(page, expect, outcome)
                        finally:
                            page.close()
            finally:
                browser.close()

    def exercise(self, page, expect, outcome):
        sent = []
        catalog = dict(models=[], encoders=[], video_vaes=[], folders=[], selected={}, defaults={},
                       automatic={m:dict(model='auto',reason='') for m in ('ref2va','fl2va')},
                       downloads=dl.selectable_models(), note='', encoder_device='default')
        transfer = dict(transfer_id='first', status='downloading', bytes=500, total_bytes=1000)
        def serve(route):
            request = route.request
            path = urlsplit(request.url).path
            if path == '/':
                route.fulfill(content_type='text/html', body='<div id="studio-settings-links"></div>')
            elif path == '/api/models/h3':
                route.fulfill(json=catalog)
            elif path == '/api/models/encoders':
                route.fulfill(json={'encoders':catalog['encoders']})
            elif path == '/api/setup/download':
                sent.append((path,request.post_data_json))
                route.fulfill(json=transfer)
            elif path == '/api/setup/downloads':
                route.fulfill(json=transfer)
            elif path == '/api/setup/download-cancel':
                sent.append((path,request.post_data_json))
                transfer['status']='cancelled'
                route.fulfill(json=transfer)
            elif path == '/api/settings':
                sent.append((path,request.post_data_json))
                route.fulfill(json={})
            else:
                route.abort()
        page.route('**/*',serve)
        page.goto('https://studio.invalid/')
        page.add_script_tag(path=str(ROOT/'frontend/h3-models.js'))
        page.locator('#h3-models-open').click()
        page.locator('#h3-ref2va').select_option(EXTRA['ref2va'])
        expect(page.locator('#h3-ref2va-note')).to_contain_text('ниже качество')
        page.locator('details').first.locator('summary').click()
        page.locator('#h3-encoder').select_option(EXTRA['encoder'])
        page.locator('#h3-vae').select_option(EXTRA['vae'])
        save = page.locator('#h3-models-save')
        expect(save).to_contain_text('ГБ')
        save.click()
        expect(page.locator('#h3-transfer-stop')).to_be_visible()
        self.assertEqual(sent,[('/api/setup/download',dict(pack=[EXTRA[n] for n in ('ref2va','encoder','vae')],
                                                        threads=16,confirmed=True))])
        if outcome == 'cancelled':
            page.locator('#h3-transfer-stop').click()
            self.assertEqual(sent[-1], ('/api/setup/download-cancel', {'transfer_id':'first'}))
        elif outcome == 'error':
            transfer.update(status='error',message='offline')
        else:
            catalog['models']=[dict(id=EXTRA['ref2va'],name=EXTRA['ref2va'],modes=['ref2va'],bytes=1)]
            catalog['encoders']=[dict(id=EXTRA['encoder'],name=EXTRA['encoder'],bytes=1)]
            catalog['video_vaes']=[dict(id=EXTRA['vae'],name=EXTRA['vae'],bytes=1)]
            if outcome == 'changed':
                catalog['memory_mode']='lowvram'
            if outcome == 'replaced':
                transfer['transfer_id']='second'
            transfer['status']='ready'
        expect(save).to_be_enabled()
        settings = [v for p,v in sent if p == '/api/settings']
        self.assertEqual(len(settings), int(outcome=='success'))
        if settings:
            self.assertEqual(settings[0]['text_encoder'],EXTRA['encoder'])
            self.assertEqual(settings[0]['h3_video_vae'],EXTRA['vae'])
            self.assertEqual(settings[0]['h3_ref2va_model'],EXTRA['ref2va'])
            self.assertEqual(settings[0]['h3_fl2va_model'],'')


if __name__ == '__main__':
    unittest.main()

