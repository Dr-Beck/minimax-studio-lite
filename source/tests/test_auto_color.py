"""CPU-only checks for conservative, resumable auto color."""
import os, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from studio import auto_color as color
from studio.media_inputs import MediaCancelled
color.BIN=Path(os.environ.get('STUDIO_TEST_BIN',str(color.BIN)))
FF=str(color.BIN/'ffmpeg.exe')
FLAGS=getattr(subprocess,'CREATE_NO_WINDOW',0)

def run(*args):
    return subprocess.check_output([FF,'-v','error',*map(str,args)],creationflags=FLAGS,stderr=subprocess.PIPE)

def audio(path):
    return run('-i',path,'-map','0:a','-c:a','copy','-f','hash','-hash','sha256','-')

@unittest.skipUnless((color.BIN/'ffmpeg.exe').is_file(), 'FFmpeg is not present in this test installation')
class AutoColorTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.dir=Path(self.temp.name)
    def tearDown(self): self.temp.cleanup()
    def fixture(self,name,filter,seconds=4,audio_track=False):
        output=self.dir/name
        args=['-y','-f','lavfi','-i',f'testsrc2=s=256x144:r=24:d={seconds}']
        if audio_track: args += ['-f','lavfi','-i',f'sine=frequency=440:duration={seconds}']
        args += ['-vf',filter,'-c:v','libx264','-preset','ultrafast','-pix_fmt','yuv420p']
        if audio_track: args += ['-c:a','aac']
        args += [output];run(*args);return output
    def test_transient_dip_preserves_audio_and_idempotency(self):
        path=self.fixture('dip.mp4',"eq=brightness='if(between(t,1,2),-0.07,0)':eval=frame",audio_track=True)
        sound=audio(path); before=color._samples(path,4,None)[1]; result=color.correct_video(path)
        after=color._samples(path,4,None)[1]
        self.assertEqual(result['status'],'corrected')
        self.assertGreater(after[3][0],before[3][0])
        self.assertLessEqual(abs(after[-1][0]-before[-1][0]),2)
        self.assertEqual(audio(path),sound)
        self.assertEqual(color.correct_video(path)['reason'],'already_corrected')
    def test_short_video_and_cancel_preserve_original(self):
        path=self.fixture('short.mp4','null',seconds=.16)
        before=path.read_bytes()
        self.assertIn(color.correct_video(path)['status'],('matched','skipped','corrected'))
        # A fresh file cancelled before processing is unchanged.
        original=self.fixture('cancel.mp4','null',seconds=1).read_bytes()
        with self.assertRaises(MediaCancelled): color.correct_video(self.dir/'cancel.mp4',cancelled=lambda:True)
        self.assertEqual((self.dir/'cancel.mp4').read_bytes(),original)
    def test_cut_reanchors_without_correcting_clean_uniform_scenes(self):
        path=self.dir/'cut.mp4'
        run('-y','-f','lavfi','-i','color=white:s=256x144:r=24:d=2','-f','lavfi','-i','color=black:s=256x144:r=24:d=2',
            '-filter_complex','[0:v][1:v]concat=n=2:v=1:a=0[v]','-map','[v]','-c:v','libx264','-preset','ultrafast','-pix_fmt','yuv420p',path)
        before=path.read_bytes(); result=color.correct_video(path)
        self.assertEqual(result['status'],'matched');self.assertEqual(path.read_bytes(),before)
    def test_dip_before_cut_does_not_change_second_scene(self):
        path=self.dir/'cut-after-dip.mp4'
        run('-y','-f','lavfi','-i','testsrc2=s=256x144:r=24:d=2','-f','lavfi','-i','color=white:s=256x144:r=24:d=2',
            '-filter_complex',"[0:v]eq=brightness='if(between(t,0.5,1.5),-0.07,0)':eval=frame[a];[a][1:v]concat=n=2:v=1:a=0[v]",
            '-map','[v]','-c:v','libx264','-preset','ultrafast','-pix_fmt','yuv420p',path)
        before=color._samples(path,4,None)[1]; result=color.correct_video(path); after=color._samples(path,4,None)[1]
        self.assertEqual(result['status'],'corrected')
        self.assertLessEqual(abs(after[-1][0]-before[-1][0]),2)

    def test_neutral_color_drift_reduced(self):
        path=self.dir/'cast.mp4'
        run('-y','-f','lavfi','-i','color=gray:s=256x144:r=24:d=4',
            '-vf',"geq=lum='80':cb='128+12*T/4':cr='128'",'-c:v','libx264','-preset','ultrafast','-pix_fmt','yuv420p',path)
        before=color._samples(path,4,None)[1]
        result=color.correct_video(path); after=color._samples(path,4,None)[1]
        self.assertEqual(result['status'],'corrected')
        self.assertLess(abs(after[-1][3]-after[0][3]),abs(before[-1][3]-before[0][3]))

    def test_changed_frame_count_or_rate_prevents_replace(self):
        for field,value in [('nb_frames','1'),('avg_frame_rate','15/1')]:
            path=self.fixture(field+'.mp4',"eq=brightness='if(between(t,1,2),-0.07,0)':eval=frame")
            before=path.read_bytes(); real_probe=color._probe; calls=0
            def altered_probe(target,cancelled):
                nonlocal calls
                calls+=1; data=real_probe(target,cancelled)
                if calls==2: next(s for s in data['streams'] if s.get('codec_type')=='video')[field]=value
                return data
            with patch.object(color,'_probe',side_effect=altered_probe):
                with self.assertRaises(ValueError): color.correct_video(path)
            self.assertEqual(path.read_bytes(),before)
            self.assertEqual(list(self.dir.glob('*.autocolor-*')),[])

    def test_reference_shorter_than_second_is_supported(self):
        path=self.fixture('target.mp4','null',seconds=1)
        reference=self.fixture('reference.mp4','null',seconds=.16)
        self.assertIn(color.correct_video(path,reference=reference)['status'],('matched','corrected','skipped'))

if __name__=='__main__': unittest.main()
