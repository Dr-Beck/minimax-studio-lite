import importlib.util
import array
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import wave

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / 'integrations/studio-sdk/review_media.py'
spec = importlib.util.spec_from_file_location('review_media', MODULE)
review_media = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review_media)
BIN = Path(os.environ.get('REVIEW_MEDIA_BIN', ROOT / 'runtime/bin'))
FFMPEG = BIN / ('ffmpeg.exe' if os.name == 'nt' else 'ffmpeg')


class ReviewMediaTest(unittest.TestCase):
    def test_review_and_repeat_preserves_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'take.mp4'
            subprocess.run([str(FFMPEG), '-v', 'error', '-f', 'lavfi', '-i', 'color=red:s=64x64:r=10:d=2',
                            '-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=stereo', '-t', '2',
                            '-c:v', 'libx264', '-c:a', 'aac', str(source)], check=True)
            before = source.read_bytes()
            review = root / 'take.review.json'
            review.write_text(json.dumps({'outputPath': 'take.mp4', 'sceneGoal': 'Проверить сцену'}), encoding='utf-8')
            result = review_media.prepare(review, root / 'evidence', BIN, 3)
            self.assertEqual(result['sceneGoal'], 'Проверить сцену')
            self.assertEqual(len(result['frames']), 3)
            self.assertTrue(Path(result['overview']).stat().st_size)
            overview_probe = subprocess.run([str(BIN / ('ffprobe.exe' if os.name == 'nt' else 'ffprobe')),
                '-v', 'error', '-show_entries', 'stream=width,height', '-of', 'json', result['overview']],
                capture_output=True, text=True, check=True)
            self.assertEqual((json.loads(overview_probe.stdout)['streams'][0]['width'],
                              json.loads(overview_probe.stdout)['streams'][0]['height']), (840, 472))
            self.assertTrue(all(Path(item['path']).stat().st_size for item in result['frames']))
            with wave.open(result['audio'], 'rb') as sound:
                self.assertEqual((sound.getnchannels(), sound.getframerate(), sound.getsampwidth()), (1, 16000, 2))
                self.assertGreater(sound.getnframes(), 30000)
            diag = result['diagnostics']
            self.assertAlmostEqual(diag['video_duration_seconds'], 2, delta=0.1)
            self.assertAlmostEqual(diag['audio_duration_seconds'], 2, delta=0.1)
            self.assertTrue(diag['silence']['segments'])
            self.assertEqual(diag['audio_levels']['attacks'], [])
            with self.assertRaises(FileExistsError):
                review_media.prepare(review, root / 'evidence', BIN, 3)
            self.assertEqual(before, source.read_bytes())
            self.assertTrue((root / 'evidence/evidence.json').is_file())

    def test_video_without_audio(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'silent.mp4'
            subprocess.run([str(FFMPEG), '-v', 'error', '-f', 'lavfi', '-i', 'color=blue:s=64x64:r=10:d=1',
                            '-c:v', 'libx264', str(source)], check=True)
            result = review_media.prepare(source, root / 'evidence', BIN, 1)
            self.assertIsNone(result['audio'])
            self.assertIsNone(result['diagnostics']['audio_duration_seconds'])
            self.assertIsNone(result['diagnostics']['silence'])
            self.assertIsNone(result['diagnostics']['audio_levels'])

    def test_audio_levels_silence_and_known_attack(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'attack.wav'
            samples = array.array('h', [0] * 16000)
            samples[8000:8800] = array.array('h', [16384] * 800)
            if os.sys.byteorder != 'little':
                samples.byteswap()
            with wave.open(str(path), 'wb') as sound:
                sound.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
                sound.writeframes(samples.tobytes())
            levels = review_media.audio_levels(path)
            self.assertEqual(levels['peak_dbfs'], -6.0)
            self.assertEqual(levels['attacks'], [{'seconds': 0.5, 'level_dbfs': -6.0}])
            self.assertEqual(levels['loudness_rms_dbfs'][0], -100.0)
            self.assertEqual(len(levels['loudness_rms_dbfs']), 4)
            with wave.open(str(path), 'wb') as sound:
                sound.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
                sound.writeframes(bytes(32000))
            silence = review_media.audio_levels(path)
            self.assertEqual(silence['peak_dbfs'], -100.0)
            self.assertEqual(silence['attacks'], [])

    def test_short_video_and_more_than_100_requested_frames(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'three.mp4'
            subprocess.run([str(FFMPEG), '-v', 'error', '-f', 'lavfi', '-i',
                            'color=blue:s=64x64:r=3:d=1', '-c:v', 'libx264', str(source)], check=True)
            result = review_media.prepare(source, root / 'evidence', BIN, 101)
            self.assertEqual((result['requested_frames'], result['actual_frames']), (101, 3))
            self.assertEqual([x['seconds'] for x in result['frames']], [0, 0.333, 0.667])
            self.assertTrue(all(Path(item['path']).stat().st_size for item in result['frames']))
            self.assertTrue(Path(result['overview']).stat().st_size)

    def test_motion_window_and_studio_root(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'motion.mp4'
            subprocess.run([str(FFMPEG), '-v', 'error', '-f', 'lavfi', '-i',
                            'testsrc2=s=64x64:r=10:d=2', '-c:v', 'libx264', str(source)], check=True)
            previous = os.environ.get('STUDIO_ROOT')
            os.environ['STUDIO_ROOT'] = str(BIN.parent.parent)
            try:
                result = review_media.prepare(source, root / 'detail', at=0.2, window=1)
            finally:
                if previous is None:
                    del os.environ['STUDIO_ROOT']
                else:
                    os.environ['STUDIO_ROOT'] = previous
            self.assertEqual(result['detail']['window_start_seconds'], 0)
            self.assertEqual(result['detail']['window_end_seconds'], 0.7)
            self.assertEqual([frame['seconds'] for frame in result['frames']],
                             [0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7])
            self.assertTrue(Path(result['motion']).stat().st_size)
            self.assertIn('no audio', result['motion_note'])
            self.assertIsNone(result['audio'])
            with self.assertRaises(ValueError):
                review_media.prepare(source, root / 'bad', BIN, at=3)
            with self.assertRaises(ValueError):
                review_media.prepare(source, root / 'bad', BIN, window=1)
            self.assertFalse((root / 'bad').exists())


if __name__ == '__main__':
    unittest.main()
