"""CPU-only checks. Set MOCAP_FIXTURES to the directory of external fixtures."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

SOURCE=Path(__file__).resolve().parents[1]
MOTION=SOURCE/'studio/motion'
sys.path.insert(0,str(MOTION))
from mocap_retarget import retarget


class MotionContract(unittest.TestCase):
    def test_unrecognized_skeleton_fails_without_fabricating_motion(self):
        with self.assertRaisesRegex(ValueError,'Unrecognized human skeleton'):
            retarget(None,['nonhuman'],None,None,None,None)

    def test_external_texture_is_discarded(self):
        fixture=Path(os.environ['MOCAP_FIXTURES'])/'maya-textured.fbx'
        data=fixture.read_text(encoding='utf-8')
        # Remove embedded content and substitute external URL for every image.
        data=re.sub(r'(?m)^\s*Content: ,\n\s*"[^"]*"\n','\n',data)
        data=re.sub(r'(?m)^(\s*(?:RelativeFilename|Filename): )"[^"]+"',r'\1"http://127.0.0.1:9/no-access.png"',data)
        self.assertNotIn('Content: ,',data)
        with tempfile.TemporaryDirectory(dir=fixture.parent) as tmp:
            path=Path(tmp)/'external.fbx'; out=Path(tmp)/'result.json'; path.write_text(data,encoding='utf-8')
            env=dict(os.environ,MOCAP_AUDIT_TEXTURES='1')
            result=subprocess.run([str(MOTION/'three_vendor/node.exe'),str(MOTION/'three_vendor/fbx_extract.mjs'),str(path),str(out),'--list'],capture_output=True,text=True,env=env,timeout=30)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertIn('IGNORED_TEXTURE',result.stderr)
            self.assertIn('no-access.png',result.stderr)
            self.assertTrue(out.is_file())

    def test_one_usable_fbx_take(self):
        fixture=Path(os.environ['MOCAP_FIXTURES'])/'Samba Dancing.fbx'
        with tempfile.TemporaryDirectory(dir=fixture.parent) as tmp:
            out=Path(tmp)/'takes.json'
            subprocess.run([str(MOTION/'three_vendor/node.exe'),str(MOTION/'three_vendor/fbx_extract.mjs'),str(fixture),str(out),'--list'],check=True,timeout=30)
            takes=json.loads(out.read_text(encoding='utf-8'))['takes']
            viable=[t for t in takes if t['duration']>0]
            self.assertEqual([x['name'] for x in viable],['mixamo.com'])

if __name__=='__main__': unittest.main()
