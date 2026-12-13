"""Project-scoped experimental Exo2Ego sessions and owned queued jobs."""
from __future__ import annotations

import copy
import math
import re
import secrets
import shutil
import threading
from pathlib import Path

from .storage import StudioError, atomic_json, contained, identifier, now, read_json, uid
from .clip_edit import source_path

ACTIVE = {'queued', 'running', 'cancelling'}


def manager(service):
    with service.store.lock:
        if not hasattr(service, '_exo2ego'):
            service._exo2ego = Exo2Ego(service)
        return service._exo2ego


class Exo2Ego:
    def __init__(self, service):
        self.service = service
        self.store = service.store
        self.lock = threading.RLock()
        self.preparing = {}

    def root(self, pid):
        return contained(self.store.project_dir(pid), 'exo2ego')

    def session_dir(self, pid, sid):
        return contained(self.root(pid), 'sessions/' + identifier(sid))

    def job_dir(self, pid, sid, jid):
        return contained(self.session_dir(pid, sid), 'jobs/' + identifier(jid))

    def checked(self, pid, revision):
        p = self.store.get(pid)
        if p.get('workspace') != 'clip_edit' or p.get('trashed_at'):
            raise StudioError('Откройте доступный проект правки видео.', 409)
        if type(revision) is not int or p.get('revision') != revision:
            raise StudioError('Проект изменился. Обновите редактор и повторите выбор.', 409)
        return p

    def selection(self, p, obj):
        if not isinstance(obj, dict): raise StudioError('Выберите участок.')
        start, end = obj.get('start'), obj.get('end')
        if any(type(x) not in (int,float) or not math.isfinite(x) for x in (start,end)):
            raise StudioError('Укажите корректные границы участка.')
        duration = p['clip_editor']['source']['video_duration']
        if not 0 <= start < end <= duration + 1e-6:
            raise StudioError('Участок выходит за пределы исходника.')
        return {'start':float(start), 'end':float(end)}

    def _sessions(self, pid):
        folder = self.root(pid) / 'sessions'
        if not folder.is_dir(): return []
        rows = []
        for path in folder.glob('*/session.json'):
            if path.parent.is_symlink(): continue
            try:
                value = read_json(path)
                if isinstance(value,dict) and value.get('id') == path.parent.name: rows.append(value)
            except (OSError,ValueError): continue
        return rows

    def _session(self, pid, sid):
        result = read_json(self.session_dir(pid,sid) / 'session.json')
        if not isinstance(result,dict) or result.get('id') != sid:
            raise StudioError('Анализ участка не найден.',404)
        return result

    def _matching(self, session, revision, selection):
        return session.get('revision') == revision and session.get('selection') == selection

    def _result_url(self,pid,jid,kind='result'):
        return f'/api/clip-edits/{pid}/exo2ego/jobs/{jid}/{kind}'

    def install_status(self,pid):
        project = self.store.get(pid)
        if project.get('workspace') != 'clip_edit' or project.get('trashed_at'):
            raise StudioError('Откройте доступный проект правки видео.',409)
        from .exo_install import inspect_install
        result = dict(inspect_install(self.service))
        jobs = [j for j in self.service.jobs.values() if j.get('exo_install')]
        job = next((j for j in reversed(jobs) if j.get('status') in ACTIVE), None)
        if job is None:
            job = next((j for j in reversed(jobs) if j.get('project_id') == pid), None)
        result.update(status=job.get('status') if job else 'idle',
                      stage=job.get('message') if job else '',
                      job_id=job.get('id') if job else None)
        return result

    def install(self,pid,payload):
        if payload.get('accept_terms') is not True:
            raise StudioError('Для установки ознакомьтесь с условиями компонентов и подтвердите их.',409)
        with self.lock:
            with self.store.lock:
                project=self.checked(pid,payload.get('revision'))
                active=next((j for j in self.service.jobs.values() if j.get('exo_install') and j.get('status') in ACTIVE),None)
                if active:
                    return {'job_id':active['id'],'status':active['status']}
                def worker(job):
                    cancel=self.service.cancel_events[job['id']]
                    def update(message):
                        with self.store.lock:
                            job['message']=str(message)[:300]
                            self.service.persist_job(job)
                        self.service.events.publish(job)
                    from .exo_install import ensure_install
                    ensure_install(self.service,cancel,update)
                    if cancel.is_set() or self.service.closing.is_set():
                        self.service.finish(job,'cancelled','Установка отменена.')
                    else:
                        self.service.finish(job,'completed','Компоненты подготовлены.')
                return self.service.launch(project,'prepare',worker,extra={'motion_direction':True,'exo_install':True})

    def _require_install(self,pid):
        status=self.install_status(pid)
        if not status.get('ready'):
            raise StudioError('Подготовьте компоненты «Глазами героя» через установку.',409,
                              code='exo_install_required',install=status)

    def prepare(self,pid,payload):
        with self.store.lock:
            project = self.checked(pid,payload.get('revision'))
            selection = self.selection(project,payload.get('selection'))
        key = (pid, project['revision'], selection['start'], selection['end'])
        with self.lock:
            pending = self.preparing.get(key)
            if pending is None:
                pending = {'event':threading.Event()}
                self.preparing[key] = pending
                owner = True
            else:
                owner = False
        if not owner:
            pending['event'].wait()
            if 'error' in pending: raise pending['error']
            return copy.deepcopy(pending['result'])
        try:
            result = self._prepare_impl(pid,payload)
            pending['result'] = result
            return result
        except Exception as exc:
            pending['error'] = exc
            raise
        finally:
            with self.lock:
                self.preparing.pop(key,None)
                pending['event'].set()

    def _prepare_impl(self,pid,payload):
        with self.store.lock:
            p = self.checked(pid,payload.get('revision'))
            selection = self.selection(p,payload.get('selection'))
            source = source_path(self.store,p)
        matching = [s for s in self._sessions(pid) if self._matching(s,p['revision'],selection) and s.get('status')=='ready']
        if matching:
            session = matching[-1]
            return self._prepared(pid,session)
        self._require_install(pid)
        sid = uid(); work = self.session_dir(pid,sid)
        work.mkdir(parents=True,exist_ok=False)
        session = {'id':sid,'revision':p['revision'],'selection':selection,'status':'analyzing','created_at':now()}
        atomic_json(work/'session.json', session)
        done = threading.Event(); outcome = {}
        def worker(job):
            try:
                from .exo_media import analyze
                outcome['data'] = analyze(source,work,selection['start'],selection['end'],cancel=self.service.cancel_events[job['id']],service=self.service)
                if self.service.cancel_events[job['id']].is_set():
                    raise StudioError('Анализ отменён.',409)
                with self.store.lock:
                    self.checked(pid, session['revision']); source_path(self.store,self.store.get(pid))
                data = outcome['data']
                if not isinstance(data,dict) or not isinstance(data.get('people'),list) or data.get('selection') != selection:
                    raise StudioError('Анализ вернул некорректные данные участка.',409)
                session.update(status='ready',analysis=data)
                atomic_json(work/'session.json',session)
                self.service.finish(job,'completed','Анализ героя завершён.')
            except Exception as exc:
                outcome['error'] = exc
                session.update(status='failed')
                atomic_json(work/'session.json',session)
                self.service.finish(job,'cancelled' if self.service.cancel_events[job['id']].is_set() else 'failed','Анализ не завершён.')
            finally: done.set()
        launch = self.service.launch(p,'render',worker,extra={'motion_direction':True,'exo_analysis':True})
        # Worker runs in Studio's existing GPU queue. HTTP remains responsive
        # in other request threads; the editor awaits the analysis response.
        while not done.wait(.25):
            if self.service.closing.is_set(): self.service.cancel_events[launch['job_id']].set()
            state = self.service.jobs.get(launch['job_id'], {}).get('status')
            if state in ('cancelled', 'failed', 'interrupted'):
                outcome.setdefault('error', StudioError('Анализ был прерван.',409))
                session['status'] = 'failed'
                atomic_json(work/'session.json', session)
                break
        if 'error' in outcome:
            error=outcome['error']
            if isinstance(error,StudioError): raise error
            raise StudioError('Не удалось подготовить анализ. Проверьте доступность компонентов.',409) from error
        return self._prepared(pid,session)

    def _prepared(self,pid,session):
        result = copy.deepcopy(session['analysis'])
        result.update(session_id=session['id'])
        jobs = self._jobs(pid)
        matches = [j for j in jobs if j.get('session_id')==session['id']]
        active = [j for j in matches if j.get('status') in ACTIVE]
        completed = [j for j in matches if j.get('status')=='completed']
        result['active_job_id'] = active[-1]['id'] if active else None
        result['last_completed_job_id'] = completed[-1]['id'] if completed else None
        return result

    def _jobs(self,pid):
        folder = self.root(pid) / 'sessions'
        if not folder.is_dir(): return []
        result=[]
        for file in folder.glob('*/jobs/*/job.json'):
            if file.parent.is_symlink() or file.parent.parent.parent.is_symlink(): continue
            try:
                row=read_json(file)
                if isinstance(row,dict) and row.get('id')==file.parent.name:
                    live=self.service.jobs.get(row['id'])
                    if row.get('status') in ACTIVE and (not live or live.get('status') not in ACTIVE):
                        if live and live.get('status') == 'cancelled':
                            row['status']='cancelled'; row['stage']='Задание отменено.'
                        else:
                            row['status']='interrupted'; row['stage']='Задание было прервано.'
                    result.append(row)
            except (OSError,ValueError): continue
        return sorted(result,key=lambda j:j.get('created_at',''))

    def _job(self,pid,jid):
        identifier(jid)
        row=next((x for x in self._jobs(pid) if x['id']==jid),None)
        if not row: raise StudioError('Задание не найдено.',404)
        return row

    def create(self,pid,payload):
        with self.lock:
            with self.store.lock:
                p=self.checked(pid,payload.get('revision'))
                selection=self.selection(p,payload.get('selection'))
                source=source_path(self.store,p)
            self._require_install(pid)
            sid=identifier(payload.get('session_id'))
            session=self._session(pid,sid)
            if session.get('status')!='ready' or not self._matching(session,p['revision'],selection):
                raise StudioError('Анализ относится к другому участку или версии проекта.',409)
            if payload.get('audio_mode','original')!='original': raise StudioError('Для этого режима нужен исходный звук.')
            person=payload.get('person')
            people=session['analysis']['people']
            if not isinstance(person,dict): raise StudioError('Выберите героя.')
            if 'id' in person:
                if set(person)!={'id'} or not any(isinstance(x,dict) and x.get('id')==person['id'] for x in people):
                    raise StudioError('Такого героя нет в анализе.',409)
            elif 'point' in person and set(person)=={'point'}:
                point=person['point']
                if not isinstance(point,dict): raise StudioError('Укажите точку героя.')
                x,y,t=point.get('x'),point.get('y'),point.get('time')
                if any(type(v) not in (int,float) or not math.isfinite(v) for v in (x,y,t)) or not (0<=x<=1 and 0<=y<=1 and selection['start']<=t<=selection['end']):
                    raise StudioError('Точка героя вне участка.')
            else: raise StudioError('Выберите героя.')
            turbo=payload.get('turbo',True)
            if type(turbo) is not bool: raise StudioError('Параметр Turbo должен быть логическим значением.')
            from .exo_engine.sizes import output_dimensions
            if ('width' in payload)!=('height' in payload):
                raise StudioError('Укажите и ширину, и высоту кадра.')
            try:
                width,height=output_dimensions((payload.get('width',640),payload.get('height',640)))
            except ValueError as exc:
                raise StudioError(str(exc)) from exc
            size={'width':width,'height':height}
            steps=payload.get('steps',8 if turbo else 20); seed=payload.get('seed',42)
            if type(steps) is not int or not 1<=steps<=10000 or type(seed) is not int or not 0<=seed<=2**32-1:
                raise StudioError('Укажите от 1 до 10000 шагов и корректный seed.')
            jobs = self._jobs(pid)
            for previous in jobs:
                if (previous.get('session_id')==sid and previous.get('status') in ACTIVE
                        and previous.get('turbo',True)==turbo and previous.get('steps')==steps
                        and previous.get('width',640)==width and previous.get('height',640)==height
                        and previous.get('requested_seed',previous.get('seed'))==seed and previous.get('person')==person):
                    return {'job_id':previous['id'],'status':previous['status'],'turbo':turbo,'steps':steps,**size}
            requested_seed = seed
            prior = [j for j in jobs if j.get('status') in ('failed','cancelled','interrupted','completed')]
            used = {j['seed'] for j in prior if type(j.get('seed')) is int and 0 <= j['seed'] <= 2**32-1}
            if prior and seed in used and (payload.get('retake') is True or prior[-1].get('status') in ('failed','cancelled','interrupted')):
                excluded = sorted(used)
                candidate = secrets.randbelow(2**32-len(excluded))
                for old_seed in excluded:
                    if candidate < old_seed: break
                    candidate += 1
                seed = candidate
            ready = threading.Event()
            def worker(job):
                ready.wait()
                jid=job['id']; folder=self.job_dir(pid,sid,jid); folder.mkdir(parents=True,exist_ok=True)
                meta={'id':jid,'session_id':sid,'selection':selection,'revision':session['revision'],'created_at':now(),
                      'status':'running','stage':'Подготовка', 'steps':steps,'seed':seed,'requested_seed':requested_seed,'turbo':turbo,'person':copy.deepcopy(person),**size}
                def save(): atomic_json(folder/'job.json',meta)
                save(); cancel=self.service.cancel_events[jid]
                def progress(data):
                    if not isinstance(data,dict): return
                    stage=data.get('stage'); value=data.get('progress')
                    with self.store.lock:
                        if isinstance(stage,str): meta['stage']=stage[:200]
                        if type(value) in (int,float) and math.isfinite(value) and 0<=value<=100: meta['progress']=float(value)
                        preview=data.get('preview_path')
                        if preview is not None:
                            try:
                                preview=Path(preview).resolve(strict=True)
                                if preview.is_relative_to(self.session_dir(pid,sid).resolve()) and preview.is_file():
                                    target=folder/'preview.mp4'
                                    if preview!=target.resolve(): shutil.copyfile(preview,target)
                                    meta['preview']=True
                            except (OSError,ValueError): pass
                        save()
                try:
                    from .exo_media import render
                    output=Path(render(source,self.session_dir(pid,sid),person,selection['start'],selection['end'],steps,seed,cancel,progress,service=self.service,turbo=turbo,**size)).resolve(strict=True)
                    if cancel.is_set() or self.service.closing.is_set(): raise StudioError('Создание отменено.',409)
                    if not output.is_file() or not output.is_relative_to(self.session_dir(pid,sid).resolve()) or output.suffix.lower()!='.mp4' or output.stat().st_size<=0:
                        raise StudioError('Медиаслой не сохранил результат в рабочую папку.',409)
                    from .auto_color import correct_video
                    meta['stage']='Согласуем цвет нового ракурса'; save()
                    from .media_inputs import MediaCancelled
                    try:
                        # The POV can start anywhere in the source. Its first frames
                        # are a better anchor than the unrelated end of the source.
                        meta['color_match']=correct_video(output, cancelled=cancel.is_set)
                    except MediaCancelled:
                        raise
                    except Exception as exc:
                        meta['color_match']={'status':'failed','reason':str(exc)}
                    from .media_inputs import probe
                    info = probe(output, cancelled=cancel.is_set)
                    streams = info.get('streams',[])
                    if not any(row.get('codec_type') == 'video' for row in streams):
                        raise StudioError('В результате отсутствует видеодорожка.',409)
                    if p['clip_editor']['source'].get('audio_streams',0) and not any(row.get('codec_type') == 'audio' for row in streams):
                        raise StudioError('В результате отсутствует исходный звук.',409)
                    try:
                        result_duration = float(info.get('format',{}).get('duration',0))
                    except (ValueError,TypeError):
                        result_duration = 0
                    if not math.isfinite(result_duration) or abs(result_duration-(selection['end']-selection['start'])) > .1:
                        raise StudioError('Длительность результата не соответствует выбранному участку.',409)
                    with self.store.lock:
                        self.checked(pid,session['revision']); source_path(self.store,self.store.get(pid))
                        target=folder/'result.mp4'
                        if output!=target.resolve(): shutil.copyfile(output,target)
                        if cancel.is_set(): raise StudioError('Создание отменено.',409)
                        meta.update(status='completed',stage='Готов отдельный фрагмент',progress=100.,completed_at=now())
                        save()
                    # Remove only this run's generated intermediates after the
                    # result and optional preview were safely published.
                    run_dir = output.parent
                    if run_dir.parent == self.session_dir(pid,sid).resolve() and re.fullmatch(r'run-[0-9a-f]{16}', run_dir.name):
                        shutil.rmtree(run_dir, ignore_errors=True)
                    self.service.finish(job,'completed','Отдельный фрагмент готов.')
                except Exception as exc:
                    meta.update(status='cancelled' if cancel.is_set() else 'failed',stage='Создание не завершено',
                                error=str(exc) if isinstance(exc,StudioError) else 'Не удалось создать ракурс. Проверьте компоненты и повторите.')
                    save(); self.service.finish(job,meta['status'],meta['stage'])
            launch=self.service.launch(p,'render',worker,extra={'motion_direction':True,'exo_render':True,'turbo':turbo,'steps':steps,'seed':seed,**size})
            jid=launch['job_id']; folder=self.job_dir(pid,sid,jid); folder.mkdir(parents=True,exist_ok=True)
            if not (folder/'job.json').exists():
                atomic_json(folder/'job.json',{'id':jid,'session_id':sid,'selection':selection,'revision':session['revision'],
                            'status':'queued','stage':'В очереди','created_at':now(),
                            'turbo':turbo,'steps':steps,'seed':seed,'requested_seed':requested_seed,'person':copy.deepcopy(person),**size})
            ready.set()
            return {'job_id':jid,'status':launch.get('status','queued'),'turbo':turbo,'steps':steps,**size}

    def job(self,pid,jid):
        self.store.get(pid); identifier(jid)
        installation=self.service.jobs.get(jid)
        if installation and installation.get('exo_install'):
            return {'job_id':jid,'status':installation.get('status'),'stage':installation.get('message','')}
        row=self._job(pid,jid)
        live=self.service.jobs.get(jid)
        status=row['status']
        if status == 'interrupted':
            row['error'] = 'Задание было прервано. Можно создать ракурс заново.'
            status = 'failed'
        if status in ACTIVE and live and live.get('status') in ACTIVE: status='running'
        result={k:row[k] for k in ('selection','stage','progress','error','steps','person','revision','session_id','color_match') if k in row}
        result.update(status=status,job_id=jid,turbo=row.get('turbo',True),
                      width=row.get('width',640),height=row.get('height',640))
        if row.get('preview') and (self.job_dir(pid,row['session_id'],jid)/'preview.mp4').is_file():
            result['preview_url']=self._result_url(pid,jid,'preview')
        if status=='completed':
            if (self.job_dir(pid,row['session_id'],jid)/'result.mp4').is_file():
                result['result_url']=self._result_url(pid,jid)
            else:
                result.update(status='failed',error='Сохранённый файл результата недоступен.')
        return result

    def media(self,pid,jid,kind):
        row=self._job(pid,jid)
        if kind=='result' and row.get('status')!='completed': raise StudioError('Результат ещё не готов.',409)
        if kind=='preview' and not row.get('preview'): raise StudioError('Черновик ещё не готов.',404)
        path=contained(self.job_dir(pid,row['session_id'],jid),kind+'.mp4')
        if not path.is_file(): raise StudioError('Файл результата недоступен.',404)
        return path

    def cancel(self,pid,jid):
        self.store.get(pid); identifier(jid)
        installation=self.service.jobs.get(jid)
        if installation and installation.get('exo_install'):
            return self.service.cancel(jid)
        row=self._job(pid,jid)
        if row['status'] in ACTIVE: return self.service.cancel(jid)
        return {'job_id':jid,'status':row['status']}

    def results(self,pid):
        project=self.store.get(pid)
        results=[]
        sessions={}
        for row in self._jobs(pid):
            if row.get('status')!='completed':continue
            item=self.job(pid,row['id'])
            if not item.get('result_url'):continue
            sid=item.get('session_id')
            # Reopen archived takes even if old analysis is no longer available.
            if sid and item.get('revision')==project['revision'] and sid not in sessions:
                try:
                    record=self._session(pid,sid)
                    if record.get('status')=='ready' and self._matching(record,project['revision'],item['selection']):
                        analysis=record['analysis']
                        sessions[sid]={k:analysis[k] for k in ('people','source_has_audio','view_hint') if k in analysis}
                except (OSError,ValueError,KeyError,StudioError):
                    pass
            results.append(item)
        return {'results':results,'sessions':sessions}
