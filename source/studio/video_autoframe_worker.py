"""CPU-only proposal from several face detections, not a tracking guarantee."""
import contextlib
import json
import os
import sys
from pathlib import Path

def main():
    root,folder=map(Path,sys.argv[1:3])
    os.environ['CUDA_VISIBLE_DEVICES']='-1'
    os.environ['YOLO_AUTOINSTALL']='false'
    os.environ['YOLO_CONFIG_DIR']=str(root/'runtime/face_refine_cache')
    os.environ['MPLCONFIGDIR']=str(folder/'matplotlib')
    sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
    sys.path.insert(0,str(root/'runtime/face_refine/python'))
    boxes=[]
    try:
        with contextlib.redirect_stdout(sys.stderr):
            from ultralytics import YOLO,settings
            from studio.face_refine_settings import configure_ultralytics
            configure_ultralytics(settings)
            model=YOLO(str(root/'runtime/face_refine/models/face_yolov8m.pt'))
            for frame in sorted(folder.glob('*.jpg')):
                result=model.predict(str(frame),device='cpu',conf=.25,verbose=False)[0]
                h,w=result.orig_shape
                candidates=result.boxes.xyxy.cpu().tolist()
                if not candidates:continue
                x1,y1,x2,y2=min(candidates,key=lambda b:abs((b[0]+b[2])/2/w-.5)+abs((b[1]+b[3])/2/h-.35))
                # Include the body and broad lateral movement such as wings.
                fw,fh=x2-x1,y2-y1;cx=(x1+x2)/2
                boxes.append((max(0,(cx-4*fw)/w),max(0,(y1-1.5*fh)/h),min(1,(cx+4*fw)/w),min(1,(y2+7*fh)/h)))
    except (ImportError,OSError,RuntimeError) as exc:
        print(type(exc).__name__,file=sys.stderr)
    if boxes:
        x,y=min(b[0] for b in boxes),min(b[1] for b in boxes)
        right,bottom=max(b[2] for b in boxes),max(b[3] for b in boxes)
        result={'crop':{'x':x,'y':y,'width':right-x,'height':bottom-y},'detected_frames':len(boxes),'message':'Предложена рамка по лицу с запасом для тела и крыльев. Просмотрите весь отрезок и поправьте её при необходимости.'}
    else:
        result={'crop':{'x':0,'y':0,'width':1,'height':1},'detected_frames':0,'message':'Лицо не найдено уверенно. Оставлен весь кадр — задайте рамку вручную.'}
    print(json.dumps(result,ensure_ascii=True))

if __name__=='__main__':main()
