"""Media adapter for an isolated Studio installation with the Exo2Ego package."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import threading
import time

from .storage import StudioError, atomic_json, read_json
from .media_inputs import run_media, probe, INPUT_OPTIONS

STUDIO=Path(__file__).resolve().parents[1]
PACKAGE=STUDIO/'studio'/'exo_engine'
WINDOW=1.87
HIDDEN=getattr(subprocess,'CREATE_NO_WINDOW',0)


def _environment(service, work):
    from .exo_install import runtime_env
    from .gpu_policy import resolve
    env=os.environ.copy()
    env.update({str(k):str(v) for k,v in runtime_env(service).items()})
    plan=resolve(service.settings.get())
    if plan:
        # This backend uses one device; respect the configured primary UUID.
        env['CUDA_VISIBLE_DEVICES']=plan['primary_uuid']
        env['CUDA_DEVICE_ORDER']='PCI_BUS_ID'
    (work/'yolo-settings').mkdir(parents=True,exist_ok=True)
    env.update(PYTHONDONTWRITEBYTECODE='1',PYTHONUTF8='1',PYTHONIOENCODING='utf-8',
        HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HUB_DISABLE_TELEMETRY='1',
        TORCH_COMPILE_DISABLE='1',TORCHDYNAMO_DISABLE='1',USE_TF='0',USE_FLAX='0',
        USE_TORCH='1',CUDA_MODULE_LOADING='LAZY',TOKENIZERS_PARALLELISM='false',
        YOLO_OFFLINE='true',YOLO_AUTOINSTALL='false',YOLO_CONFIG_DIR=str(work/'yolo-settings'),
        OMP_NUM_THREADS='4',OPENBLAS_NUM_THREADS='2',MKL_NUM_THREADS='4')
    return env


def _check(cancel):
    if cancel is not None and cancel.is_set():
        raise StudioError('Расчёт отменён. Исходник сохранён.',409)


def _execute(service,script,args,work,cancel,callback=None):
    _check(cancel)
    env=_environment(service,work)
    python=Path(env.get('EXO_PYTHON',''))
    if not python.is_file() or not (PACKAGE/script).is_file():
        raise StudioError('Для нового ракурса нужен локальный комплект Exo2Ego.',409)
    command=[str(python),'-B','-X','utf8','-u',str(PACKAGE/'owned_task.py'),script,*map(str,args)]
    with (work/(script+'.log')).open('a',encoding='utf-8') as stream:
        process=subprocess.Popen(command,stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT,
            creationflags=HIDDEN,cwd=PACKAGE,env=env)
        try:
            while process.poll() is None:
                _check(cancel)
                if callback:callback()
                time.sleep(.28)
            _check(cancel)
            if process.returncode:
                raise StudioError('Не удалось определить героя на участке. Выберите более чёткий момент.' if
                      script=='actors.py' else 'Расчёт ракурса прервался. Исходный ролик сохранён.',409)
        finally:
            # This process owns a private Windows job. Its children are closed by the kernel on exit.
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)


def analyze(source:Path, work:Path, start:float, end:float, cancel:threading.Event|None=None, *, service):
    source,work=Path(source).resolve(),Path(work).resolve()
    work.mkdir(parents=True,exist_ok=True)
    duration=end-start
    if not 0<=start<end or not math.isfinite(duration) or duration>WINDOW+1e-9:
        raise StudioError('Для первого ракурса выберите участок до 1,87 с. Место начала можно изменить.',409)
    stopped=cancel.is_set if cancel else None
    info=probe(source,cancelled=stopped)
    video=next(s for s in info['streams'] if s['codec_type']=='video')
    iw,ih=int(video['width']),int(video['height'])
    rotation=next((float(s['rotation']) for s in video.get('side_data_list',[]) if 'rotation' in s),0)
    if abs(rotation)%180==90:iw,ih=ih,iw
    scale=min(1920/iw,1080/ih)
    w,h=(min(lim,max(2,round(dim*scale/2)*2)) for lim,dim in ((1920,iw),(1080,ih)))
    left,top=(1920-w)//4*2,(1080-h)//4*2
    params={'start':start,'end':end,'rect':[left,top,w,h],'size':source.stat().st_size,
            'mtime_ns':source.stat().st_mtime_ns}
    atomic_json(work/'selection.json',params)
    vf=(f'scale={w}:{h}:flags=lanczos,pad=1920:1080:{left}:{top},setsar=1,'
        f'setpts=PTS-STARTPTS,fps=fps={56/duration:.10f}:round=near,tpad=stop_mode=clone:stop=56,'
        'trim=end_frame=56,settb=expr=1/30,setpts=N')
    run_media(['ffmpeg.exe','-nostdin','-v','error','-ss',start,'-t',duration,*INPUT_OPTIONS,'-i',source,
        '-map','0:v:0','-an','-sn','-dn','-vf',vf,'-r','30','-frames:v','56','-c:v','libx264','-preset','veryfast',
        '-threads','4','-pix_fmt','yuv420p','-crf','15','-map_metadata','-1','-movie_timescale','15360',
        '-movflags','+faststart',work/'source.mp4'],root=work,cancelled=stopped)
    _execute(service,'actors.py',[work],work,cancel)
    people=read_json(work/'people.json')
    issues=[]
    if not people:issues.append('Человек не найден. Выберите участок, где герой хорошо виден.')
    elif not any(p['track_complete'] for p in people):
        issues.append('На этом участке герой теряется. Подвиньте начало ближе к моменту, где он хорошо виден.')
    return {'people':people,'selection':{'start':start,'end':end},
        'source_has_audio':any(s['codec_type']=='audio' for s in info['streams']),
        'issues':issues,'view_hint':'Направление взгляда оценивается по движению. Проверьте героя на трёх кадрах.'}


def _chosen(work,person,start,end):
    people=read_json(work/'people.json')
    identity=person.get('id')
    if 'point' in person:
        point=person['point']
        i=max(0,min(55,int((point['time']-start)*56/(end-start))))
        options=[]
        for p in people:
            box=p['tracks']['frames'][i]['box']
            if box:
                x,y,w,h=box
                if x<=point['x']<=x+w and y<=point['y']<=y+h:
                    options.append((w*h,p['id']))
        if options:identity=min(options)[1]
    item=next((p for p in people if p['id']==identity),None)
    if not item or not re.fullmatch('hero-[0-9]+',identity):
        raise StudioError('Нажмите на человека в рамке.',409)
    if not item['track_complete']:
        raise StudioError('Герой надолго пропадает из кадра. Подвиньте границы ближе к нему.',409)
    return work/(identity+'.npz')


def render(source,work,person,start,end,steps,seed,cancel,on_progress, *, service, turbo=True):
    if type(turbo) is not bool:
        raise StudioError('Параметр Turbo должен быть логическим значением.')
    from .exo_audio import finish_take
    work=Path(work).resolve()
    source=Path(source).resolve()
    cfg=read_json(work/'selection.json')
    if (cfg['start'],cfg['end'],cfg['size'],cfg['mtime_ns'])!=(start,end,source.stat().st_size,source.stat().st_mtime_ns):
        raise StudioError('Исходник или выбранный участок изменился. Откройте ракурс заново.',409)
    track=_chosen(work,person,start,end)
    run=work/('run-'+secrets.token_hex(8))
    latest=None
    preview_sent=False
    def progress():
        nonlocal latest,preview_sent
        try: state=json.loads((run/'progress.json').read_text(encoding='utf-8'))
        except (OSError,ValueError):return
        if state==latest:return
        latest=state
        label=state.get('stage','Создаём ракурс')
        step=int(state.get('step',0))
        if state['status']=='completed':return
        if 0<step<=steps and label=='Создание ракурса':
            label+=f' · шаг {step} из {steps}'
        update={'stage':label,'progress':min(97,state.get('progress',0))}
        if not preview_sent and (run/'projection.mp4').is_file():
            update['preview_path']=run/'projection.mp4'
            preview_sent=True
        on_progress(update)
    try:
        args=['--work',run,'--source',work/'source.mp4','--track',track,
              '--steps',steps,'--seed',seed]
        if not turbo: args.append('--no-turbo')
        _execute(service,'pipeline.py',args,work,cancel,progress)
    except StudioError as exc:
        failed = read_json(run/'progress.json', {}) or {}
        if not cancel.is_set() and failed.get('reason') == 'cuda_oom':
            raise StudioError('Не хватило видеопамяти. Закройте другие программы, использующие видеокарту, или выберите карту с большей памятью. Исходник сохранён.',409) from exc
        raise
    finally:
        # Only transient geometry and embeddings for this run. They are never
        # used by a retry. Keep session tracks, previews, logs and every take.
        if run.is_dir() and run.resolve().parent == work and not run.is_symlink():
            for name in ('scene','cache'):
                scratch = run/name
                if scratch.is_dir() and not scratch.is_symlink() and scratch.resolve().parent == run:
                    shutil.rmtree(scratch,ignore_errors=True)
    _check(cancel)
    receipt=read_json(run/'progress.json')
    if receipt['status']!='completed' or receipt['step']!=steps:
        raise StudioError('Модель не завершила все шаги. Исходник сохранён.',409)
    on_progress({'stage':'Сохраняем отдельный дубль','progress':98})
    return finish_take(source,run/'ego.mp4',run/'take.mp4',start,end,cancel)
