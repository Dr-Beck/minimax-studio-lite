import unittest
from studio.motion.generic_scene import default_scene, validate_scene

class GenericSceneTest(unittest.TestCase):
    def test_defaults_are_independent_and_preserve_configuration(self):
        first=default_scene(); second=default_scene()
        first['prop']['type']='chair'
        self.assertEqual(second['prop']['type'],'none')
        first['pose_edits']=[{'joint':'LeftArm','time':1,'duration':2,'rotation_degrees':[0,20,0]}]
        self.assertEqual(validate_scene(first),first)

    def test_invalid_camera_and_pose_are_rejected(self):
        scene=default_scene(); scene['camera_points']=[{'time':0,'eye':[0,0,0],'target':[0,0,0]}]
        with self.assertRaises(ValueError): validate_scene(scene)
        scene=default_scene(); scene['pose_edits']=[{'joint':'Hips','time':0,'duration':0,'rotation_degrees':[0,0,0]}]
        with self.assertRaises(ValueError): validate_scene(scene)

if __name__=='__main__': unittest.main()
