"""Studio's pinned face post-pass. No upstream web routes or model downloads."""
from pathlib import Path
from fractions import Fraction
import importlib.util
import os
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'runtime/face_refine/python'))
cache = ROOT / 'runtime/face_refine_cache'
cache.mkdir(exist_ok=True)
os.environ.update(YOLO_CONFIG_DIR=str(cache), YOLO_AUTOINSTALL='false', MPLCONFIGDIR=str(cache/'matplotlib'))
spec = importlib.util.spec_from_file_location('studio_reviewed_face_nodes', Path(__file__).parent/'vendor/nodes.py')
refine = importlib.util.module_from_spec(spec)
spec.loader.exec_module(refine)
import av
import numpy as np
import torch
import folder_paths
import comfy.model_management
from ultralytics import settings
from studio.storage import Store, contained, identifier, read_json, atomic_json

from studio.face_refine_settings import configure_ultralytics

configure_ultralytics(settings)
folder_paths.add_model_folder_path('ultralytics_bbox', str(ROOT/'runtime/face_refine/models'))


def folder(project_id, take_id):
    return contained(Store(ROOT).project_dir(identifier(project_id)), f'takes/{identifier(take_id)}')


class StudioFaceLoad:
    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {'project_id': ('STRING',), 'take_id': ('STRING',)},
                'optional': {'detector_device': (['auto', 'cpu'], {'default': 'auto'})}}
    RETURN_TYPES = ('IMAGE', 'IMAGE', 'INT')
    FUNCTION = 'run'
    CATEGORY = 'MiniMax Studio'

    def run(self, project_id, take_id, detector_device='auto'):
        target = folder(project_id, take_id)
        source = target/'video-before-face.mp4'
        if not source.exists(): source = target/'video.mp4'
        request = read_json(target/'request.json', {})
        frames = []
        with av.open(str(source)) as c:
            source_rate = c.streams.video[0].average_rate
            film = request.get('config', {}).get('face_film')
            if source_rate != 24 and not film:
                raise ValueError('FaceRefine requires a Studio take at 24 fps')
            if film and source_rate != Fraction(film['fps']):
                raise ValueError('FaceRefine film segment frame rate changed')
            for frame in c.decode(video=0):
                comfy.model_management.throw_exception_if_processing_interrupted()
                if len(frames) >= 362: raise ValueError('FaceRefine take exceeds 362 frames')
                frames.append(torch.from_numpy(frame.to_ndarray(format='rgb24')).float()/255)
        if len(frames) < 5: raise ValueError('FaceRefine take is too short')
        raw = (frames[0].numpy()*255).round().astype(np.uint8)
        replacement = request.get('config', {}).get('clip_replacement')
        if replacement:
            from studio.storage import Store
            from studio.clip_edit import source_path
            store = Store(ROOT)
            project = store.get(project_id)
            original = source_path(store, project, verify_identity=True)
            moment = replacement['selection']['start']
            with av.open(str(original)) as c:
                stream = c.streams.video[0]
                c.seek(int(moment/stream.time_base), stream=stream)
                raw = next(f.to_ndarray(format='rgb24') for f in c.decode(video=0) if float(f.time) >= moment-.02)
        detector = refine._load_detector('face_yolov8m.pt')
        device = comfy.model_management.get_torch_device() if detector_device == 'auto' else torch.device('cpu')
        if device.type == 'cuda' and comfy.model_management.get_free_memory(device) < 1024**3:
            device = torch.device('cpu')
        # The upstream tracker reuses this YOLO instance. A CPU-only first call
        # otherwise pins ALL frame detections to CPU, even on a free CUDA GPU.
        if detector.device != device:
            detector.to(device)
        print('STUDIO_FACE detector_device=' + str(device), flush=True)
        from studio.face_reference_media import external_face
        external = external_face(target, detector, comfy.model_management.throw_exception_if_processing_interrupted)
        if external is not None:
            # The downstream tracker locks one face and follows its trajectory;
            # another person entering later must not cancel the whole pass.
            from PIL import Image
            Image.fromarray(external).save(target/'face-reference.png')
            length = 5 + ((len(frames)-5+16)//17)*17
            return torch.stack(frames), torch.from_numpy(external).float().unsqueeze(0)/255, length
        boxes = detector.predict(raw[..., ::-1], verbose=False, device=device, conf=.35)[0].boxes.xyxy.cpu().numpy()
        if not len(boxes):
            # A face can enter later. Use a real frame, never invent an identity.
            for image in frames[::12]:
                comfy.model_management.throw_exception_if_processing_interrupted()
                raw = (image.numpy()*255).round().astype(np.uint8)
                boxes = detector.predict(raw[..., ::-1], verbose=False, device=device, conf=.35)[0].boxes.xyxy.cpu().numpy()
                if len(boxes): break
        if not len(boxes): raise ValueError('STUDIO_FACE_NOT_FOUND')
        x0,y0,x1,y1 = max(boxes, key=lambda b:(b[2]-b[0])*(b[3]-b[1]))
        h,w = raw.shape[:2]
        side = min(h,w,int(max(x1-x0,y1-y0)*2.3))
        x = max(0,min(w-side,int((x0+x1-side)/2)))
        y = max(0,min(h-side,int((y0+y1-side)/2)))
        crop = raw[y:y+side,x:x+side].copy()
        from PIL import Image
        Image.fromarray(crop).save(target/'face-reference.png')
        source_info = read_json(target/'face-inputs.json', {})
        atomic_json(target/'face-reference-selection.json', {'kind': source_info.get('kind', 'source_video' if replacement else 'generated_video'),
                    'name': 'Кадр исходного видео' if replacement else 'Кадр готового дубля', 'crop': [x,y,side,side]})
        length = 5 + ((len(frames)-5+16)//17)*17
        return torch.stack(frames), torch.from_numpy(crop).float().unsqueeze(0)/255, length


class StudioFacePad:
    @classmethod
    def INPUT_TYPES(cls): return {'required': {'images': ('IMAGE',), 'length': ('INT',)},
                                 'optional': {'conditioning': ('CONDITIONING',)}}
    RETURN_TYPES = ('IMAGE',)
    FUNCTION = 'run'
    CATEGORY = 'MiniMax Studio'
    def run(self, images, length, conditioning=None):
        if not len(images) <= length <= len(images)+16: raise ValueError('Invalid face padding')
        if length == len(images): return (images,)
        return (torch.cat([images,images[-1:].repeat(length-len(images),1,1,1)]),)


class StudioFaceSave:
    @classmethod
    def INPUT_TYPES(cls):
        return {'required': {'images': ('IMAGE',), 'tracking': ('STRING',), 'injection': ('STRING',),
                             'denoise': ('STRING',), 'project_id': ('STRING',), 'take_id': ('STRING',)}}
    RETURN_TYPES = ()
    FUNCTION = 'run'
    OUTPUT_NODE = True
    CATEGORY = 'MiniMax Studio'
    def run(self, images, tracking, injection, denoise, project_id, take_id):
        target = folder(project_id,take_id)
        output = target/'face-silent.mp4'
        if output.exists(): raise ValueError('Face output already exists; refusing overwrite')
        partial = target/'face-silent.partial.mp4'
        source = target/'video-before-face.mp4'
        if not source.exists(): source = target/'video.mp4'
        with av.open(str(source)) as original:
            rate = original.streams.video[0].average_rate
        with av.open(str(partial),'w') as c:
            stream = c.add_stream('libx264',rate=rate)
            stream.width,stream.height = images.shape[2],images.shape[1]
            stream.pix_fmt = 'yuv420p'
            stream.options = {'crf':'14','preset':'fast'}
            for i,image in enumerate(images):
                comfy.model_management.throw_exception_if_processing_interrupted()
                frame = av.VideoFrame.from_ndarray((image.cpu().numpy().clip(0,1)*255).round().astype(np.uint8),format='rgb24')
                frame.pts,frame.time_base = i,1/rate
                for packet in stream.encode(frame): c.mux(packet)
            for packet in stream.encode(): c.mux(packet)
        os.rename(partial,output)
        atomic_json(target/'face-engine-result.json',{'frames':len(images),'tracking':tracking,'injection':injection,'denoise':denoise,
                    'reference':read_json(target/'face-reference-selection.json',{})})
        return {'ui':{'text':['FaceRefine saved']}}


NODE_CLASS_MAPPINGS = {key:refine.NODE_CLASS_MAPPINGS[key] for key in
                      ('H3FaceTrackCrop','H3FaceStitch','H3InjectVideoLatent','H3PerFrameDenoise')}
NODE_CLASS_MAPPINGS.update(StudioFaceLoad=StudioFaceLoad,StudioFacePad=StudioFacePad,StudioFaceSave=StudioFaceSave)
