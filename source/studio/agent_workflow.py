"""Durable, data-only pilot for the clip-editor continuation workflow."""
from __future__ import annotations

import copy
import hashlib
import math
import re
import threading
import time
from pathlib import Path

from .storage import StudioError, atomic_json, identifier, read_json

TERMINAL = {'completed', 'failed', 'cancelled', 'interrupted', 'needs_input', 'validated'}
ACTIVE = {'queued', 'running', 'cancelling'}


def catalog():
    return {'schema':'studio.workflow.catalog.v1', 'version':1,
            'source':'{path,title?} or {project_id,revision}',
            'extend':'{side:outro,seconds,description?,prompt,steps,resolution_mp,seed?,seed_mode?,use_source_reference?}',
            'batch':'{version:1,items:[<complete single plan>,...]} (sequential)',
            'placeholders':['{{endpoint}}','{{source}}','{{audio}}'],
            'start':'studio_do workflow_start {plan,dry_run?}',
            'read':'studio_read workflow with the original start request_id',
            'resume':'studio_do workflow_resume {workflow_id,prompt?}',
            'stop':'studio_do workflow_stop {workflow_id}'}


def _validate(plan):
    if not isinstance(plan, dict) or set(plan) != {'version','source','extend'} or plan['version'] != 1 or type(plan['version']) is not int:
        raise StudioError('Ожидается план версии 1: source и extend.')
    source, ext = plan['source'], plan['extend']
    if not isinstance(source, dict):raise StudioError('Укажите источник видео.')
    if set(source) in ({'path'}, {'path','title'}):
        if not isinstance(source['path'],str) or not source['path'].strip() or not Path(source['path']).is_absolute():
            raise StudioError('Укажите абсолютный путь к видео.')
        if 'title' in source and (not isinstance(source['title'],str) or len(source['title'])>180):
            raise StudioError('Название должно содержать не более 180 символов.')
    elif set(source) == {'project_id','revision'}:
        identifier(source['project_id'])
        if type(source['revision']) is not int or source['revision'] < 0:raise StudioError('Укажите ревизию проекта.')
    else:raise StudioError('Выберите путь или проект с ревизией.')
    allowed = {'side','seconds','description','prompt','steps','resolution_mp','seed','seed_mode','use_source_reference','auto_color'}
    if not isinstance(ext,dict) or set(ext)-allowed or not {'side','seconds','prompt','steps','resolution_mp'} <= set(ext):
        raise StudioError('Укажите side, seconds, prompt, steps и resolution_mp.')
    if ext['side'] != 'outro':raise StudioError('Пилот поддерживает продолжение конца видео.')
    if type(ext['seconds']) not in (int,float) or not math.isfinite(ext['seconds']):raise StudioError('Укажите длительность.')
    from .render_spec import render_timing
    render_timing(ext['seconds'],22)
    from .generation_options import validate_options
    if type(ext['steps']) is not int:raise StudioError('Число шагов должно быть целым.')
    validate_options({'steps':ext['steps']})
    from .resolution import dimensions
    if type(ext['resolution_mp']) not in (int,float) or not math.isfinite(ext['resolution_mp']) or ext['resolution_mp'] <= 0:
        raise StudioError('Укажите положительное разрешение в мегапикселях.')
    dimensions('16:9',ext['resolution_mp'])
    from .seed_options import validate as validate_seed
    if 'seed' in ext or 'seed_mode' in ext:validate_seed(ext.get('seed',0), ext.get('seed_mode','fixed'))
    for key in ('use_source_reference','auto_color'):
        if key in ext and type(ext[key]) is not bool:raise StudioError(key+' должен быть логическим значением.')
    if not isinstance(ext['prompt'],str) or not ext['prompt'].strip() or len(ext['prompt'])>40000:
        raise StudioError('Укажите готовый H3-промпт.')
    if not isinstance(ext.get('description',''),str) or len(ext.get('description',''))>20000:
        raise StudioError('Описание слишком длинное.')
    markers = re.findall(r'\{\{([^{}]+)\}\}',ext['prompt'])
    if any(x not in ('endpoint','source','audio') for x in markers):raise StudioError('Неизвестный маркер промпта.')
    if '{{' in re.sub(r'\{\{[^{}]+\}\}','',ext['prompt']) or '}}' in re.sub(r'\{\{[^{}]+\}\}','',ext['prompt']):
        raise StudioError('Некорректный маркер промпта.')
    return copy.deepcopy(plan)


def _step_id(workflow_id, stage):
    return hashlib.sha256((workflow_id+':'+stage).encode()).hexdigest()[:32]


def _batch_child(wid, index):
    return '@'+_step_id(wid, 'batch:'+str(index))


def _prompt(template, inputs):
    source = (inputs.get('source_video') or {}).get('id')
    labels = inputs.get('labels') or []
    roles = {
        'endpoint':[r for r in labels if r.get('role') == 'source_endpoint' and r.get('asset_id') == source],
        'source':[r for r in labels if r.get('kind') == 'video' and r.get('asset_id') == source],
        'audio':[r for r in labels if r.get('kind') == 'audio' and r.get('asset_id') == source],
    }
    for key, rows in roles.items():
        marker = '{{'+key+'}}'
        if marker in template:
            if len(rows) != 1 or not isinstance(rows[0].get('label'),str):
                raise StudioError('Не удалось однозначно определить '+marker+' по подготовленным входам.',409)
            template = template.replace(marker,'<'+rows[0]['label']+'>')
    return template


class WorkflowManager:
    def __init__(self, console):
        self.console, self.service, self.store = console, console.service, console.store
        self.root = console.private/'workflows'
        self.lock = threading.RLock()
        self.workers = {}
        self.restart_pending = set()

    def has_active(self):
        with self.lock:return any(worker.is_alive() for worker in self.workers.values())

    def _path(self, wid):
        if isinstance(wid,str) and re.fullmatch(r'@[a-f0-9]{32}',wid):
            return self.root/'batch-items'/(wid[1:]+'.json')
        return self.root/(identifier(wid)+'.json')
    def _load(self, wid):
        value=read_json(self._path(wid))
        if not value:raise StudioError('Задание не найдено.',404)
        return value
    def _save(self, record):atomic_json(self._path(record['workflow_id']),record)
    def _public(self, r):
        if 'items' in r['plan']:
            value={k:copy.deepcopy(r[k]) for k in ('workflow_id','status','stage','message','timed_out') if k in r}
            value.update(total=len(r['plan']['items']),completed_count=r['completed_count'],
                         current_index=r['current_index'],output_paths=copy.deepcopy(r['output_paths']))
            if r['current_index'] < len(r['plan']['items']):
                child=read_json(self._path(_batch_child(r['workflow_id'],r['current_index'])))
                if child:
                    public=self._public(child)
                    for key in ('stage','job_id','project_id','extension_project_id','output_path','inputs','job_stage','step','steps'):
                        if key in public:value[key]=public[key]
                    if r['status'] in ('queued','running') and child['status'] in ('queued','running'):
                        value['status']=child['status']
                        if 'message' in public:value['message']=public['message']
            return value
        value={k:copy.deepcopy(r[k]) for k in ('workflow_id','status','stage','job_id','project_id','extension_project_id','output_path','message','timed_out') if k in r}
        if r.get('status') == 'needs_input' and r.get('inputs'):
            value['inputs']={'labels':copy.deepcopy(r['inputs'].get('labels',[]))}
        if r.get('status') in ('queued','running'):
            job=self.service.jobs.get(r.get('job_id'))
            if (job and job.get('project_id')==r.get('extension_project_id')
                    and job.get('agent_request_id')==_step_id(r['workflow_id'],'render')):
                for source,target in (('stage','job_stage'),('step','step'),('steps','steps')):
                    if job.get(source) is not None:value[target]=job[source]
        return value
    def _update(self, wid, **fields):
        with self.lock:
            r=self._load(wid)
            if r.get('stop_requested') and fields.get('status') not in (None,'cancelled'):
                fields = {k:v for k,v in fields.items() if k != 'status'}
            if not any(r.get(k)!=v for k,v in fields.items()):return r
            r.update(fields);self._save(r);return r
    def _start_worker(self,wid):
        with self.lock:
            worker=self.workers.get(wid)
            if worker and worker.is_alive():return
            worker=threading.Thread(target=self._run,args=(wid,),daemon=True,name='studio-workflow-'+wid[:12])
            self.workers[wid]=worker;worker.start()

    def start(self,wid,payload):
        wid=identifier(wid)
        if set(payload)-{'plan','dry_run'} or type(payload.get('dry_run',False)) is not bool:
            raise StudioError('Некорректные параметры задания.')
        raw=payload.get('plan')
        batch=isinstance(raw,dict) and 'items' in raw
        if batch:
            if set(raw)!={'version','items'} or type(raw['version']) is not int or raw['version']!=1 or not isinstance(raw['items'],list) or not raw['items']:
                raise StudioError('Укажите непустой пакет планов версии 1.')
            plan={'version':1,'items':[_validate(item) for item in raw['items']]}
        else:plan=_validate(raw)
        for item in plan['items'] if batch else [plan]:
            source=item['source']
            if 'path' in source:
                path=Path(source['path'])
                if not path.is_file() or path.suffix.lower() not in ('.mp4','.mov','.mkv','.webm','.m4v'):
                    raise StudioError('Исходное видео не найдено.',404)
            else:
                project=self.store.get(source['project_id'])
                if project.get('workspace')!='clip_edit' or project.get('revision') != source['revision']:
                    raise StudioError('Проект изменился или не является видеоредактором.',409)
        if payload.get('dry_run'):
            result={'workflow_id':wid,'status':'validated','stage':'validated'}
            if batch:result.update(total=len(plan['items']),completed_count=0,current_index=0,output_paths=[])
            return result
        with self.lock:
            old=read_json(self._path(wid))
            if old:
                if old['plan'] != plan:raise StudioError('Идентификатор уже использован для другого плана.',409)
                return self._public(old)
            r={'workflow_id':wid,'plan':plan,'status':'queued','stage':'open','stop_requested':False}
            if batch:r.update(completed_count=0,current_index=0,output_paths=[])
            self._save(r)
            self._start_worker(wid)
            return self._public(r)

    def read(self,wid,*,wait=False,timeout=600):
        identifier(wid)
        if type(wait) is not bool or type(timeout) not in (int,float) or not math.isfinite(timeout) or timeout<=0:
            raise StudioError('Некорректное ожидание.')
        end=time.monotonic()+timeout
        while True:
            self.console.enabled()
            with self.lock:
                r=self._load(wid)
                if r['status'] in ('queued','running') and wid not in self.workers:
                    r.update(status='interrupted',message='Studio была перезапущена; продолжите сохранённое задание.')
                    self._save(r)
            if not wait or r['status'] in TERMINAL:
                self.console.enabled()
                return self._public(r)
            if time.monotonic()>=end:
                self.console.enabled()
                value=self._public(r);value['timed_out']=True;return value
            if self.service.closing.wait(min(.25,max(0,end-time.monotonic()))):
                self.console.enabled()
                return self._public(r)

    def resume(self,payload):
        if set(payload)-{'workflow_id','prompt'} or 'workflow_id' not in payload:raise StudioError('Укажите workflow_id.')
        wid=identifier(payload['workflow_id'])
        with self.lock:
            r=self._load(wid)
            if 'items' in r['plan']:
                return self._resume_batch(r,payload)
            if r['status'] in ('completed','cancelled','failed'):return self._public(r)
            if wid in self.workers and r['status'] in ('queued','running'):
                return self._public(r)
            if 'prompt' in payload:
                prompt=payload['prompt']
                if r['status']!='needs_input' or not isinstance(prompt,str) or not prompt.strip():
                    raise StudioError('Новый промпт допустим только при запросе уточнения.',409)
                plan=copy.deepcopy(r['plan']);plan['extend']['prompt']=prompt;_validate(plan)
                r['resolved_prompt_template']=prompt
            r.update(status='queued',stop_requested=False,resume_requested=True,message='Продолжаем сохранённое задание.')
            self._save(r)
            if wid in self.workers:self.restart_pending.add(wid)
            else:self._start_worker(wid)
            return self._public(r)

    def stop(self,payload):
        if set(payload)!={'workflow_id'}:raise StudioError('Укажите workflow_id.')
        wid=identifier(payload['workflow_id'])
        with self.lock:
            r=self._load(wid)
            if r['status'] in ('completed','cancelled'):return self._public(r)
            r.update(stop_requested=True,status='cancelled',message='Остановлено пользователем.')
            self._save(r)
            if 'items' in r['plan']:
                child=read_json(self._path(_batch_child(wid,r['current_index']))) if r['current_index']<len(r['plan']['items']) else None
                if child:
                    child.update(stop_requested=True,status='cancelled',message='Остановлено пользователем.')
                    self._save(child)
            else:child=None
        self._cancel_owned(child if child else r)
        if child:
            with self.lock:
                child=self._load(child['workflow_id'])
                if child['status']=='interrupted':
                    current=self._load(wid);current.update(status='interrupted',message=child['message']);self._save(current)
        return self._public(self._load(wid))

    def _cancel_owned(self,r):
        job=self.service.jobs.get(r.get('job_id'))
        if (job and job.get('status') in ACTIVE and job.get('project_id')==r.get('extension_project_id')
                and job.get('agent_request_id')==_step_id(r['workflow_id'],'render')):
            try:self.service.cancel(job['id'])
            except Exception as exc:
                with self.lock:
                    current=self._load(r['workflow_id'])
                    current.update(status='interrupted',message='Не удалось подтвердить остановку задания: '+str(exc)[:1000])
                    self._save(current)

    def _allowed(self,wid):
        with self.lock:
            r=self._load(wid)
            if r.get('stop_requested'):return False
            if self.service.closing.is_set() or self.service.settings.get().get('agent_control_enabled') is not True:
                r.update(status='interrupted',message='Доступ отключён или Studio закрывается. Продолжите после восстановления доступа.')
                self._save(r);return False
            return True

    def _call(self,wid,stage,action,pid,payload):
        args={'action':action,'request_id':_step_id(wid,stage),'payload':payload}
        if pid:args['project_id']=pid
        return self.console.call('studio_do',args)

    def _recover_open(self, wid, source):
        """Recover only the newly created project tagged by this request."""
        path=Path(source['path']).resolve()
        stat=path.stat();matches=[]
        for row in self.store.list():
            if row.get('workspace') != 'clip_edit':continue
            project=self.store.get(row['id'])
            media=project.get('clip_editor',{}).get('source',{})
            if (project.get('clip_open_request_id')==_step_id(wid,'open')
                    and media.get('storage_mode')=='linked' and media.get('external_path')==str(path)
                    and media.get('bytes')==stat.st_size and media.get('mtime_ns')==stat.st_mtime_ns):
                matches.append(project)
        if len(matches)==1:
            return {'id':matches[0]['id'],'revision':matches[0]['revision']}
        raise StudioError('Открытие могло завершиться; связанный проект не определён однозначно.',409)

    def _recover_prepare(self, wid, record):
        """Adopt only the child tagged by this exact durable request."""
        from .media_inputs import input_contract
        request=_step_id(wid,'prepare')
        children=[]
        for row in self.store.list():
            project=self.store.get(row['id'])
            if project.get('clip_extension_request_id')==request:
                children.append(project)
        if len(children)!=1:raise StudioError('Результат подготовки не определён однозначно.',409)
        child=children[0];parent=self.store.get(record['project_id'])
        if (child.get('clip_extension_preparation')!='ready'
                or child.get('clip_extension_parent',{}).get('project_id')!=parent['id']
                or child['id'] not in parent.get('clip_editor',{}).get('extensions',[])
                or child.get('clip_extension_parent_revision')!=parent.get('revision')):
            raise StudioError('Подготовка не завершена. Материалы сохранены; проверьте продолжение.',409)
        return {'extension_project_id':child['id'],'parent_revision':parent['revision'],
                'inputs':input_contract(child,0)}

    def _run(self,wid):
        try:
            if 'items' in self._load(wid)['plan']:self._execute_batch(wid)
            else:self._execute(wid)
        except Exception as exc:
            with self.lock:
                r=self._load(wid)
                if r.get('stop_requested'):return
                # Unknown effects are never retried automatically.
                r.update(status='interrupted' if r.get('stage','').startswith('dispatching_') else 'failed',
                         message=str(exc)[:2000])
                self._save(r)
        finally:
            with self.lock:
                if self.workers.get(wid) is threading.current_thread():
                    self.workers.pop(wid,None)
                    if wid in self.restart_pending:
                        self.restart_pending.discard(wid)
                        if not self._load(wid).get('stop_requested'):self._start_worker(wid)

    def _resume_batch(self,r,payload):
        wid=r['workflow_id']
        if r['status'] in ('completed','cancelled','failed') or r.get('stop_requested'):return self._public(r)
        if wid in self.workers and r['status'] in ('queued','running'):return self._public(r)
        index=r['current_index']
        child=read_json(self._path(_batch_child(wid,index)))
        if 'prompt' in payload:
            prompt=payload['prompt']
            if not child or child['status']!='needs_input' or not isinstance(prompt,str) or not prompt.strip():
                raise StudioError('Новый промпт допустим только при запросе уточнения.',409)
            plan=copy.deepcopy(child['plan']);plan['extend']['prompt']=prompt;_validate(plan)
            child['resolved_prompt_template']=prompt
        if child and child['status']!='completed':
            child.update(status='queued',stop_requested=False,resume_requested=True,message='Продолжаем сохранённое задание.')
            self._save(child)
        r.update(status='queued',stop_requested=False,message='Продолжаем сохранённое задание.')
        self._save(r)
        if wid in self.workers:self.restart_pending.add(wid)
        else:self._start_worker(wid)
        return self._public(r)

    def _execute_batch(self,wid):
        while self._allowed(wid):
            with self.lock:
                r=self._load(wid)
                if r.get('stop_requested'):return
                index=r['current_index']
                if index==len(r['plan']['items']):
                    r.update(status='completed',stage='completed',message='Готово');self._save(r);return
                cid=_batch_child(wid,index)
                child=read_json(self._path(cid))
                if not child:
                    child={'workflow_id':cid,'plan':r['plan']['items'][index],'status':'queued','stage':'open','stop_requested':False}
                    self._save(child)
                r.update(status='running',stage='running');self._save(r)
            try:
                if child['status']!='completed':self._execute(cid)
            except Exception as exc:
                with self.lock:
                    child=self._load(cid)
                    if not child.get('stop_requested'):
                        child.update(status='interrupted' if child.get('stage','').startswith('dispatching_') else 'failed',message=str(exc)[:2000])
                        self._save(child)
            with self.lock:
                r=self._load(wid);child=self._load(cid)
                if child['status']=='completed':
                    r['output_paths'].append(child['output_path'])
                    r['completed_count']=index+1;r['current_index']=index+1
                    self._save(r)
                    if r.get('stop_requested'):return
                    continue
                if r.get('stop_requested'):return
                r.update(status=child['status'],stage=child['stage'],message=child.get('message',''))
                self._save(r);return

    def _execute(self,wid):
        if not self._allowed(wid):return
        r=self._load(wid);plan=r['plan'];source=plan['source'];ext=plan['extend']
        if not r.get('project_id'):
            if 'project_id' in source:
                project=self.store.get(source['project_id'])
                if project['revision'] != source['revision']:raise StudioError('Ревизия исходного проекта изменилась.',409)
                r=self._update(wid,project_id=source['project_id'],parent_revision=source['revision'],stage='prepare',status='running')
            else:
                receipt=read_json(self.console.private/'requests'/(_step_id(wid,'open')+'.json'))
                self._update(wid,status='running',stage='dispatching_open')
                if not self._allowed(wid):return
                opened=(self._recover_open(wid,source) if receipt and receipt.get('state') != 'completed' else
                        self._call(wid,'open','open_video',None,{k:source[k] for k in ('path','title') if k in source}))
                r=self._update(wid,project_id=opened.get('id') or opened.get('project_id'),parent_revision=opened['revision'],stage='prepare')
                if not r['project_id']:raise StudioError('Открытие не вернуло проект.',409)
        if not self._allowed(wid):return
        r=self._load(wid)
        if not r.get('extension_project_id'):
            # A dispatching receipt without a finished result is ambiguous:
            # never create a second child just because a response was lost.
            receipt=read_json(self.console.private/'requests'/(_step_id(wid,'prepare')+'.json'))
            d={k:v for k,v in ext.items() if k != 'prompt'}
            d['revision']=r['parent_revision']
            self._update(wid,status='running',stage='dispatching_prepare')
            if not self._allowed(wid):return
            prepared=(self._recover_prepare(wid,r) if receipt and receipt.get('state') != 'completed' else
                      self._call(wid,'prepare','edit_extend',r['project_id'],d))
            r=self._update(wid,extension_project_id=prepared['extension_project_id'],
                           parent_revision=prepared['parent_revision'],inputs=prepared['inputs'],stage='render')
        if not self._allowed(wid):return
        r=self._load(wid)
        if not r.get('job_id'):
            try:prompt=_prompt(r.get('resolved_prompt_template',ext['prompt']),r['inputs'])
            except StudioError as exc:
                self._update(wid,status='needs_input',stage='prompt',message=str(exc));return
            render_id=_step_id(wid,'render')
            existing=next((j for j in self.service.jobs.values() if j.get('agent_request_id')==render_id
                           and j.get('project_id')==r['extension_project_id']),None)
            if existing:
                r=self._update(wid,job_id=existing['id'],stage='waiting')
            else:
                receipt=read_json(self.console.private/'requests'/(render_id+'.json'))
                if receipt and receipt.get('state') != 'completed':
                    raise StudioError('Запуск мог быть отправлен в движок. Проверьте задание и reconnect.',409)
                self._update(wid,status='running',stage='dispatching_render')
                if not self._allowed(wid):return
                rendered=self._call(wid,'render','edit_extend_render',r['project_id'],
                    {'revision':r['parent_revision'],'extension_project_id':r['extension_project_id'],'prompt':prompt})
                r=self._update(wid,job_id=rendered['job_id'],stage='waiting')
                if r.get('stop_requested'):
                    self._cancel_owned(r);return
        while self._allowed(wid):
            r=self._load(wid);job=self.service.jobs.get(r['job_id'])
            if not job:
                self._update(wid,status='interrupted',message='Задание не найдено; проверьте восстановление.',stage='waiting');return
            status=job.get('status')
            if status in ACTIVE:
                self._update(wid,status='running',stage='waiting',message=job.get('message','Выполняется'))
                self.service.closing.wait(.25);continue
            if status=='completed':
                result=self.console.result(r['extension_project_id'],job.get('result_take_id') or job.get('take_id'))
                if Path(result['output_path']).name.lower() != 'composite.mp4':
                    raise StudioError('Готовое продолжение ещё не собрано в итоговый ролик.',409)
                self._update(wid,status='completed',stage='completed',output_path=result['output_path'],message='Готово');return
            if status=='interrupted':
                if r.get('resume_requested') and (job.get('submitted') or job.get('engine_prompt_completed')):
                    self._update(wid,resume_requested=False,stage='reconnect')
                    self._call(wid,'reconnect','reconnect',r['extension_project_id'],{'job_id':r['job_id']})
                    continue
                self._update(wid,status='interrupted',stage='waiting',message='Задание прервано; используйте штатный reconnect.');return
            self._update(wid,status='cancelled' if status=='cancelled' else 'failed',stage='waiting',message=job.get('message','Задание не завершилось'));return
