"""Isolated fixed-window Exo2Ego experiment. All outputs belong to --work."""
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0,str(_Path(__file__).resolve().parent))
from exo_config import setup
from progress_io import publish_progress
from sizes import output_dimensions
setup()

from pathlib import Path
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import traceback

STAGE=Path(__file__).resolve().parent
WORKER=STAGE


def commands(work,steps,seed,has_track,turbo=True):
    p=sys.executable
    def command(name,*args): return [p,'-B','-X','utf8','-u',str(WORKER/name),*map(str,args)]
    stages=[]
    if not has_track: stages.append(('Поиск человека',command('yolo.py')))
    stages.extend([
        ('Восстановление сцены',command('scene.py')),
        ('Положение тела',command('pose.py')),
        ('Черновая проекция и направления',command('refined.py')),
        ('Видеореференс Qwen',command('encode.py','qwen')),
        ('Кодирование исходного видео',command('encode.py','exo')),
        ('Кодирование проекции',command('encode.py','prior')),
        ('Кодирование тела',command('encode.py','body4d')),
        ('Кодирование движения камеры',command('encode.py','lattice')),
        ('Создание ракурса',command('generate.py','--run-id','result','--steps',steps,'--seed',seed,'--attention','auto',
                                    *([] if turbo else ['--no-turbo']))),
        ('Декодирование видео',command('decode.py','--run-id','result')),
    ])
    return stages


def atomic_progress(work,**fields):
    publish_progress(work/'progress.json', fields)


def check_source(path):
    import av
    with av.open(str(path)) as c:
        if len(c.streams.video)!=1 or len(c.streams.audio)!=0:
            raise ValueError('Ожидается один видеопоток без аудио')
        st=c.streams.video[0]
        if (st.width,st.height)!=(1920,1080) or not st.average_rate or float(st.average_rate)!=30.0:
            raise ValueError('Нужно видео 1920×1080 при 30 кадрах/с')
        count=sum(1 for _ in c.decode(video=0))
        if count!=56: raise ValueError(f'Нужно ровно 56 кадров, получено {count}')


def check_track(path):
    import numpy as np
    with np.load(path,allow_pickle=False) as data:
        kp,boxes,confidence=(data[k] for k in ('keypoints','boxes','confidence'))
        if kp.shape!=(56,17,3) or boxes.shape!=(56,4) or confidence.shape!=(56,):
            raise ValueError('Трек должен содержать 56 кадров boxes, confidence, keypoints')
        if not all(np.isfinite(v).all() for v in (kp,boxes,confidence)):
            raise ValueError('В треке есть некорректные значения')
        if not np.all((boxes[:,2]>boxes[:,0]) & (boxes[:,3]>boxes[:,1])):
            raise ValueError('В треке есть пустая рамка')
        if np.any(boxes[:,0]<0) or np.any(boxes[:,1]<0) or np.any(boxes[:,2]>1920) or np.any(boxes[:,3]>1080):
            raise ValueError('Рамка трека выходит за границы видео')


def run(args):
    work=args.work;work.mkdir(parents=True,exist_ok=False)
    status={'status':'running','stage':'Проверка видео','step':0,'steps':args.steps,'turbo':args.turbo,'progress':0,
            'width':args.width,'height':args.height}
    atomic_progress(work,**status)
    try:
        check_source(args.source)
        if args.track: check_track(args.track)
        shutil.copyfile(args.source,work/'source.mp4')
        if args.track: shutil.copyfile(args.track,work/'yolo.npz')
        (work/'logs').mkdir();(work/'qa-config').mkdir()
        env=os.environ.copy();env.update(EXO_PIPELINE_WORK=str(work),HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',
            EXO_OUTPUT_WIDTH=str(args.width),EXO_OUTPUT_HEIGHT=str(args.height),
            HF_HUB_DISABLE_TELEMETRY='1',YOLO_OFFLINE='true',YOLO_AUTOINSTALL='false',XFORMERS_DISABLED='1',
            TORCH_COMPILE_DISABLE='1',TORCHDYNAMO_DISABLE='1',PYTHONUTF8='1',PYTHONIOENCODING='utf-8')
        env.setdefault('MINIMAX_QA_WORK',str(work/'qa-config'))
        env['YOLO_CONFIG_DIR']=str(work/'qa-config')
        env.pop('EXO_PREVIOUS_GEOMETRY',None)
        env.pop('EXO_OVERLAP',None)
        if args.previous_geometry:
            env.update(EXO_PREVIOUS_GEOMETRY=str(args.previous_geometry),EXO_OVERLAP=str(args.overlap))
        items=commands(work,args.steps,args.seed,bool(args.track),args.turbo)
        for index,(label,cmd) in enumerate(items):
            # Use roughly the time taken by the component encoders and measured diffusion steps.
            weights=[max(10,24*args.steps) if n=='Создание ракурса' else 17 for n,c in items]
            fraction=sum(weights[:index])/sum(weights)
            status.update(stage=label,progress=round(fraction*100,1))
            atomic_progress(work,**status)
            log=work/'logs'/f'{index+1:02d}.log'
            with log.open('x',encoding='utf-8') as stream:
                proc=subprocess.Popen(cmd,cwd=str(work),env=env,stdout=stream,stderr=subprocess.STDOUT,
                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                previous=None
                while proc.poll() is None:
                    if label=='Создание ракурса':
                        p=work/'runs/result/progress.json'
                        if p.is_file():
                            try:
                                child=json.loads(p.read_text(encoding='utf-8'))
                                current=float(child.get('step',0))
                                if not current and child.get('blocks'):
                                    current=min(.99,len(child.get('first_step_blocks',[]))/child['blocks'])
                                if current!=previous:
                                    status.update(step=int(current),progress=round((fraction+min(current/args.steps,1)*weights[index]/sum(weights))*100,1))
                                    atomic_progress(work,**status);previous=current
                            except (OSError,ValueError,TypeError,json.JSONDecodeError): pass
                    time.sleep(.5)
                if proc.returncode:
                    with log.open('rb') as errors:
                        errors.seek(max(0, log.stat().st_size - 12288))
                        tail = errors.read().lower()
                    if b'cuda out of memory' in tail or b'torch.outofmemoryerror' in tail:
                        status['reason'] = 'cuda_oom'
                    raise RuntimeError(f'{label}: код {proc.returncode}; журнал {log}')
            if label=='Черновая проекция и направления':
                source=work/'refined/prior.mp4'
                if not source.is_file(): raise RuntimeError('Нет черновой проекции')
                (work/'renders').mkdir()
                for name in ('prior','body4d','lattice'):
                    shutil.copyfile(work/'refined'/f'{name}.mp4',work/'renders'/f'{name}.mp4')
                sys.path.insert(0,str(STAGE))
                import preview
                preview.run(work,work/'projection.mp4')
            if label=='Создание ракурса':
                child=json.loads((work/'runs/result/progress.json').read_text(encoding='utf-8'))
                if child.get('status')!='ok' or child.get('step')!=args.steps or child.get('turbo') is not args.turbo:
                    raise RuntimeError('H3 не подтвердил завершение всех шагов')
        if not (work/'ego.mp4').is_file() or not (work/'projection.mp4').is_file():
            raise RuntimeError('Не найдены итоговое видео или проекция')
        status.update(status='completed',stage='Готово',step=args.steps,progress=100)
        atomic_progress(work,**status)
    except BaseException as exc:
        status.update(status='failed',error=f'{type(exc).__name__}: {exc}')
        atomic_progress(work,**status)
        traceback.print_exc()
        raise


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--work',type=Path,required=True)
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--track',type=Path)
    parser.add_argument('--width',type=int,default=640)
    parser.add_argument('--height',type=int,default=640)
    parser.add_argument('--previous-geometry',type=Path)
    parser.add_argument('--overlap',type=int,default=0)
    parser.add_argument('--steps',type=int)
    parser.add_argument('--no-turbo',dest='turbo',action='store_false',default=True)
    parser.add_argument('--seed',type=int,default=42)
    parser.add_argument('--dry-run',action='store_true')
    args=parser.parse_args()
    try:
        output_dimensions((args.width,args.height))
    except ValueError as exc:
        parser.error(str(exc))
    if args.steps is None: args.steps=8 if args.turbo else 20
    if args.previous_geometry:
        if not 1 <= args.overlap < 56: parser.error('Укажите число общих кадров соседних окон POV.')
    elif args.overlap:
        parser.error('Для общих кадров укажите --previous-geometry.')
    for value in (args.work,args.source,args.track,args.previous_geometry):
        if value is not None and not value.is_absolute(): parser.error('Пути должны быть абсолютными')
    if not 1<=args.steps<=10000 or not 0<=args.seed<2**63-1: parser.error('Недопустимые steps или seed')
    args.work=args.work.resolve();args.source=args.source.resolve()
    if args.track: args.track=args.track.resolve()
    if args.dry_run:
        print(json.dumps({'work':str(args.work),'source':str(args.source),'track':str(args.track) if args.track else None,
                          'width':args.width,'height':args.height,
                          'previous_geometry':str(args.previous_geometry) if args.previous_geometry else None,'overlap':args.overlap,
                          'stages':[{'name':name,'command':cmd} for name,cmd in commands(args.work,args.steps,args.seed,bool(args.track),args.turbo)]},ensure_ascii=False,indent=2))
        return
    run(args)


if __name__=='__main__':main()
