"""CPU reassembly and measured analysis of immutable takes, shared UI/API."""
import copy
import os
import shutil
from pathlib import Path
from .storage import StudioError,read_json,atomic_json,uid,identifier,now
from .media_inputs import run_media


def selected(service,pid,tid):
    project=service.store.get(pid)
    for index,scene in enumerate(project['scenes']):
        for take in scene['takes']:
            if take['id']==tid and take['status']=='completed':
                return project,index,take,service.store.project_dir(pid)/'takes'/identifier(tid)
    raise StudioError('Выберите готовый дубль.',409)


def start(service,pid,payload,operation):
    with service.store.lock:
        service.checked(pid,payload)
        project,index,take,folder=selected(service,pid,payload.get('take_id'))
        if project.get('active_job_id') and service.jobs.get(project['active_job_id'],{}).get('status') in ('queued','running','cancelling'):
            raise StudioError('Дождитесь текущей операции проекта или отмените её.',409)
        if operation=='reassemble' and not take.get('config',{}).get('clip_replacement'):
            raise StudioError('Этот дубль не является правкой участка. Для сцен используйте повторный экспорт фильма.',409)
        auto_color=payload.get('auto_color',service.settings.get().get('auto_color',True))
        if type(auto_color) is not bool:raise StudioError('auto_color: включено или выключено.')
        kind=payload.get('kind','all')
        if kind not in ('all','audio','frames','brightness'):raise StudioError('Анализ: all, audio, frames или brightness.')
        return service.launch(project,'prepare',lambda job:worker(service,job),extra={
            'postprocess_operation':operation,'source_take_id':take['id'],'analysis_kind':kind,
            'auto_color':auto_color,'project_status_before':project['status'],'preserve_completed_take':True})


def worker(service,job):
    project,index,source,original=selected(service,job['project_id'],job['source_take_id'])
    cancelled=lambda:service.closing.is_set() or service.cancel_events[job['id']].is_set()
    if job['postprocess_operation']=='analyze':
        name='full-video.mp4' if project.get('workspace')=='clip_edit' else 'composite.mp4' if source.get('composite') else 'video.mp4'
        report=service.store.project_dir(project['id'])/'analyses'/(job['id']+'.json')
        python=(service.store.root/service.settings.get().get('python_path','../python_embeded/python.exe')).resolve()
        import json
        result=json.loads(run_media([python,'-B',Path(__file__).with_name('media_analysis_worker.py'),original/name,job['analysis_kind']],root=service.store.root,timeout=600,cancelled=cancelled))
        atomic_json(report,result)
        summary={k:v for k,v in result.items() if k!='brightness'}
        if 'brightness' in result:summary['brightness']={k:v for k,v in result['brightness'].items() if k!='frames'}
        job.update(analysis=summary,analysis_path=str(report))
        service.persist_job(job)
    else:
        tid=uid();folder=original.parent/tid;folder.mkdir()
        try:
            # Context and input media remain byte-identical, and are never written here.
            for name in ('video.mp4','audio.wav','complete.json','context.safetensors','video-aligned.mkv','geometry.json','video-rtx.mkv','video-rtx.rtx.json'):
                src=original/name
                if src.is_file():
                    try:os.link(src,folder/name)
                    except OSError:shutil.copy2(src,folder/name)
            request=read_json(original/'request.json',{})
            replacement=request.get('config',{}).get('clip_replacement')
            if not replacement:raise StudioError('У дубля нет сохранённого задания сборки.',409)
            replacement['auto_color']=job['auto_color']
            replacement.pop('cpu_reassemble',None)
            atomic_json(folder/'request.json',request)
            def progress(message):
                job.update(message=message,stage=message);service.persist_job(job)
            from .clip_edit import compose_full
            result=compose_full(service.store,project['id'],tid,replacement,cancelled=cancelled,progress=progress)
            candidate=copy.deepcopy(source)
            for key in ('output_path','output_url','save_warning','clip_result'):candidate.pop(key,None)
            candidate.update(id=tid,created_at=now(),config=request['config'],clip_result=result,reassembled_from=source['id'])
            with service.store.lock:
                current=service.store.get(project['id']);current['scenes'][index]['takes'].append(candidate)
                service.store.save(current,'take_reassembled')
        except Exception:
            shutil.rmtree(folder,ignore_errors=True)
            raise
        job.update(take_id=tid,result_take_id=tid)
        from .output_jobs import publish
        output=publish(service,job,take_id=tid,clip=True)
        with service.store.lock:
            current=service.store.get(project['id'])
            next(t for t in current['scenes'][index]['takes'] if t['id']==tid)['clip_result'].update(output)
            service.store.save(current,'postprocess_output_saved')
    with service.store.lock:
        current=service.store.get(project['id']);current['status']=job['project_status_before']
        service.store.save(current,'postprocess_ready')
    service.finish(job,'completed','Анализ готов.' if job['postprocess_operation']=='analyze' else 'Новая сборка готова без повторной генерации. Исходный дубль сохранён.')
