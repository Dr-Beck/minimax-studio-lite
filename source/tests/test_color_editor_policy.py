"""CPU coverage for automatic color policy and spatial protection."""
import json, os, subprocess, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from studio.masked_color import apply_masked_color, correct_masked_take
from studio.color_match import match_color
from studio.temporal_color import stabilize

ROOT=Path(os.environ.get('STUDIO_TEST_ROOT',Path(__file__).resolve().parents[1]))
FFMPEG=ROOT/'runtime/bin/ffmpeg.exe'
def ff(*args):
    return subprocess.run([str(FFMPEG),'-v','error',*map(str,args)],capture_output=True,check=True).stdout

class EditorColorTests(unittest.TestCase):
    def test_legacy_false_does_not_skip_color_analysis(self):
        store=SimpleNamespace(root=ROOT)
        with patch('studio.color_match.read_json',return_value={}),patch('studio.color_match.check_media_cancel',side_effect=RuntimeError('analysis reached')):
            with self.assertRaisesRegex(RuntimeError,'analysis reached'):
                match_color(store,Path('.'),Path('src'),Path('patch'),{'auto_color':False})
        with patch('studio.temporal_color.read_json',return_value={}),patch('studio.temporal_color.probe',side_effect=RuntimeError('analysis reached')):
            with self.assertRaisesRegex(RuntimeError,'analysis reached'):
                stabilize(store,Path('.'),Path('src'),Path('patch'),{'auto_color':False})

    @unittest.skipUnless(FFMPEG.is_file(), 'bundled ffmpeg unavailable')
    def test_masked_color_keeps_outside_pixels_and_frame_rate(self):
        with tempfile.TemporaryDirectory() as td:
            folder=Path(td);video=folder/'video.mp4'
            ff('-y','-f','lavfi','-i','testsrc2=size=64x64:rate=24:duration=1','-c:v','libx264','-pix_fmt','yuv420p',video)
            region={'keyframes':[{'time':0,'polygon':[[.25,.25],[.75,.25],[.75,.75],[.25,.75]]}]}
            (folder/'request.json').write_text(json.dumps({'config':{'render_spec':{'edit_region':region}}}),encoding='utf8')
            def correction(path,**kwargs):
                path=Path(path); out=path.with_name('changed.mp4')
                ff('-y','-i',path,'-vf','eq=brightness=0.2','-an','-c:v','libx264','-crf','0',out)
                os.replace(out,path);return {'status':'corrected'}
            with patch('studio.auto_color.correct_video',side_effect=correction), patch('studio.media_inputs.APP_ROOT',ROOT):
                result,receipt=apply_masked_color(SimpleNamespace(root=ROOT),folder,video,video,{'selection':{'duration':1}})
            self.assertEqual(receipt['scope'],'edit_region');self.assertEqual(receipt['input_preparation'],'copy')
            raw=lambda p: ff('-i',p,'-frames:v','1','-pix_fmt','yuv420p','-f','rawvideo','-')
            before,after=raw(video),raw(result)
            for offset,width,lo,hi in ((0,64,16,48),(4096,32,8,24),(5120,32,8,24)):
                for y in range(width):
                    for x in range(width):
                        if not (lo <= x < hi and lo <= y < hi):
                            self.assertEqual(before[offset+y*width+x],after[offset+y*width+x])
            self.assertNotEqual(before[32*64+32],after[32*64+32])
            from studio.media_inputs import probe
            with patch('studio.media_inputs.APP_ROOT',ROOT):
                v=next(x for x in probe(result)['streams'] if x['codec_type']=='video')
            self.assertEqual(v['avg_frame_rate'],'24/1')

    @unittest.skipUnless(FFMPEG.is_file(), 'bundled ffmpeg unavailable')
    def test_direct_spatial_color_preserves_audio_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as td:
            folder=Path(td);video=folder/'video.mp4'
            ff('-y','-f','lavfi','-i','testsrc2=size=64x64:rate=24:duration=1',
               '-f','lavfi','-i','sine=frequency=440:duration=1','-c:v','libx264','-pix_fmt','yuv420p',
               '-c:a','aac','-shortest',video)
            region={'keyframes':[{'time':0,'polygon':[[.25,.25],[.75,.25],[.75,.75],[.25,.75]]}]}
            (folder/'request.json').write_text(json.dumps({'config':{'render_spec':{'edit_region':region}}}),encoding='utf8')
            before=ff('-i',video,'-map','0:a:0','-c:a','copy','-f','hash','-hash','sha256','-')
            def correction(path,**kwargs):
                path=Path(path); out=path.with_name('changed.mp4')
                ff('-y','-i',path,'-vf','eq=brightness=0.2','-an','-c:v','libx264','-crf','0',out)
                os.replace(out,path);return {'status':'corrected'}
            with patch('studio.auto_color.correct_video',side_effect=correction) as call, patch('studio.media_inputs.APP_ROOT',ROOT):
                result=correct_masked_take(SimpleNamespace(root=ROOT),folder,{'edit_source':{'duration':1}})
                self.assertEqual(result['status'],'corrected')
                result2=correct_masked_take(SimpleNamespace(root=ROOT),folder,{'edit_source':{'duration':1}})
            self.assertEqual(result2['reason'],'already_corrected'); self.assertEqual(call.call_count,1)
            after=ff('-i',video,'-map','0:a:0','-c:a','copy','-f','hash','-hash','sha256','-')
            self.assertEqual(before,after)


    def test_old_color_setting_is_effectively_enabled_without_rewriting_file(self):
        from studio.settings import Settings
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'settings.json';path.write_text('{"auto_color":false}',encoding='utf8')
            settings=Settings.__new__(Settings);settings.path=path
            self.assertTrue(settings.get()['auto_color'])
            self.assertEqual(json.loads(path.read_text(encoding='utf8'))['auto_color'],False)


    @unittest.skipUnless(FFMPEG.is_file(), 'bundled ffmpeg unavailable')
    def test_corrected_screen_is_confined_to_screen_and_program_audio_remains(self):
        from studio.screen_render import render
        with tempfile.TemporaryDirectory() as td:
            folder=Path(td)
            intro, program, corrected, output = (folder/name for name in ('intro.mp4','program.mp4','corrected.mp4','output.mp4'))
            for path,color in ((intro,'red'),(program,'blue'),(corrected,'green')):
                ff('-y','-f','lavfi','-i',f'color={color}:s=64x64:r=10:d=2',
                   '-f','lavfi','-i','sine=frequency=600:sample_rate=48000:duration=2',
                   '-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac',path)
            screen=[{'time':0,'polygon':[[.1,.1],[.9,.1],[.9,.9],[.1,.9]]}]
            occlusion=[{'time':0,'polygon':[[.4,.4],[.6,.4],[.6,.6],[.4,.6]]}]
            with patch('studio.media_inputs.APP_ROOT',ROOT):
                receipt=render(ROOT,intro,program,output,screen_program=corrected,width=64,height=64,fps='10',
                    intro_duration=1.5,program_duration=2,play=.5,screen=screen,occlusion=occlusion)
            self.assertEqual(receipt['duration'],2.5)
            def pixel(at,x,y):
                raw=ff('-ss',str(at),'-i',output,'-frames:v','1','-pix_fmt','rgb24','-f','rawvideo','-')
                return raw[(y*64+x)*3:(y*64+x+1)*3]
            onscreen=pixel(1,16,16);behind=pixel(1,32,32);after=pixel(2,32,32)
            self.assertGreater(onscreen[1],onscreen[2]+30);self.assertGreater(behind[0],behind[1]+50)
            self.assertGreater(after[2],after[1]+50)
            pcm=ff('-i',output,'-map','0:a:0','-ac','1','-ar','48000','-f','s16le','-')
            self.assertGreater(len(pcm),200000)


if __name__=='__main__':unittest.main()
