from __future__ import annotations

import copy
import threading
import time
import uuid
import hashlib
import re
import os

from .engine import Engine
from .llm import Planner
from .settings import Settings
from .render_spec import preflight_source_artifacts
from .prompt_state import bind as bind_prompt, state as prompt_state, feedback_pending
from .take_dependencies import uses_previous, needs_previous, with_previous
from .storage import Store, StudioError, atomic_json, identifier, now, read_json, uid, validate_scene

PROCESS_INSTANCE = uuid.uuid4().hex

ACTIVE = {"queued", "running", "cancelling"}


def uses_gpu(candidate):
    return (candidate.get('kind') in ('render', 'director', 'continuous_video', 'sweep') or candidate.get('engine_command') and candidate.get('scope') not in ('writer','none') or candidate.get('video_edit')
            or candidate.get('rtx_upscale') or candidate.get('face_film') or candidate.get('interpolation') == 'rife')


class Service:
    def __init__(self, root, *, agent_mode=False):
        self.agent_mode = agent_mode
        from .job_events import JobEvents
        self.events = JobEvents()
        self.store = Store(root)
        self.client_id = "minimax-studio-" + hashlib.sha256(str(self.store.root).encode()).hexdigest()[:12]
        self.settings = Settings(self.store)
        self.settings.local_writer.external_only = bool(agent_mode)
        self.engine = Engine(self.store, self.settings)
        self.engine.service = self
        self.prepare_engine_cache()
        self.planner = Planner(self.settings)
        from .reference_library import ReferencePicker
        self.reference_picker = ReferencePicker(self.store)
        from .audio_workspace import AudioWorkspace
        self.audio = AudioWorkspace(self)
        from .discovery import Discovery
        self.discovery = Discovery(self)
        from .full_bundle import FullBundle
        self.portable = FullBundle(self)
        from .model_free_bundle import ModelFreeBundle
        self.model_free_portable = ModelFreeBundle(self)
        from .distribution_patch import PatchBundle
        self.patch_portable = PatchBundle(self)
        from .computer_check import ComputerCheck
        self.computer_check = ComputerCheck(self)
        from .clip_edit import ClipEditor
        self.clip_editor = ClipEditor(self)
        from .model_downloads import ModelDownloads
        self.model_downloads = ModelDownloads(self)
        self.jobs = {}
        self.workers = {}
        self.cancel_events = {}
        self.closing = threading.Event()
        self.recovery_cleanup_pending = set()
        self.completion_events = None
        self.cache_timer = None
        self.cached_render = None
        self.startup_warnings = []
        update_error = self.store.root / 'runtime/update-error.txt'
        if update_error.is_file():
            try:
                text = update_error.read_text(encoding='utf-8').strip()
                if text:
                    self.startup_warnings.append(text)
            except OSError:
                pass
        unreadable_jobs = set()
        for path in (self.store.data / "jobs").glob("*.json"):
            try:
                job = read_json(path)
                if not isinstance(job, dict) or any(not isinstance(job.get(key), str) or not job[key] for key in ('id', 'project_id', 'kind', 'status', 'created_at')):
                    raise ValueError('Missing job fields')
                if identifier(job['id']) != path.stem:
                    raise ValueError('Job ID does not match filename')
                identifier(job['project_id'])
                if job['status'] not in ACTIVE | {'completed', 'failed', 'cancelled', 'interrupted'}:
                    raise ValueError('Unknown job status')
                if job['status'] in ACTIVE:
                    project = self.store.get(job['project_id'])
                    index = job.get('scene_index')
                    if index is not None and (type(index) is not int or not 0 <= index < len(project['scenes'])):
                        raise ValueError('Invalid scene index')
                    if type(job.get('recovery_count', 0)) is not int:
                        raise ValueError('Invalid recovery counter')
                    if (job['kind'] == 'publish' or job.get('extension')) and not isinstance(job.get('project_status_before'), str):
                        raise ValueError('Missing prior project state')
                if 'updated_at' in job and (not isinstance(job['updated_at'], str) or not job['updated_at'].strip()):
                    job['updated_at'] = job['created_at']
                    self.startup_warnings.append(f'В журнале {path.name} повреждена дата обновления. Используется дата создания; задание доступно.')
                self.jobs[job["id"]] = job
            except (OSError, ValueError, TypeError, StudioError) as exc:
                unreadable_jobs.add(path.stem)
                self.startup_warnings.append(f'Не удалось прочитать журнал {path.name}. Файл сохранён в data/jobs для восстановления. Остальные проекты доступны.')
        if unreadable_jobs:
            self.recover_unreadable_jobs(unreadable_jobs)
        if self.startup_warnings:
            atomic_json(self.store.root / 'runtime/logs/job-recovery.json', {'warnings': self.startup_warnings, 'created_at': now()})
        self.recover()
        from .auto_update import AutoUpdate
        self.auto_update = AutoUpdate(self)
        self.auto_update.background()
        if not self.agent_mode:
            self.settings.local_writer.resume_pending(self)
        from .character_library import migrate
        migrate(self.store)
        from .project_layout import migrate as migrate_project_layout
        self.startup_warnings.extend(migrate_project_layout(self.store, self.jobs))
        from .project_recovery_cleanup import retry_trashed
        threading.Thread(target=retry_trashed, args=(self,), daemon=True, name='studio-project-recovery-cleanup').start()
        from .progress import listen
        threading.Thread(target=listen, args=(self,), daemon=True, name="studio-progress").start()

    def prepare_engine_cache(self, *, refresh=False):
        # Prefer the user's selected installation; a fresh Lite may not yet be
        # connected, in which case prepare its bundled pair during setup.
        try:
            from pathlib import Path
            from .engine_cache import schedule
            root = Path(self.store.root).resolve()
            settings = self.settings.get()
            python = (root / settings.get('python_path', '')).resolve()
            comfy = (root / settings.get('comfy_path', '')).resolve()
            if not python.is_file() or not (comfy / 'main.py').is_file():
                python = (root / 'MiniMaxRuntime/python_embeded/python.exe').resolve()
                comfy = (root / 'MiniMaxRuntime/ComfyUI').resolve()
            if python.is_file() and (comfy / 'main.py').is_file():
                schedule(root, python, comfy, refresh=refresh)
        except Exception:
            # Preparation is optional and must never prevent Studio opening.
            pass

    def stop_engine_cache(self):
        try:
            from .engine_cache import stop
            stop(self.store.root.resolve())
        except Exception:
            pass

    def persist_job(self, job):
        job["updated_at"] = now()
        atomic_json(self.store.data / "jobs" / (job["id"] + ".json"), job)
        if hasattr(self, 'events'):
            if isinstance(job.get('preview_retake'), dict):
                from .render_preview import public_job
                self.events.publish(public_job(job))
            else:
                self.events.publish(job)

    def project(self, project_id):
        project = self.store.get(project_id)
        from .single_film import add_single_films
        project_folder=self.store.project_dir(project_id)
        add_single_films(project, project_folder)
        from .single_film import source_path
        for item in project.get('exports', []):
            try:
                item['available']=source_path(project_folder,item).is_file()
            except (StudioError,ValueError,TypeError,OSError,KeyError):
                item['available']=False
        for run in project.get('long_motion_runs', {}).values():
            receipt = self.jobs.get(run.get('job_id'))
            if receipt:
                run.update(status=receipt['status'], message=receipt.get('message', ''))
        from .clip_edit import reference_roles
        roles = reference_roles(project)
        for asset in project.get("references", []):
            role = roles.get(asset.get("id"))
            if isinstance(role, dict) and "description" in role:
                description = role["description"]
                asset["description"] = description if isinstance(description, str) else ""
        project["duration"] = project["scene_duration"]
        from .job_attempt_errors import public_snapshot
        project["jobs"] = sorted([public_snapshot(job) for job in self.jobs.values() if job["project_id"] == project_id], key=lambda j: j["created_at"])
        for job in project["jobs"]:
            job.pop('preview_settings', None)
            if isinstance(job.get('preview_retake'), dict):
                from .render_preview import public_retake
                job['preview_retake'] = public_retake(job['preview_retake'])
            recoverable = job.get('status') in ('failed', 'cancelled', 'interrupted')
            job['sample_recovery_available'] = recoverable and self.sample_recovery_available(job)
            job['partial_sampler_recovery'] = self.partial_sampler_recovery(job) if recoverable else []
            if job.get('seam_side'):
                from .seam_smoothing import finalize_available
                job['seam_finalize_available']=finalize_available(self,job)
        project["export_url"] = next((item.get("url") for item in reversed(project["exports"]) if item.get('url') and not item.get("stale")), None) or next((item.get('url') for item in reversed(project['exports']) if item.get('url')), None)
        for scene in project["scenes"]:
            scene["prompt_state"] = prompt_state(project, scene["index"])
            scene['feedback_pending'] = feedback_pending(project, scene['index'])
            for take in scene["takes"]:
                if take["status"] == "completed":
                    take["audio_url"] = f"/media/{project_id}/takes/{take['id']}/audio.wav"
                    from .motion_reference import take_reference_url
                    motion_url = take_reference_url(self.store, project_id, scene, take)
                    if motion_url:
                        take['motion_reference_url'] = motion_url
                    else:
                        take.pop('motion_reference_url', None)
                    if project.get('workspace') != 'audio':
                        take["video_url"] = f"/media/{project_id}/takes/{take['id']}/video.mp4"
                    if take.get('composite'):
                        take['generated_video_url'] = take['video_url']
                        take['video_url'] = f"/media/{project_id}/takes/{take['id']}/composite.mp4"
                    if isinstance(take.get("review"), dict) and take["review"].get("status") == "ready":
                        version = str(take["review"].get("output_sha256", ""))[:16]
                        take["review_url"] = f"/media/{project_id}/takes/{take['id']}/review.mp4?v={version}"
        return project

    def status(self, *, fresh_renderer=True):
        renderer = self.engine.status(fresh_renderer)
        from .rife import capability
        fields=('id','project_id','kind','status','message','progress','stage','step','steps',
                'node_title','node_id','progress_scope','download_vae','created_at','updated_at','owned',
                'sample_recovery_available','engine_ready','result_take_id','analysis_path','analysis','postprocess_operation','submitted','engine_prompt_completed','scene_index','clip_chat','clip_prepare','clip_replacement','save_warning',
                'writer_waiting','writer_started_at','writer_timeout_seconds','writer_progress','writer_stage','writer_attempt','writer_review_changed','progress_updated_at',
                'submit_started_at','cancel_requested_at','engine_error','error_details','warnings','memory_release','intent_review','preview','preview_retake','preview_requested','take_id')
        writer_progress=self.settings.local_writer.status().get('progress')
        with self.store.lock:
            recent=sorted(self.jobs.values(),key=lambda j:j.get('updated_at',j.get('created_at','')),reverse=True)
            summaries=[]
            titles = {}
            for job in recent:
                from .job_attempt_errors import public_snapshot
                snapshot_fields = (*fields, 'prompt_id', 'engine_error_at', 'previous_attempt_errors')
                shown = public_snapshot({k: job[k] for k in snapshot_fields if k in job})
                row={k:shown[k] for k in fields if k in shown and k!='clip_replacement'}
                if isinstance(row.get('preview_retake'), dict):
                    from .render_preview import public_retake
                    row['preview_retake'] = public_retake(row['preview_retake'])
                if 'previous_attempt_errors' in shown:
                    row['previous_attempt_errors'] = shown['previous_attempt_errors']
                row['sample_recovery_available'] = self.sample_recovery_available(job)
                if job.get('writer_waiting') and writer_progress and writer_progress.get('job_id')==job['id']:
                    row['writer_progress']=writer_progress
                try:project=self.store.get(job['project_id'])
                except StudioError:continue
                if project.get('trashed_at') and job['status'] not in ACTIVE:continue
                row.update(project_title=project.get('title','Проект'),workspace=project.get('workspace','video'))
                titles[job['project_id']] = row['project_title']
                take = next((t for s in project.get('scenes', []) for t in s.get('takes', []) if t['id'] == job.get('take_id')), None)
                profile = (take or {}).get('config', {}).get('render_spec', {}).get('generation_profile', {})
                if profile and job.get('kind') == 'render':
                    row['generation'] = {k: copy.deepcopy(profile[k]) for k in ('model', 'steps', 'lora', 'lora_strength', 'extra_lora', 'extra_loras') if k in profile}
                from .job_features import features
                row['features'] = features(job, take)
                if take:
                    from .generation_label import describe
                    row['generation_mode'] = describe(take.get('config',{}))
                    if (job.get('kind')=='render' and job.get('status')=='completed' and
                            len(project.get('scenes',[]))==1 and project.get('workspace') not in ('audio','clip_edit')):
                        from .single_film import add_single_films, available_single_film
                        add_single_films(project,self.store.project_dir(project['id']))
                        row['single_film']=available_single_film(project,self.store.project_dir(project['id']),take.get('id'))
                summaries.append(row)
                if len(summaries)>=8:break
            from .render_preview import public_job
            active_jobs = [public_job(j) for j in self.jobs.values() if j["status"] in ACTIVE]
            for active in active_jobs:
                if active.get('preview'):
                    pid = active['project_id']
                    if pid not in titles:
                        try:
                            titles[pid] = self.store.get(pid).get('title', 'Проект')
                        except StudioError:
                            titles[pid] = 'Проект'
                    active['project_title'] = titles[pid]
        from .build_metadata import metadata
        version, build = metadata(self.store.root)
        def download_status(manager):
            return manager.status() if manager is not None else {'status':'idle'}
        writer = getattr(self.settings, 'local_writer', None)
        downloads = {'models':download_status(getattr(self, 'model_downloads', None)),
                     'writer':download_status(getattr(writer, 'downloads', None)),
                     'lora':download_status(getattr(self, 'lora_downloads', None))}
        return {"online": True, "version": version, "build_version": build.get('version'), "update_error": build.get('update_error'), "refmod_project_scope": True, "rife": capability(self.store.root, self.settings.get()), "bundled_runtime": (self.store.root / "bundle-manifest.json").is_file(), "root_hash": hashlib.sha256(str(self.store.root).lower().encode("utf-8")).hexdigest(), "engine_online": renderer["status"] == "ready", "message": renderer["message"],
                "process_id": os.getpid(), "process_instance": PROCESS_INSTANCE, "desktop_mode": getattr(self, 'desktop_mode', False), "agent_mode": getattr(self, 'agent_mode', False),
                "renderer": renderer, "storage_label": "Минимакс студия", "recent_jobs":summaries, "startup_warnings": getattr(self, 'startup_warnings', []), 'downloads':downloads,
                "jobs": active_jobs}

    def checked(self, project_id, payload):
        project = self.store.get(project_id)
        if project["revision"] != payload.get("revision"):
            from .storage import revision_error
            raise revision_error(project, payload.get('revision'))
        active = getattr(self, 'jobs', {}).get(project.get('active_job_id'), {})
        if active and active.get('status') not in ACTIVE:
            project['active_job_id'] = None
        return project

    def approve(self, project_id, payload):
        with self.store.lock:
            project = self.checked(project_id, payload)
            missing = [] if project["plan"].strip() else ["plan"]
            missing.extend(f"scenes[{i}].description" for i, scene in enumerate(project["scenes"])
                           if not scene["description"].strip())
            if missing:
                raise StudioError("Заполните недостающие поля сценария: " + ", ".join(missing),
                                  code='plan_incomplete', missing=missing, current_revision=project['revision'],
                                  project_id=project_id, next_action={'tool': 'studio_catalog',
                                  'arguments': {'topic': 'action', 'name': 'update'}})
            project["plan_approved"] = True
            project.pop('pending_extension', None)
            project["status"] = "scenes"
            self.store.save(project, "approve_plan")
            return self.project(project_id)

    def launch(self, project, kind, worker, index=None, extra=None):
        with self.store.lock:
            return self._launch_locked(project, kind, worker, index, extra)

    def _launch_locked(self, project, kind, worker, index=None, extra=None):
        if self.cache_timer and uses_gpu({'kind':kind,**(extra or {})}):
            self.cache_timer.cancel()
        if self.closing.is_set():
            raise StudioError('Studio завершает работу.', 409)
        if getattr(self, 'cleanup_pending', False):
            raise StudioError('Назначена очистка данных. Закройте Studio и запустите её снова.', 409)
        from .director_context import current
        parent = current.get()
        job_id = uid()
        job = {"id": job_id, "project_id": project["id"], "scene_index": index, "kind": kind, "status": "queued", "owned": True,
               "progress": None, "message": "Задание подготовлено", "created_at": now(), **(extra or {})}
        if kind == 'render' and job.get('preview_token'):
            job['preview_project_status_before'] = project['status']
            job['preview_scene_status_before'] = project['scenes'][index]['status']
        from .author_context import external_author, prepared_id, request_id
        if request_id.get():job['agent_request_id']=request_id.get()
        if self.agent_mode or external_author.get():
            job['external_author'] = True
        if prepared_id.get():
            job['prepared_id'] = prepared_id.get()
        if parent:
            job['director_parent'] = parent
        if job.get('long_motion_asset'):
            project['long_motion_runs'][job['long_motion_asset']]['job_id'] = job_id
        self.jobs[job_id] = job
        self.cancel_events[job_id] = threading.Event()
        if not job.get("motion_direction"):
            project["active_job_id"] = job_id
            project["status"] = {"plan": "planning", "prompt": "planning", "rewrite": "planning", "render": "rendering",
                                 "review": "reviewing", "export": "exporting", "publish": "exporting", "prepare": "planning", "director": "planning", "continuous_video": "planning", 'sweep': 'rendering', 'long_motion': 'rendering'}[kind]
        if index is not None:
            scene_status = ("accepted" if kind == "review" and job.get("scene_was_accepted") else
                            "reviewing" if kind == "review" else
                            "rendering" if kind == "render" else "prompting")
            project["scenes"][index].update(status=scene_status, job_id=job_id)
        self.persist_job(job)
        if not job.get("motion_direction"):
            self.store.save(project, kind + "_queued")
        if job.get('preview_token'):
            job['preview_revision'] = project['revision']
            self.persist_job(job)
        if job.get('prepared_id'):
            job['prepared_revision'] = project['revision']
            self.persist_job(job)
        # Capture the selected writer for this job in memory only; queued and
        # multi-stage work must not switch recipients midway through a request.
        writer_settings = self.settings.get() if hasattr(self, 'settings') else {}
        thread = threading.Thread(target=self.run_worker, args=(job_id, worker, writer_settings), daemon=True, name="studio-" + kind)
        if not hasattr(self, 'workers'):self.workers = {}
        self.workers[job_id] = thread
        thread.start()
        return {"job_id": job_id, 'project_id': project['id'], 'revision': project['revision'],
                'status': 'queued', 'events_url': '/api/events?job_id=' + job_id,
                'writer_policy': ('director_scoped' if kind in ('director', 'continuous_video') and job.get('director_authorized') is True
                                  else 'external_only' if job.get('external_author') else 'explicit')}

    def run_worker(self, job_id, worker, writer_settings=None):
        from .llm import writer_config
        with writer_config(writer_settings if writer_settings is not None else self.settings.get() if hasattr(self, 'settings') else {}):
            return self._run_worker(job_id, worker)

    def _run_worker(self, job_id, worker):
        try:
            if not hasattr(self, 'workers'):self.workers = {}
            self.workers[job_id] = threading.current_thread()
            from .job_queue import wait_turn
            while True:
                wait_turn(self, self.jobs[job_id])
                with self.store.lock:
                    if self.cancel_events[job_id].is_set() or self.closing.is_set():
                        self.finish(self.jobs[job_id], 'cancelled', 'Задание отменено.')
                        return
                    if self.jobs[job_id]['status'] not in ACTIVE:
                        return
                    job = self.jobs[job_id]
                    privileged = job.get('command') in ('gpu_settings', 'engine_unload', 'engine_stop')
                    if not privileged and uses_gpu(job) and getattr(self, 'force_stop_token', None) is not None:
                        continue
                    job.update(status="running", message="Выполняется…")
                    self.persist_job(job)
                    break
            worker(self.jobs[job_id])
        except Exception as exc:
            error = str(exc) if isinstance(exc, StudioError) else "Внутренняя ошибка задания. Диагностика сохранена в runtime/logs."
            if not isinstance(exc, StudioError):
                import traceback
                path = self.store.root / "runtime" / "logs" / ("job-" + job_id + ".log")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(traceback.format_exc(), encoding="utf-8")
            with self.store.lock:
                job = self.jobs[job_id]
                if isinstance(exc, StudioError) and exc.details:
                    job['error_details'] = exc.details
                if job["status"] in ACTIVE:
                    was_cancelled = self.cancel_events.get(job_id, threading.Event()).is_set()
                    self.finish(job, "cancelled" if was_cancelled else "failed", error)
        finally:
            try:
                self.release_idle_render_cache(job_id)
            finally:
                job = self.jobs[job_id]
                if job['status'] in ACTIVE:
                    job.update(status='interrupted', message='Исполнитель завершился. Задание освобождено.')
                if isinstance(job.get('preview_retake'), dict):
                    from .render_preview import public_job
                    self.events.publish(public_job(job))
                else:
                    self.events.publish(job)

    def release_idle_render_cache(self, job_id, *, finalizing=False):
        """Release only our idle renderer; never interrupt another GPU job."""
        with self.store.lock:
            job = self.jobs.get(job_id, {})
            if job.get('sweep_id') and self.jobs.get(job['sweep_id'], {}).get('status') in ACTIVE:
                job['memory_release'] = {'status': 'retained', 'message': 'Пакетный тест сохраняет базовые модели; ComfyUI освобождает память по необходимости.'}
                self.persist_job(job)
                return
            if (not uses_gpu(job) or job.get('engine_command') or (job.get('kind') == 'render' and not job.get('prompt_id'))
                    or (job.get('status') in ACTIVE and not (finalizing and job.get('engine_prompt_completed')))
                    or job.get('memory_release', {}).get('status') == 'unloaded' or self.closing.is_set()
                    or any(other.get('status') == 'interrupted' and other.get('submitted') and not other.get('engine_prompt_completed')
                           or other.get('id') != job_id and other.get('status') in ACTIVE and uses_gpu(other)
                           for other in self.jobs.values())):
                return
            if self.cache_timer:self.cache_timer.cancel()
            job['memory_release'] = {'status':'retained','seconds':300,'message':'Веса остаются в памяти 5 минут для быстрой перегенерации.'}
            self.cache_timer=threading.Timer(300,self.expire_render_cache,args=(job_id,))
            self.cache_timer.daemon=True
            self.cache_timer.start()
            self.persist_job(job)

    def expire_render_cache(self, job_id):
        with self.store.lock:
            if self.closing.is_set() or any(j['status'] in ACTIVE and uses_gpu(j) for j in self.jobs.values()):return
            job=self.jobs[job_id]
            try:job['memory_release']=self.engine.unload_models()
            except StudioError as exc:job['memory_release']={'status':'unconfirmed','message':str(exc)}
            self.cached_render=None
            self.persist_job(job)

    def finish(self, job, status, message):
        with self.store.lock:
            if job.get('force_stopped') and status != 'cancelled':
                return
            if status == 'completed':
                from .job_attempt_errors import archive
                archive(job, 'completed')
                job.update(phase='completed', stage='Завершено', node_id=None, node_title=None, step=None, steps=None)
            preview_cancelled = (status == 'cancelled' and job.get('preview_cancel_requested') is True
                                 and job.get('preview', {}).get('state') != 'approved')
            if preview_cancelled and job.get('preview', {}).get('expired'):
                message = 'После 10 минут без связи с окном превью расчёт остановлен, видеокарта освобождена. Запустите превью заново.'
            preserve_take = job.get("kind") == "review" or job.get("preserve_completed_take") is True
            if status == 'completed' and job.get('face_notice'):
                message = job['face_notice'] + ' ' + message
            if status == 'completed' and job.get('save_warning'):
                message = job['save_warning']
            if job.get('preview_token'):
                from .render_preview import cleanup
                cleanup(self, job)
            job.update(status=status, message=message, progress=1 if status == "completed" else None)
            self.persist_job(job)
            delivered_preview_cancelled = (status == 'cancelled' and job.get('preview_cancel_requested') is True
                                           and (job.get('preview_was_ready') is True or job.get('preview', {}).get('step') is not None))
            if job.get('preview_retake_parent') and status != 'completed' and not delivered_preview_cancelled:
                from .render_preview import retake_failed
                retake_failed(self, job['preview_retake_parent'], message, child_id=job['id'],
                              retryable=job['kind'] == 'rewrite' and status == 'failed')
            project = self.store.get(job["project_id"])
            if job.get("kind") == "continuous_video" and isinstance(project.get("continuous_video"), dict):
                state = project["continuous_video"]
                if state.get("job_id") == job["id"]:
                    state["status"] = "interrupted" if status in ("cancelled", "interrupted") else status
            if job.get('long_motion_asset'):
                run = project.get('long_motion_runs', {}).get(job['long_motion_asset'], {})
                if run.get('run_id') == job.get('long_motion_run'):
                    run.update(status=status, message=message)
                    if status == 'completed' and project.get('active_job_id') == job['id']:
                        project['status'] = 'completed'
            if status == 'completed' and (job.get('rtx_result') or job.get('seam_result')):
                from .results_gallery import sync_job_if_enabled
                sync_job_if_enabled(self.store, project, job)
            owns_project = project.get("active_job_id") == job["id"]
            deferred_reply = job.get('preview_retake_parent') and job.get('kind') == 'rewrite' and 'writer_result' in job
            if deferred_reply and owns_project and project.get('status') == 'planning':
                project['status'] = 'scenes'
            if project.get("active_job_id") == job["id"]:
                parent = self.jobs.get(job.get('director_parent'), {})
                project["active_job_id"] = parent['id'] if parent.get('status') in ACTIVE and parent.get('project_id') == project['id'] else None
            if status != "completed" and owns_project:
                project["status"] = (job.get('preview_project_status_before', 'scenes') if preview_cancelled else
                                     job.get("project_status_before", "review") if preserve_take
                                     else ("interrupted" if status in ("cancelled", "interrupted") else "error"))
            if job.get('kind') == 'publish' and owns_project:
                project['status'] = job['project_status_before']
            if job.get('extension') and status != 'completed' and owns_project:
                project['status'] = job['project_status_before']
            index = job.get("scene_index")
            if index is not None:
                scene = project["scenes"][index]
                owns_scene=scene.get('job_id')==job['id']
                if deferred_reply and owns_scene and scene.get('status') == 'prompting':
                    scene['status'] = 'accepted' if scene.get('accepted_take_id') else 'draft'
                if owns_scene:scene["job_id"] = None
                if status != "completed":
                    if owns_scene:scene["status"] = (job.get('preview_scene_status_before', 'draft') if preview_cancelled else
                                       "accepted" if preserve_take and job.get("scene_was_accepted") else
                                       "review" if preserve_take else ("interrupted" if status in ("cancelled", "interrupted") else "error"))
                    for take in scene["takes"]:
                        if take["id"] == job.get("take_id") and not preserve_take:
                            take.update(status=status, error=message)
                        elif take["id"] == job.get("take_id") and preserve_take:
                            take["review_error"] = message
            if not job.get("motion_direction"):
                self.store.save(project, "job_" + status)
            details = job.get('error_details')
            alternative = details.get('alternative') if isinstance(details, dict) else None
            if isinstance(alternative, dict):
                alternative['revision'] = project['revision']
            if getattr(self, 'completion_events', None) is None:
                from .completion_events import CompletionEvents
                self.completion_events = CompletionEvents(self)
            try:
                self.completion_events.publish(job)
            except OSError as exc:
                job.setdefault('warnings', []).append('Не удалось записать уведомление: ' + str(exc))
            self.persist_job(job)
            if (owns_project and job.get('prepared_id') and status in ('failed', 'cancelled')
                    and not job.get('submit_started_at') and not job.get('submitted')):
                # While this job owns the busy project, its worker may prepare
                # resolution/options. Bind retry before releasing Store.lock;
                # subsequent user edits must still conflict with this revision.
                job['prepared_revision'] = project['revision']
                self.persist_job(job)

    def plan(self, project_id, payload):
        from .render_preview import validate
        validate(payload)
        with self.store.lock:
            project = self.checked(project_id, payload)
            if any(scene.get('accepted_take_id') or any(take.get('status') not in ('failed', 'cancelled', 'interrupted') for take in scene['takes']) for scene in project['scenes']):
                raise StudioError("Полная перезапись сценария после съёмки запрещена. Правьте сцены вручную или создайте новый проект.")
            if not project["idea"].strip():
                raise StudioError("Напишите идею фильма.")
            auto_render = payload.get('auto_render') is True
            if auto_render and project['scene_count'] != 1:
                raise StudioError('Создать видео сразу можно для одной сцены.')
            return self.launch(project, "plan", self.plan_worker, extra={'auto_render': auto_render, 'preview_requested': payload.get('preview') is True})

    def fresh_plan(self, project_id, payload):
        from .render_preview import validate
        validate(payload)
        import shutil
        import json
        with self.store.lock:
            source = self.checked(project_id, payload)
            index = payload.get('scene_index', 0)
            if type(index) is not int or not 0 <= index < len(source['scenes']):
                raise StudioError('Сцена не найдена.', 404)
            old_scene = source['scenes'][index]
            feedback = payload.get('feedback', old_scene.get('continuity_guide') or old_scene.get('feedback', ''))
            if not isinstance(feedback, str) or len(feedback) > 20000:
                raise StudioError('Замечание должно быть текстом до 20000 символов.')
            take_id = payload.get('take_id')
            take = next((t for t in old_scene['takes'] if t['id'] == take_id and t.get('status') == 'completed'), None) if take_id else None
            if take_id and not take:
                raise StudioError('Выберите готовый дубль, к которому относится замечание.', 409)
            idea = payload.get("idea", source["idea"])
            if not isinstance(idea, str) or not idea.strip():
                raise StudioError("Напишите исходную идею фильма.")
            values = {k: copy.deepcopy(source[k]) for k in ("scene_count", "scene_duration", "duration_mode", "total_duration", "aspect_ratio", "resolution_mp") if k in source}
            for key in ('scene_count', 'duration_mode', 'total_duration', 'aspect_ratio', 'resolution_mp', 'steps', 'generation', 'face_refine'):
                if key in payload: values[key] = copy.deepcopy(payload[key])
            if 'duration' in payload: values['scene_duration'] = payload['duration']
            auto_render = payload.get('auto_render') is True
            if auto_render and values.get('scene_count', 1) != 1:
                raise StudioError('Создать видео сразу можно для одной сцены.')
            values.update(title='', idea=idea)
            fresh = self.store.create(values)
            old_dir = self.store.project_dir(project_id) / "assets"
            if old_dir.exists():
                shutil.copytree(old_dir, self.store.project_dir(fresh["id"]) / "assets", dirs_exist_ok=True)
            def remap(value):
                return json.loads(json.dumps(value, ensure_ascii=False).replace("/media/" + project_id + "/", "/media/" + fresh["id"] + "/"))
            fresh["references"] = remap(source.get("references", []))
            fresh['reference_workspace'] = source.get('reference_workspace', bool(source.get('references')))
            # Keys contain both image content and writer identity; lookups recheck
            # them in the new project. Copy only valid observation records, never
            # request history or other diagnostics.
            from .storage import atomic_json, read_json
            cache = self.store.project_dir(project_id) / 'diagnostics' / 'visual-cache'
            target = self.store.project_dir(fresh['id']) / 'diagnostics' / 'visual-cache'
            if cache.is_dir():
                for entry in cache.iterdir():
                    if not entry.is_symlink() and entry.is_file() and re.fullmatch(r'[0-9a-f]{64}\.json', entry.name):
                        try:
                            value = read_json(entry, {})
                        except (ValueError, OSError):
                            continue
                        if isinstance(value, dict) and isinstance(value.get('description'), str) and value['description'].strip():
                            atomic_json(target / entry.name, {'description': value['description']})
            if source.get('refmod_cast'):
                fresh['refmod_cast'] = copy.deepcopy(source['refmod_cast'])
            roles = re.search(r"\[Роли файлов Studio\].*?\[/Роли файлов Studio\]", source.get("notes", ""), re.S)
            fresh["notes"] = "\n" + roles.group(0) if roles else ""
            for old, new in zip(source["scenes"], fresh["scenes"]):
                for key in ("generation_mode", "keyframe_model", "media", "quality", "steps", "generation", "attention", "seed", "seed_mode", "face_refine", "refmods", "continuity", "context_frames"):
                    if key in old:
                        new[key] = remap(old[key])
                for key in ('steps', 'generation', 'face_refine', 'seed', 'seed_mode'):
                    if key in payload: new[key] = copy.deepcopy(payload[key])
            target = fresh['scenes'][min(index, len(fresh['scenes']) - 1)]
            target['continuity_guide'] = target['feedback'] = feedback
            target['feedback_history'] = copy.deepcopy(old_scene.get('feedback_history', []))
            if feedback != (old_scene.get('continuity_guide') or old_scene.get('feedback', '')):
                target['feedback_history'].append({'id':uid(), 'text':feedback, 'created_at':now(),
                    'take_id':take_id, 'kind':'instruction'})
            target['feedback_pending'] = bool(feedback.strip())
            previous_prompt = (take or {}).get('prompt') or old_scene.get('prompt', '')
            if take:
                snapshot = read_json(self.store.project_dir(project_id) / 'takes' / take_id / 'request.json', {})
                previous_prompt = snapshot.get('scene', {}).get('prompt') or previous_prompt
            if feedback.strip() and previous_prompt:
                fresh['reviewed_take'] = {'id': take_id, 'scene_index': index, 'prompt': previous_prompt,
                    'role': 'Previous prompt supplied as the baseline for the latest user correction; the prior project and take remain unchanged.'}
            self.store.save(fresh, "fresh_start")
            result = self.launch(fresh, "plan", self.plan_worker, extra={'auto_render': auto_render, 'preview_requested': payload.get('preview') is True})
            return {"project_id": fresh["id"], **result}

    def writer_call(self, job, message, action):
        from .director_context import writer_authorized
        parent = self.jobs.get(job.get('director_parent')) if job.get('director_parent') else job
        delegated = bool(parent and parent.get('kind') in ('director', 'continuous_video') and parent.get('director_authorized') is True
                         and parent.get('project_id') == job.get('project_id') and parent.get('status') == 'running'
                         and (parent is job or job.get('director_parent') == parent.get('id')))
        if (self.agent_mode or job.get('external_author')) and not delegated:
            raise StudioError('Внешний агент пишет промпт сам. Встроенный сценарист отключён для этого задания; передайте готовый prompt через update или edit_prompt.',
                              409, code='external_author_required', job_id=job.get('id'))
        if not delegated:
            self.settings.local_writer.automatic_paused_by_agent = False  # Explicit manual writer job.
        from .llm import writer_timeout, writer_stages, current_writer_settings
        settings = current_writer_settings(self.settings)
        job.update(writer_waiting=True, writer_started_at=now(), message=message,
                   writer_timeout_seconds=writer_timeout(settings))
        self.persist_job(job)
        def report(stage, **details):
            names = {
                'screenplay': ('Сценарист пишет сценарий', 'Доработка сценария: исправляем некорректный ответ'),
                'screenplay_review': ('Редакторская проверка сценария и доработка при необходимости', 'Доработка сценария: исправляем ответ редакторской проверки'),
                'h3_prompt': ('Сценарист готовит H3-промпт', 'Доработка H3-промпта: исправляем некорректный ответ'),
                'h3_prompt_review': ('Проверка H3-промпта и точечная доработка при необходимости', 'Доработка ответа проверки H3-промпта'),
                'director_restage': ('Сценарист пересматривает постановку сцены', 'Уточнение новой постановки'),
                'director_scope': ('Сценарист распределяет требования по сценам', 'Уточнение требований сцены'),
                'extension': ('Сценарист готовит продолжение', 'Доработка продолжения: исправляем некорректный ответ'),
                'video_edit': ('Сценарист готовит правку видео', 'Доработка описания правки видео'),
                'clip_dialog': ('Сценарист обрабатывает запрос', 'Доработка ответа сценариста'),
            }
            with self.store.lock:
                if job.get('status') == 'cancelling':
                    return
                if stage == 'screenplay_review_done':
                    job['writer_review_changed'] = bool(details.get('changed'))
                    job['message'] = ('Редакторская проверка завершена: сценарий доработан' if job['writer_review_changed']
                                      else 'Редакторская проверка завершена: правки не понадобились')
                elif stage == 'reference_image':
                    job['message'] = f"Сценарист изучает изображение {details['index']} из {details['total']}"
                elif stage in names:
                    attempt = int(details.get('attempt', 0))
                    job.update(message=names[stage][bool(attempt)], writer_attempt=attempt)
                else:
                    return
                job['writer_stage'] = stage
                self.persist_job(job)
        try:
            token = writer_authorized.set(delegated)
            try:
                with writer_stages(report):
                    if settings['provider']=='builtin':
                        with self.settings.local_writer.track(job['id']):return action()
                    return action()
            finally:
                writer_authorized.reset(token)
        finally:
            progress=self.settings.local_writer.status().get('progress') if settings['provider']=='builtin' else None
            if progress and progress.get('job_id')==job['id']:job['writer_progress']=progress
            job['writer_waiting'] = False
            self.persist_job(job)

    def writer_inputs(self, project):
        return ({key: project.get(key) for key in ('idea','plan','story_bible','duration','aspect_ratio','references','notes')},
                [{key: scene.get(key) for key in ('id','title','description','prompt','control_card','duration','continuity','context_frames','generation_mode','media','continuity_guide','accepted_take_id')}
                 for scene in project['scenes']])

    def keep_newer_writer_inputs(self, job, inputs, result):
        current = self.store.get(job['project_id'])
        if inputs == self.writer_inputs(current):
            return False
        job['writer_result'] = result
        self.finish(job, 'completed', 'Ответ сценариста сохранён в журнале задания. Более новые правки пользователя оставлены в проекте.')
        return True

    def plan_worker(self, job):
        project = self.store.get(job["project_id"])
        inputs = copy.deepcopy(self.writer_inputs(project))
        proposed = self.writer_call(job, 'Сценарист пишет сценарий', lambda: self.planner.screenplay(project, cancelled=self.cancel_events[job["id"]].is_set))
        with self.store.lock:
            if self.cancel_events[job["id"]].is_set():
                self.finish(job, "cancelled", "Ответ сценариста не применён; HTTP-запрос мог уже быть обработан провайдером.")
                return
            if self.keep_newer_writer_inputs(job, inputs, proposed):return
            project = self.store.get(job["project_id"])
            from .storage import idea_title
            proposed_title = str(proposed.get('title') or '').strip()
            if not proposed_title or re.fullmatch(r'нов(ый|ое) (проект|фильм)(?:\s*[·(].*)?', proposed_title, re.I):
                proposed_title = idea_title(project['idea'])
            proposed['title'] = (self.store.unique_title(proposed_title, project['id'])
                                 if project.get('auto_title', True) else project['title'])
            # Capture the writer's actual input, independently of later edits.
            for replacement in proposed['scenes']:
                replacement['user_request'] = {'text': project['idea'], 'kind': 'screenplay', 'job_id': job['id']}
            # Keep unsuccessful attempts discoverable after replacing scene cards.
            for old, replacement in zip(project['scenes'], proposed['scenes']):
                replacement['takes'] = copy.deepcopy(old['takes'])
            project.update(proposed)
            project["plan"] = "\n\n".join(f"{i+1}. {scene['title']}\n{scene['description']}" for i, scene in enumerate(project["scenes"]))
            if job.get('director_parent'):
                project['_plan_author'] = 'director'
                project['_director_original_scenes'] = [{'id':scene['id'], 'title':scene.get('title',''),
                    'description':scene.get('description','')} for scene in project['scenes']]
                for scene in project['scenes']:
                    scene['_staging_authors'] = {'description':'director','control_card':'director'}
            project.update(plan_approved=False, status="plan")
            self.store.save(project, "plan_ready")
            reviewed = (' Редакторская проверка внесла правки.' if job.get('writer_review_changed') else
                        ' Редакторская проверка не потребовала правок.' if job.get('writer_review_changed') is False else '')
            self.finish(job, "completed", "Сценарий готов." + reviewed + " Проверьте и утвердите его; H3-промпт первой сцены готовится следующим этапом.")
            if job.get('auto_render'):
                self.continue_requested_video(job, 0)

    def continue_requested_video(self, job, index):
        """An explicit one-video action survives navigation but never starts a successor."""
        with self.store.lock:
            if self.closing.is_set() or self.cancel_events[job['id']].is_set():
                return
            try:
                current = self.store.get(job['project_id'])
                self.approve(current['id'], {'revision': current['revision']})
                current = self.store.get(current['id'])
                self.prepare_prompt(current['id'], index, {'revision': current['revision'], 'preview': job.get('preview_requested') is True}, auto_render=True)
            except StudioError as exc:
                current = self.store.get(job['project_id'])
                current['notice'] = 'Сценарий сохранён. Видео не запущено: ' + str(exc)
                self.store.save(current, 'video_start_deferred')

    def prepare_prompt(self, project_id, index, payload, auto_render=False):
        from .render_preview import validate
        validate(payload)
        with self.store.lock:
            project = self.checked(project_id, payload)
            project['plan_approved'] = True
            if not 0 <= index < len(project["scenes"]):
                raise StudioError("Сцена не найдена.", 404)
            feedback = payload.get('feedback')
            take_id = payload.get('take_id')
            if take_id and not any(t['id'] == take_id and t.get('status') == 'completed' for t in project['scenes'][index]['takes']):
                raise StudioError('Выберите готовый дубль, к которому относится замечание.', 409)
            if feedback is not None:
                if not isinstance(feedback, str) or len(feedback) > 20000:
                    raise StudioError('Замечание должно быть текстом до 20000 символов.')
                project = self.store.update(project_id, {'revision': project['revision'],
                    'scenes': [{'index': index, 'continuity_guide': feedback}]})
            return self.launch(project, "prompt", self.prompt_worker, index, {"auto_render": bool(auto_render), 'preview_requested': payload.get('preview') is True, 'reviewed_take_id': take_id, 'reuse_seed': payload.get('reuse_seed') is True})

    @staticmethod
    def feedback_problem(result, feedback, previous_prompt):
        if not feedback or not feedback.strip():
            return None
        review = result.get('intent_review') or {}
        if review.get('status') == 'conflict':
            return review.get('message') or 'Смысловая проверка обнаружила противоречие. Проверьте промпт.'
        if review.get('status') == 'unavailable':
            return review.get('message') or 'Смысловая проверка замечания не завершилась. Проверьте промпт.'
        if result.get('feedback_assessment') == 'not_applied':
            return 'Проверка сообщает, что замечание не применено. Проверьте промпт.'
        if result.get('feedback_assessment') == 'uncertain':
            return 'Проверка не уверена, что замечание применено. Проверьте промпт.'
        normalize = lambda value: ' '.join((value or '').split())
        if previous_prompt and normalize(result.get('prompt')) == normalize(previous_prompt):
            return 'Сценарист вернул прежний промпт без изменений.'
        return None

    @staticmethod
    def unchanged_feedback_prompt(result, feedback, previous_prompt):
        return bool(feedback and feedback.strip() and previous_prompt and
                    (result.get('prompt') or '').strip() == previous_prompt.strip())

    @staticmethod
    def record_intent_review(job, result):
        if result.get('scene_context_fallback'):
            message = 'Промпт прошёл проверку H3, но сценарист не заполнил все поля карточки; сохранены доступные прежние сведения. Проверьте сцену.'
            warnings = job.setdefault('warnings', [])
            if message not in warnings:
                warnings.append(message)
        review = result.get('intent_review')
        if not isinstance(review, dict):
            return
        job['intent_review'] = copy.deepcopy(review)
        if review.get('status') != 'completed':
            message = review.get('message')
            if not isinstance(message, str) or not message.strip():
                message = 'Смысловая сверка промпта не завершена. Проверьте пожелания пользователя.'
            warnings = job.setdefault('warnings', [])
            if message not in warnings:
                warnings.append(message)

    def prompt_worker(self, job):
        project = self.store.get(job["project_id"])
        inputs = copy.deepcopy(self.writer_inputs(project))
        scene = project['scenes'][job['scene_index']]
        feedback = (scene.get('continuity_guide') or scene.get('feedback', '')) if feedback_pending(project, job['scene_index']) else ''
        take = next((t for t in scene['takes'] if t['id'] == job.get('reviewed_take_id')), None)
        if take:
            snapshot = read_json(self.store.project_dir(project['id']) / 'takes' / take['id'] / 'request.json', {})
            project['reviewed_take'] = {'id': take['id'], 'scene_index': job['scene_index'],
                'prompt': snapshot.get('scene', {}).get('prompt') or take.get('prompt', ''),
                'role': 'The user is correcting this take. Apply the latest feedback to its prompt and preserve unrelated details.'}
        elif scene.get('prompt'):
            project.pop('reviewed_take', None)
        previous = (project.get('reviewed_take') or {}).get('prompt') or scene.get('prompt', '')
        result = self.writer_call(job, 'Сценарист готовит описание сцены', lambda: self.planner.prompt(project, job["scene_index"], feedback=feedback, cancelled=self.cancel_events[job["id"]].is_set))
        problem = self.feedback_problem(result, feedback, previous)
        unchanged = self.unchanged_feedback_prompt(result, feedback, previous)
        with self.store.lock:
            if self.cancel_events[job["id"]].is_set():
                self.finish(job, "cancelled", "H3-промпт не применён.")
                return
            self.record_intent_review(job, result)
            if self.keep_newer_writer_inputs(job, inputs, result):return
            project = self.store.get(job["project_id"])
            if 'intent_review' not in result:
                project['scenes'][job['scene_index']].pop('intent_review', None)
            project["scenes"][job["scene_index"]].update(result)
            if job.get('director_parent'):
                authors = project['scenes'][job['scene_index']].setdefault('_staging_authors', {})
                for field in ('description', 'control_card'):
                    if field in result and not result.get('scene_context_fallback'):
                        authors[field] = 'director'
            if feedback:
                project['scenes'][job['scene_index']]['feedback_pending'] = bool(problem)
            bind_prompt(project, job["scene_index"], "writer")
            target = project["scenes"][job["scene_index"]]
            target["status"] = "accepted" if target.get("accepted_take_id") else "draft"
            project["status"] = "scenes"
            self.store.save(project, "prompt_ready")
            if problem:
                project['notice'] = problem + (' Новый промпт не получен: повторите исправление сценаристом или вручную запустите прежний.' if unchanged else
                    ' Видео запускается с доступным промптом; проверьте результат.' if job.get('auto_render') else ' Проверьте промпт и при необходимости уточните замечание.')
                self.store.save(project, 'feedback_review_needed')
            self.finish(job, "completed", "H3-промпт сцены готов.")
            if job.get("auto_render") and not unchanged and not self.cancel_events[job['id']].is_set() and not self.closing.is_set():
                try:
                    project = self.store.get(job["project_id"])
                    self.render(job["project_id"], job["scene_index"], {"revision": project["revision"], 'reuse_seed': job.get('reuse_seed') is True, 'preview': job.get('preview_requested') is True})
                except StudioError as exc:
                    with self.store.lock:
                        project = self.store.get(job["project_id"])
                        project["notice"] = "Промпт готов, но рендер не запущен: " + str(exc)
                        self.store.save(project, "prompt_render_deferred")

    def graph_with_alternative(self, project, index, take_id):
        try:
            return self.engine.graph(project, index, take_id)
        except StudioError as exc:
            self.raise_with_alternative(project, index, exc)

    def raise_with_alternative(self, project, index, exc):
        if exc.details.get('code') not in ('prompt_input_mismatch', 'source_vae_mismatch'):
            raise exc
        if exc.details.get('code') == 'source_vae_mismatch' and index:
            parent = project['scenes'][index - 1].get('accepted_take_id')
            if parent:
                from .take_recipe import parent_profile_snapshot, validate_parent_profile
                parent_ready = False
                try:
                    old = parent_profile_snapshot(self, project, index, parent)
                    _, config = self.engine.graph(old, index, 'alternative-preview')
                    validate_parent_profile(old, index, config)
                    preflight_source_artifacts(self.store, old, index, config['render_spec'])
                    parent_ready = True
                except (StudioError, OSError):
                    parent_ready = False
                if parent_ready:
                    raise StudioError(str(exc), exc.status, **{**exc.details, 'alternative': {
                        'action': 'render', 'project_id': project['id'], 'revision': project['revision'],
                        'scene_index': index, 'fallback_parent_take_id': parent,
                        'description': 'Запустить эту сцену с профилем предыдущей: моделью, энкодером, VAE и настройками генерации. Текущие промпт, референсы, длительность и настройки проекта сохранятся.'}}) from exc
        from .take_recipe import render_snapshot
        for candidate in reversed(project['scenes'][index]['takes']):
            if candidate.get('status') != 'completed':
                continue
            try:
                old = render_snapshot(self, project, index, candidate['id'])
                _, config = self.engine.graph(old, index, 'alternative-preview')
                preflight_source_artifacts(self.store, old, index, config['render_spec'])
            except (StudioError, OSError):
                continue
            raise StudioError(str(exc), exc.status, **{**exc.details, 'alternative': {
                'action': 'render', 'project_id': project['id'], 'revision': project['revision'],
                'scene_index': index, 'fallback_take_id': candidate['id'],
                'description': 'Запустить со старым промптом, референсами и настройками этого дубля; новые данные останутся в проекте.'}}) from exc
        raise exc

    def render(self, project_id, index, payload, *, preview_source=None):
        from .render_preview import validate
        validate(payload)
        from .h3_terms import require
        require(self.store.root)
        with self.store.lock:
            project = self.checked(project_id, payload)
            if not (payload.get('fallback_take_id') or payload.get('fallback_parent_take_id')):
                project['plan_approved']=True
            if not 0 <= index < len(project["scenes"]):
                raise StudioError("Сцена не найдена.", 404)
            scene = project["scenes"][index]
            incoming_generation = payload.get('generation')
            if (not (payload.get('fallback_take_id') or payload.get('fallback_parent_take_id'))
                    and isinstance(incoming_generation, dict) and incoming_generation.get('pipeline') == 'deno_7_1'
                    and (scene.get('generation') or {}).get('pipeline') != 'deno_7_1'):
                raise StudioError('Метод 7+1 сохранён только для существующих сцен; выберите стандартный метод.')
            fallback = payload.get('fallback_take_id')
            fallback_parent = payload.get('fallback_parent_take_id')
            if not (fallback or fallback_parent) and scene.get('generation_mode', 'standard') == 'standard':
                from .long_motion_worker import references, start
                if references(project, index):
                    if payload.get('preview') is True:
                        raise StudioError('Превью для длинного движения пока недоступно. Запустите обычную генерацию или отключите дорожку движения и повторите превью.', 409)
                    return start(self, project_id, dict(payload, scene_index=index))
            previous_prompt = scene["prompt"]
            if not (fallback or fallback_parent or payload.get('motion_boundary_asset_id')):
                for key in ("steps", "generation", "prompt", "seed", "seed_mode", "quality", "attention", "continuity", "context_frames", "continuity_guide", "face_refine"):
                    if key in payload:
                        scene[key] = payload[key]
                validate_scene(scene)
                if not scene["prompt"].strip():
                    raise StudioError("H3-промпт пуст.")
                if scene["prompt"] != previous_prompt:
                    bind_prompt(project, index, "manual")
                bind_prompt(project,index,'manual')
                from .seed_options import resolve_video_attempt
                resolve_video_attempt(scene, retake=payload.get('retake') is True,
                                      reuse_seed=payload.get('reuse_seed') is True)
            take_id = uid()
            if fallback:
                from .take_recipe import render_snapshot
                render_project = render_snapshot(self, project, index, fallback)
            elif fallback_parent:
                from .take_recipe import parent_profile_snapshot
                render_project = parent_profile_snapshot(self, project, index, fallback_parent)
            else:
                from .take_dependencies import with_historical_parent
                render_project = copy.deepcopy(with_historical_parent(project, index, payload.get('motion_target_take_id')))
            if preview_source is not None:
                render_project = copy.deepcopy(preview_source['render_snapshot'])
                render_project['scenes'][index]['prompt'] = scene['prompt']
                render_project['scenes'][index]['seed'] = scene['seed']
                render_project['scenes'][index]['seed_mode'] = scene.get('seed_mode', 'fixed')
            render_scene = render_project['scenes'][index]
            if fallback or fallback_parent:
                from .seed_options import resolve_saved_profile_seed
                resolve_saved_profile_seed(render_scene, scene, retake=payload.get('retake') is True,
                                           reuse_seed=payload.get('reuse_seed') is True, parent=bool(fallback_parent))
            if payload.get('motion_boundary_asset_id'):
                from .seed_options import resolve_video_attempt
                resolve_video_attempt(render_scene, retake=payload.get('retake') is True,
                                      reuse_seed=payload.get('reuse_seed') is True)
            if 'scene_duration_override' in payload:
                if fallback or fallback_parent:
                    raise StudioError('Для сохранённого дубля используйте его исходную длительность.')
                render_scene['duration'] = payload['scene_duration_override']
                validate_scene(render_scene)
            if payload.get('motion_boundary_asset_id'):
                from .motion.boundary_reference import snapshot as boundary_snapshot
                from .motion_workspace import _parent
                render_project = boundary_snapshot(render_project, index, payload['motion_boundary_asset_id'], self.store,
                                                   payload.get('motion_boundary_prompt') or render_scene.get('prompt', ''))
                render_scene = render_project['scenes'][index]
                if render_scene.get('motion_boundary_parent_take_id') != _parent(project, index, payload.get('motion_target_take_id')):
                    raise StudioError('Родитель изменился после подготовки кадра. Подготовьте его заново.', 409)
            if payload.get('motion_full_steps') is True:
                from .generation_options import motion_overrides
                render_scene.update(motion_overrides(render_scene))
            if index and render_scene.get('_replay_parent_take_id'):
                render_project['scenes'][index - 1]['accepted_take_id'] = render_scene['_replay_parent_take_id']
            if render_scene.get('_replay_edit'):
                render_project.update(copy.deepcopy(render_scene['_replay_edit']))
                geometry=render_scene.get('_replay_geometry', {})
                if (geometry.get('resolution_mp'),geometry.get('aspect_ratio')) != (project.get('resolution_mp'),project.get('aspect_ratio')):
                    from .resolution import dimensions
                    width,height=dimensions(project['aspect_ratio'],project.get('resolution_mp',.6))
                    render_project['_take_edit'].update(width=width,height=height)
            from .strict_motion_analysis import with_legacy_analysis
            render_project = with_legacy_analysis(self.store, render_project, index, allow_analyze=True)
            render_scene = render_project['scenes'][index]
            render_project['_auto_download_vae'] = True
            if payload.get('preview') is True:
                from .render_preview import generation_settings
                preview_settings = generation_settings(self, render_scene)
            graph, config = (self.engine.graph(render_project, index, take_id) if fallback or fallback_parent else
                             self.graph_with_alternative(render_project, index, take_id))
            preview_token = None
            if payload.get('preview') is True and ('204' in graph or (render_scene.get('generation') or {}).get('pipeline') == 'deno_7_1'):
                raise StudioError('Превью для метода 7+1 пока недоступно. Запустите обычную генерацию или выберите стандартный метод.', 409)
            if render_scene.get('motion_boundary_parent_take_id'):
                config['boundary_parent_take_id'] = render_scene['motion_boundary_parent_take_id']
            if fallback_parent:
                from .take_recipe import validate_parent_profile
                validate_parent_profile(render_project, index, config)
            if render_scene.get('_replay_edit'):
                from .take_edit import configure_graph
                configure_graph(graph, config, render_project)
            config["face_refine"] = render_scene.get("face_refine", False)
            config.setdefault('warnings', [])
            from .strict_motion import missing_observations
            spec = config.get('render_spec', {})
            for label in missing_observations(spec.get('input_contract', {}), spec.get('prompt', '')):
                config['warnings'].append(f'{label}: не удалось извлечь уверенные точки движения. Видео передано в H3, но подробная дорожка движения недоступна.')
            if payload.get('preview') is True:
                from .render_preview import prepare
                preview_token = prepare(self, graph, config)
            folder = self.store.project_dir(project_id) / "takes" / take_id
            atomic_json(folder / "workflow.json", graph)
            from .take_recipe import snapshot
            atomic_json(folder / "request.json", {"scene": render_scene, "config": config, "project_snapshot": snapshot(render_project)})
            scene["takes"].append({"id": take_id, "status": "queued", "quality": render_scene["quality"], "seed": render_scene["seed"],
                                   "attention": render_scene["attention"], "created_at": now(), "stale": False, "config": config, "prompt": render_scene["prompt"]})
            return self.launch(project, "render", self.prepare_render_worker, index,
                               {"take_id": take_id, "prompt_id": str(uuid.uuid4()), "submitted": False,
                                'generation_mode': __import__('studio.generation_label',fromlist=['describe']).describe(config),
                                'phase': 'engine_start', "warnings": config['warnings'],
                                **({'preview_token': preview_token, 'preview_settings': preview_settings,
                                    'preview': {'state': 'preparing', 'url': None, 'step': None, 'steps': None, 'method': None}} if preview_token else {}),
                                'render_snapshot': render_project})

    def ensure_engine(self, job):
        """Start once in the worker; keep reads and cancellation available."""
        cancel = self.cancel_events[job['id']]
        if cancel.is_set() or self.closing.is_set():
            from .media_inputs import MediaCancelled
            raise MediaCancelled()
        state = self.engine.status()
        if state['status'] != 'ready':
            job.update(stage='Запуск движка', phase='engine_start', progress_updated_at=now())
            self.persist_job(job)
            self.engine.start(cancelled=lambda: cancel.is_set() or self.closing.is_set())
        deadline = time.monotonic() + 180
        while True:
            cursor=self.events.sequence
            if cancel.is_set() or self.closing.is_set():
                from .media_inputs import MediaCancelled
                raise MediaCancelled()
            state = self.engine.status(True)
            if state['status']=='ready':break
            if state.get('compatibility') and state['status']=='starting':
                # Package download time is independent of the engine boot timeout.
                deadline = time.monotonic() + 180
                job.update(stage=state['message'])
            if state['status'] in ('error', 'configuration_changed') or time.monotonic() >= deadline:
                raise StudioError(state.get('message') or 'Движок не запустился за 180 секунд.', 409,
                                  code='engine_start_failed', renderer=state)
            # A child can announce its HTTP port before the bridge responds.
            # Recheck even when no further progress events arrive.
            self.events.read(cursor,timeout=min(1, max(0,deadline-time.monotonic())))
        from .engine_identity import ready_message, recorded_engine
        job['engine_ready']={'actual_engine':recorded_engine(state.get('actual_engine')), 'message':ready_message(state),
                             'selected_gpu':state.get('selected_gpu')}
        job.update(stage='Проверка моделей и памяти', phase='preflight', message=job['engine_ready']['message'], progress_updated_at=now())
        self.persist_job(job)

    def prepare_render_worker(self, job):
        folder = self.store.project_dir(job['project_id']) / 'takes' / job['take_id']
        request = read_json(folder / 'request.json')
        graph = read_json(folder / 'workflow.json')
        config = request['config']
        from .required_vae import ensure_from_graph
        ensure_from_graph(self, job, graph)
        self.ensure_engine(job)
        snapshot = job['render_snapshot']
        weights=[(n['class_type'],{k:v for k,v in n.get('inputs',{}).items() if k.endswith('_name') or k in ('model_name','ckpt_name')})
                 for n in graph.values() if 'Loader' in n['class_type']]
        cache_key=(job['project_id'],weights)
        if self.cached_render is not None and self.cached_render!=cache_key:
            self.engine.unload_models()
        self.cached_render=cache_key
        # Bind only placement to the current GPU. Keep the queued sampling recipe.
        from .gpu_policy import resolve as gpu_plan, route_loaders
        planned = gpu_plan(self.settings.get()) if self.settings.get().get('gpu_execution') else None
        if planned:
            graph['2']['class_type']='StudioH3CLIPLoader'
            graph['2']['inputs']={k:v for k,v in graph['2']['inputs'].items() if k not in ('gpu_uuid','policy_sha256')}
            graph['3']['class_type']='VAELoader'
            graph['3']['inputs']={k:v for k,v in graph['3']['inputs'].items() if k not in ('gpu_uuid','policy_sha256')}
            route_loaders(graph,planned)
            config.update(execution_profile=planned,execution_profile_sha256=planned['policy_sha256'])
        else:
            config.pop('execution_profile',None);config.pop('execution_profile_sha256',None)
        try:
            config['source_pin'] = preflight_source_artifacts(self.store, snapshot, job['scene_index'], config['render_spec'])
        except StudioError as exc:
            self.raise_with_alternative(snapshot, job['scene_index'], exc)
        info = self.engine.preflight()
        from .face_refine import optional_preflight
        optional_preflight(self, config, info)
        from .memory_preflight import for_render
        config['memory_preflight'] = for_render(self.engine, config)
        config.setdefault('warnings', []).extend(getattr(self.engine, 'preflight_warnings', []))
        config['warnings'].extend(config['memory_preflight'].get('warnings', []))
        missing = sorted(set(n['class_type'] for n in graph.values()) - info.keys())
        if missing == ['StudioDenoAutoMemory']:
            from .deno_profile import economical_fallback
            if economical_fallback(graph):
                config['memory_optimization'] = {'mode': 'economical', 'reason': 'optional_node_unavailable'}
                missing = []
        if missing:
            raise StudioError('В движке отсутствуют узлы: ' + ', '.join(missing), 409, code='missing_nodes', nodes=missing)
        with self.store.lock:
            job.update(warnings=config['warnings'], phase='submit', stage='Отправка в H3', progress_updated_at=now())
            current = self.store.get(job['project_id'])
            take = next(t for t in current['scenes'][job['scene_index']]['takes'] if t['id'] == job['take_id'])
            take['config'] = config
            self.store.save(current, 'render_preflight')
            atomic_json(folder / 'workflow.json', graph)
            atomic_json(folder / 'request.json', request)
            self.persist_job(job)
        self.render_worker(job)

    def refine_face(self, project_id, index, payload):
        from .face_refine import start
        return start(self, project_id, index, payload)

    def edit_take(self, project_id, index, payload):
        from .take_edit import source_for_edit, prepare_snapshot
        with self.store.lock:
            project = self.checked(project_id, payload)
            if not project['plan_approved'] or not 0 <= index < len(project['scenes']):
                raise StudioError('Выберите сцену утверждённого сценария.', 409)
            feedback = payload.get('feedback')
            if not isinstance(feedback, str) or not feedback.strip() or len(feedback) > 20000:
                raise StudioError('Напишите, какой дефект исправить в показанном дубле.')
            source = source_for_edit(self.store, project, index, payload.get('take_id'))
            self.engine.preflight()
            snapshot = prepare_snapshot(self.store, project, index, source)
            return self.launch(project, 'rewrite', self.edit_take_worker, index,
                               {'face_refine': project['scenes'][index].get('face_refine', False), 'video_edit': True, 'feedback': feedback.strip(), 'reviewed_take_id': source['take_id'],
                                'edit_snapshot': snapshot, 'message': 'Сценарист готовит правку выбранного видео'})

    def edit_take_worker(self, job):
        from .take_edit import configure_graph, verify_source
        snapshot, index = job['edit_snapshot'], job['scene_index']
        cancelled = self.cancel_events[job['id']].is_set
        if cancelled():
            self.finish(job, 'cancelled', 'Исправление отменено. Исходный дубль сохранён.')
            return
        if job.get('clip_replacement'):
            from .clip_edit import source_path, use_smart_assembly
            job['message'] = 'Проверяем внешний исходник перед правкой'
            self.persist_job(job)
            original = source_path(self.store, self.store.get(job['project_id']), verify_identity=True, cancelled=cancelled)
            if use_smart_assembly(job['clip_replacement']['source']):
                from .clip_edit import prepare_splice_plan
                window = job['clip_replacement']['selection']
                job['message'] = 'Планируем точные H.264-стыки до MiniMax'
                self.persist_job(job)
                plan = prepare_splice_plan(self.store.root,original,window,cancelled=cancelled)
                job['clip_replacement']['splice_plan'] = plan
                job['clip_replacement'].pop('splice_incompatible',None)
                job['message'] = f'Стыки проверены: кодируем только {plan["encoded_seconds"]:.2f} с, остальное видео и исходный звук копируем'
                self.persist_job(job)
        job['message'] = 'Применяем готовый промпт агента…' if snapshot.get('_external_author') else 'Сценарист готовит промпт для MiniMax…'
        self.persist_job(job)
        if snapshot.get('_external_author') and not snapshot.get('_prepared_edit_prompt'):
            raise StudioError('Контекст участка изменился. Агент должен подготовить новый промпт.', 409)
        result = ({'prompt':snapshot['_prepared_edit_prompt']} if snapshot.get('_prepared_edit_prompt') else
                  self.writer_call(job, 'Сценарист готовит правку видео', lambda: self.planner.edit_take(snapshot, index, job['feedback'], cancelled=cancelled)))
        if job.get('clip_replacement'):
            with self.store.lock:
                current=self.store.get(job['project_id'])
                from .clip_edit import references_match
                if not references_match(job['clip_replacement']['agreement'], current):
                    raise StudioError('Фотографии или их роли изменились во время подготовки.', 409)
                current['clip_editor']['prepared_prompt']={'prompt':result['prompt'],
                    'agreement':copy.deepcopy(job['clip_replacement']['agreement'])}
                self.store.save(current,'clip_prompt_ready')
        snapshot['scenes'][index]['prompt'] = result['prompt']
        from .required_vae import ensure_for_project
        ensure_for_project(self, job, snapshot, index)
        job['message']='Промпт готов. Подготавливаем генерацию MiniMax…'
        self.persist_job(job)
        with self.store.lock:
            if cancelled():
                self.finish(job, 'cancelled', 'Исправление отменено. Исходный дубль сохранён.')
                return
            verify_source(self.store, job['project_id'], snapshot['_take_edit'])
            scene = snapshot['scenes'][index]
            scene['prompt'] = result['prompt']
            from .clip_edit import resolve_edit_seed
            current = self.store.get(job['project_id'])
            scene['seed'] = resolve_edit_seed(scene, current['scenes'][index], self.jobs.values(), job, index)
            take_id = uid()
            graph, config = self.engine.graph(snapshot, index, take_id)
            configure_graph(graph, config, snapshot)
            config['face_refine'] = job.get('face_refine', scene.get('face_refine', False))
            if job.get('clip_replacement'):
                config['clip_replacement'] = job['clip_replacement']
            info = self.engine.preflight()
            from .face_refine import optional_preflight
            optional_preflight(self, config, info)
            from .memory_preflight import for_render
            config['memory_preflight'] = for_render(self.engine, config)
            config.setdefault('warnings', []).extend(getattr(self.engine, 'preflight_warnings', []))
            config['warnings'].extend(config['memory_preflight'].get('warnings', []))
            job['warnings'] = config['warnings']
            job['face_refine'] = config['face_refine']
            missing = sorted({n['class_type'] for n in graph.values()} - info.keys())
            if missing:
                raise StudioError('В движке отсутствуют узлы: ' + ', '.join(missing))
            folder = self.store.project_dir(job['project_id']) / 'takes' / take_id
            atomic_json(folder / 'workflow.json', graph)
            from .take_recipe import snapshot as recipe_snapshot
            atomic_json(folder / 'request.json', {'scene': scene, 'config': config, 'edit_feedback': job['feedback'],
                'edit_snapshot': snapshot, 'project_snapshot': recipe_snapshot(self.store.get(job['project_id']))})
            current = self.store.get(job['project_id'])
            current['scenes'][index].update(seed=scene['seed'],seed_mode=scene.get('seed_mode','fixed'))
            current['scenes'][index]['takes'].append({'id': take_id, 'status': 'queued', 'quality': scene['quality'],
                'seed': scene['seed'], 'attention': scene['attention'], 'created_at': now(), 'stale': False,
                'config': config, 'prompt': scene['prompt'], 'edit_source_take_id': job['reviewed_take_id'],
                'edit_feedback': job['feedback']})
            current['scenes'][index]['status'] = 'rendering'
            current['status'] = 'rendering'
            self.store.save(current, 'video_edit_prepared')
            job.update(kind='render', take_id=take_id, prompt_id=str(uuid.uuid4()), submitted=False,
                       generation_mode=__import__('studio.generation_label',fromlist=['describe']).describe(config),
                       message='Исправляем выбранный дубль; исходный звук будет сохранён')
            job.pop('edit_snapshot', None)
            self.persist_job(job)
        self.render_worker(job)

    def rewrite(self, project_id, index, payload, *, preview_retake=None):
        from .render_preview import validate
        validate(payload)
        with self.store.lock:
            project = self.checked(project_id, payload)
            project['plan_approved'] = True
            if not 0 <= index < len(project["scenes"]):
                raise StudioError("Сцена не найдена.", 404)
            feedback = payload.get("feedback", "")
            if not isinstance(feedback, str) or not feedback.strip() or len(feedback) > 20000:
                raise StudioError("Напишите, что нужно изменить в сцене.")
            reviewed_take_id = payload.get('take_id')
            preview_parent = self.jobs.get(preview_retake) if preview_retake else None
            preview_take = bool(preview_parent and preview_parent.get('owned') and preview_parent.get('project_id') == project_id and preview_parent.get('scene_index') == index and preview_parent.get('take_id') == reviewed_take_id and preview_parent.get('status') == 'cancelled' and preview_parent.get('preview_retake', {}).get('state') == 'starting')
            if reviewed_take_id and not preview_take and not any(t['id'] == reviewed_take_id and t.get('status') == 'completed' for t in project['scenes'][index]['takes']):
                raise StudioError('Выберите готовый дубль, к которому относится замечание.', 409)
            # API callers receive the same durable instruction history as UI saves.
            from .director_context import current as director_context
            director_parent = director_context.get()
            project = self.store.update(project_id, {"revision": project["revision"],
                "scenes": [{"index": index, "continuity_guide": feedback}]},
                feedback_kind='director_review' if director_parent else 'instruction')
            return self.launch(project, "rewrite", self.rewrite_worker, index, {"feedback": feedback, 'reviewed_take_id': reviewed_take_id, 'auto_render': payload.get('auto_render') is True, 'preview_requested': payload.get('preview') is True, **({'preview_retake_parent': preview_retake} if preview_retake else {}),
                'director_restage_guidance': (payload.get('director_restage_guidance')
                    if director_parent and isinstance(payload.get('director_restage_guidance'), str) else None)})

    def rewrite_worker(self, job):
        from .render_preview import check_revision, retake_failed, retake_started
        with self.store.lock:
            project = self.store.get(job["project_id"])
            parent_id = job.get('preview_retake_parent')
            parent = self.jobs.get(parent_id) if parent_id else None
            if parent_id:
                if not parent:
                    raise StudioError('Не найден исходный пробник. Запустите превью заново.', 409)
                try:
                    check_revision(self, parent, project, writer_id=job['id'])
                except StudioError as exc:
                    self.finish(job, 'cancelled', str(exc))
                    return
        inputs = copy.deepcopy(self.writer_inputs(project))
        if job.get('director_parent'):
            from .auto_director import clean_director_feedback, independent_staging
            project = clean_director_feedback(self, project, job['scene_index'])
            project['_director_feedback'] = True
            project['_director_restage_guidance'] = job.get('director_restage_guidance') or ''
            if project['_director_restage_guidance']:
                project['_director_plan_auto'] = independent_staging(self, project)['plan_auto']
        if not job.get('reviewed_take_id'):
            project.pop('reviewed_take', None)
        if job.get('reviewed_take_id'):
            take = next(t for t in project['scenes'][job['scene_index']]['takes'] if t['id'] == job['reviewed_take_id'])
            request = read_json(self.store.project_dir(project['id']) / 'takes' / take['id'] / 'request.json', {})
            project['reviewed_take'] = {'id': take['id'], 'scene_index': job['scene_index'],
                'prompt': request.get('scene', {}).get('prompt', take.get('prompt', '')),
                'role': ('The director is revising this viewed take; reviewer feedback is observational, not a new user requirement. '
                         'The actual video has not been watched by the writer.' if job.get('director_parent') else
                         'The user is correcting this specific viewed take. Use its prompt as the correction baseline while preserving the full screenplay and current media contract. The actual video has not been watched by the writer.')}
        previous = (project.get('reviewed_take') or {}).get('prompt') or project['scenes'][job['scene_index']].get('prompt', '')
        result = self.writer_call(job, 'Сценарист исправляет промпт', lambda: self.planner.rewrite(project, job["scene_index"], job["feedback"], cancelled=self.cancel_events[job["id"]].is_set))
        problem = self.feedback_problem(result, job['feedback'], previous)
        unchanged = self.unchanged_feedback_prompt(result, job['feedback'], previous)
        with self.store.lock:
            if self.cancel_events[job["id"]].is_set():
                self.finish(job, "cancelled", "Новый промпт не применён.")
                return
            self.record_intent_review(job, result)
            if parent:
                try:
                    check_revision(self, parent, self.store.get(job['project_id']), writer_id=job['id'])
                except StudioError as exc:
                    job['writer_result'] = copy.deepcopy(result)
                    self.finish(job, 'completed', 'Ответ сценариста сохранён отдельно в журнале задания. Новые правки пользователя оставлены в проекте.')
                    retake_failed(self, parent_id, str(exc), child_id=job['id'])
                    return
            if self.keep_newer_writer_inputs(job, inputs, result):
                if job.get('preview_retake_parent'):
                    retake_failed(self, job['preview_retake_parent'], 'Промпт не применён: проект изменился во время работы сценариста.')
                return
            project = self.store.get(job["project_id"])
            old_description = project['scenes'][job['scene_index']]['description']
            old_card = copy.deepcopy(project['scenes'][job['scene_index']].get('control_card'))
            old_block = f"{job['scene_index']+1}. {project['scenes'][job['scene_index']]['title']}\n{old_description}"
            if job.get('director_parent') and job.get('director_restage_guidance'):
                result = dict(result)
                origins = project['scenes'][job['scene_index']].get('_staging_authors') or {}
                for field in ('description', 'control_card'):
                    if origins.get(field) != 'director':
                        result.pop(field, None)
            if 'intent_review' not in result:
                project['scenes'][job['scene_index']].pop('intent_review', None)
            project["scenes"][job["scene_index"]].update(result)
            if job.get('director_parent'):
                guidance = job.get('director_restage_guidance')
                from .auto_director import prompt_words
                if guidance and result.get('prompt') and prompt_words(result['prompt']) != prompt_words(previous):
                    # Preserve manual description separately; staging and H3
                    # are saved together in this project revision.
                    project['scenes'][job['scene_index']]['director_staging'] = {'text': guidance, 'prompt': result['prompt']}
                authors = project['scenes'][job['scene_index']].setdefault('_staging_authors', {})
                for field in ('description', 'control_card'):
                    if (field in result and not result.get('scene_context_fallback') and
                            result[field] != (old_description if field == 'description' else old_card)):
                        authors[field] = 'director'
            project['scenes'][job['scene_index']]['feedback_pending'] = bool(problem)
            if result.get('description') and old_description and result['description'] != old_description:
                new_block = f"{job['scene_index']+1}. {project['scenes'][job['scene_index']]['title']}\n{result['description']}"
                if old_block in project['plan']:
                    project['plan'] = project['plan'].replace(old_block, new_block, 1)
                else:
                    # Preserve a manually formatted screenplay; keep one explicit latest
                    # correction per scene rather than replacing an ambiguous occurrence.
                    previous = project.get('direction_addendum', '')
                    if previous and project['plan'].endswith(previous):
                        project['plan'] = project['plan'][:-len(previous)]
                    updates = project.setdefault('direction_updates', {})
                    updates[str(job['scene_index']+1)] = result['description']
                    project['direction_addendum'] = '\n\nАктуальные правки сцен:\n' + '\n'.join(f'{i}. {text}' for i,text in updates.items())
                    project['plan'] += project['direction_addendum']
            bind_prompt(project, job["scene_index"], "writer")
            scene = project["scenes"][job["scene_index"]]
            scene["status"] = "accepted" if scene.get("accepted_take_id") else "draft"
            project["status"] = "scenes"
            if problem:
                project['notice'] = problem + (' Новый промпт не получен: повторите исправление сценаристом или вручную запустите прежний.' if unchanged else
                    ' Видео запускается с доступным промптом; проверьте результат.' if job.get('auto_render') else ' Проверьте промпт и при необходимости уточните замечание.')
            self.store.save(project, "prompt_rewritten")
            if parent:
                parent['preview_retake']['expected_revision'] = project['revision']
            self.finish(job, "completed", ('Замечание требует проверки; готовые дубли сохранены.' if problem else
                'Промпт и описание сцены исправлены. Готовые дубли сохранены.'))
            if job.get('preview_retake_parent') and unchanged:
                retake_failed(self, parent_id, 'Сценарист не изменил промпт. Уточните замечание и повторите.', retryable=True)
            if job.get('auto_render') and not unchanged and not self.cancel_events[job['id']].is_set():
                try:
                    current = self.store.get(job['project_id'])
                    options = {'revision': current['revision'], 'retake': True, 'preview': job.get('preview_requested') is True}
                    if parent:
                        options['seed'] = parent['preview_retake']['seed']
                    receipt = (self.render(job['project_id'], job['scene_index'], options, preview_source=parent) if parent else
                               self.render(job['project_id'], job['scene_index'], options))
                    if parent:
                        retake_started(self, parent, receipt['job_id'], 'render')
                except Exception as exc:
                    if not parent and not isinstance(exc, StudioError):
                        raise
                    message = str(exc) if isinstance(exc, StudioError) else 'Не удалось подготовить задание. Проверьте место на диске и доступ к файлам проекта.'
                    if parent:
                        retake_failed(self, parent_id, message, retryable=True, child_id=job['id'])
                    current = self.store.get(job['project_id'])
                    current['notice'] = 'Исправление сохранено, но новый дубль не запущен: ' + message
                    self.store.save(current, 'rewrite_render_deferred')
                    if not isinstance(exc, StudioError):
                        raise


    def render_worker(self, job):
        folder=self.store.project_dir(job['project_id'])/'takes'/job['take_id']
        graph = read_json(folder / "workflow.json")
        request=read_json(folder/'request.json',{})
        from .scene_memory import verify_manifest
        verify_manifest(self.store, job['project_id'], request.get('config', {}).get('render_spec', {}).get('scene_memory'),
                        cancelled=self.cancel_events[job['id']].is_set)
        planned=request.get('config',{}).get('execution_profile')
        if planned:
            request['config']['execution_profile']=self.engine.attest_execution(planned)
            atomic_json(folder/'request.json',request)
            job['execution_profile']=request['config']['execution_profile']
        with self.store.lock:
            if self.cancel_events[job["id"]].is_set():
                self.finish(job, "cancelled", "Отменено до отправки в ComfyUI.")
                return
            # Persist the id BEFORE submitting: a lost HTTP reply must not trigger another render.
            job.update(submitted=True, client_id=self.client_id, message="Отправлено в MiniMax H3", submit_started_at=now())
            log_path = self.store.root / "runtime" / "logs" / "engine.log"
            job["engine_log_offset"] = log_path.stat().st_size if log_path.exists() else 0
            self.persist_job(job)
        try:
            if job.get('preview_token'):
                from .render_preview import refresh
                refresh(self, job)
            result = self.engine.call("/prompt", {"prompt": graph, "prompt_id": job["prompt_id"], "client_id": self.client_id}, timeout=30)
            if result.get("node_errors") or result.get("error"):
                raise StudioError("ComfyUI отклонил workflow: " + str(result.get("error", result.get("node_errors")))[:1000])
        except StudioError as exc:
            if getattr(exc, 'engine_validation', None):
                job.update(submitted=False, error_details={'validation': exc.engine_validation})
                self.finish(job, 'failed', str(exc))
                return
            job["message"] = "Проверяется отправка: " + str(exc)
            self.persist_job(job)
        self.monitor_render(job)

    def monitor_render(self, job):
        if not job.get('preview_token'):
            return self._monitor_render(job)
        from .render_preview import monitor
        return monitor(self, job, lambda: self._monitor_render(job))

    def _finish_engine_failure(self, job, entry):
        from .render_preview import expected_cancellation
        from .user_errors import render_failure
        with self.store.lock:
            requested = self.cancel_events[job['id']].is_set()
            expected = expected_cancellation(job, entry)
            message, details = render_failure(entry)
            if job.get('preview_cancel_requested') and (details or job.get('engine_error')):
                requested = expected
            job['submitted'] = False
            if expected:
                from .job_attempt_errors import archive
                archive(job, 'preview_cancelled')
            else:
                job['error_details'] = details
            self.finish(job, 'cancelled' if requested else 'failed',
                        'Генерация остановлена.' if requested else message)

    def _monitor_render(self, job):
        missing_since = None
        timeout_since = None
        cancelling_since = None
        while not self.closing.wait(2):
            if job.get('force_stopped'):return
            if self.cancel_events[job['id']].is_set():
                cancelling_since = cancelling_since or time.monotonic()
                if time.monotonic()-cancelling_since >= 10:
                    self.force_stop(job['id'],{'confirmed':True})
                    return
            try:
                if job.get('execution_profile'):
                    self.engine.attest_execution(job['execution_profile'], instance_id=job['execution_profile'].get('instance_id'))
                history = self.engine.call("/history/" + job["prompt_id"])
                entry = history.get(job["prompt_id"])
                if entry:
                    if entry.get("status", {}).get("status_str") == "success":
                        with self.store.lock:
                            from .job_attempt_errors import archive
                            archive(job, 'engine_success')
                            job.update(submitted=False, engine_prompt_completed=True)
                            self.persist_job(job)
                        self.complete_take(job)
                    else:
                        self._finish_engine_failure(job, entry)
                    return
                queue = self.engine.call("/queue")
                with self.store.lock:
                    from .job_attempt_errors import archive
                    archive(job, 'monitor_reconnected', fields=('monitor_error',))
                timeout_since = None
                pending = any(row[1] == job["prompt_id"] for row in queue.get("queue_pending", []))
                running = any(row[1] == job["prompt_id"] for row in queue.get("queue_running", []))
                if not pending and not running:
                    if job.get('engine_error'):
                        self._finish_engine_failure(job, {'status':{'messages':[['execution_error',job['engine_error']]]}})
                        return
                    if self.cancel_events.get(job["id"], threading.Event()).is_set():
                        job['submitted'] = False
                        self.finish(job, "cancelled", "Подтверждено: задания больше нет в очереди и среди выполняющихся.")
                        return
                    missing_since = missing_since or time.monotonic()
                    if time.monotonic() - missing_since > 12:
                        raise StudioError("Задание не найдено в ComfyUI. Автоповтор отключён во избежание двойной генерации.")
                else:
                    missing_since = None
                with self.store.lock:
                    if running and job.get('take_id') and not job.get('refmod'):
                        project=self.store.get(job['project_id'])
                        take=next((t for t in project['scenes'][job['scene_index']]['takes'] if t['id']==job['take_id']),None)
                        if take and take['status']=='queued':
                            take['status']='running';self.store.save(project,'render_started')
                    if not job.get('engine_error'):
                        job["message"] = "Останавливается собственная генерация…" if job["status"] == "cancelling" else ((job.get("stage") or ("H3 VAE создаёт мод персонажа…" if job.get('refmod') else "MiniMax H3 генерирует сцену…")) if running else "Ожидает в очереди движка")
                    self.persist_job(job)
            except StudioError as exc:
                # Model switching can briefly starve the renderer HTTP loop.
                # Retry only observation, never /prompt or a changed identity.
                job['monitor_error'] = str(exc)
                if exc.status == 504:
                    timeout_since = timeout_since or time.monotonic()
                    if time.monotonic() - timeout_since < 60:
                        self.persist_job(job)
                        continue
                # Preserve resumable identity when renderer/network disappears; do not submit anew.
                self.finish(job, "interrupted", "Связь с заданием потеряна. Проверьте движок; повтор автоматически не запущен.")
                return

    def complete_take(self, job):
        if job.get('force_stopped'):
            return  # A separate finalizer owns any verified primary result now.
        if job.get('refmod'):
            from .refmods import complete
            return complete(self, job)
        if self.store.get(job['project_id']).get('workspace') == 'audio':
            return self.audio.complete(job)
        native_review = False
        folder = self.store.project_dir(job['project_id']) / 'takes' / job['take_id']
        request = read_json(folder / 'request.json', {})
        spec = request.get('config', {}).get('render_spec', {})
        edit_audio = None
        clip_result = None
        from .media_inputs import MediaCancelled
        closing = getattr(self, 'closing', threading.Event())
        cancelled = lambda: self.cancel_events[job['id']].is_set() or closing.is_set()
        finalizing = spec.get('generation_mode') in ('edit', 'intro', 'outro')
        if finalizing:
            job.update(engine_prompt_completed=True, submitted=False)
            self.persist_job(job)
        face_result = None
        if request.get('config', {}).get('face_refine'):
            from .face_refine import run as refine_face
            try:
                if job.get('face_fallback_receipt'):
                    # The killed worker can still unwind an in-flight HTTP call.
                    # Its receipt must not send this independent finalizer back to H3.
                    face_result = copy.deepcopy(job['face_fallback_receipt'])
                    atomic_json(folder/'face-refine.json', face_result)
                else:
                    face_result = refine_face(self, job)
                if job.get('force_stopped'):
                    return
                if face_result and face_result.get('status') in ('no_face', 'skipped'):
                    job['face_notice'] = face_result['message']
            except Exception as exc:
                self.finish(job, 'interrupted', 'Основной дубль сохранён. FaceRefine не завершён: ' + str(exc))
                return
        from .post_render_color import correct_take
        face_backup_error = None
        def preserve_face_video():
            before = folder / 'video-before-color.mp4'
            if before.exists():
                return
            try:
                os.link(folder / 'video.mp4', before)
            except OSError:
                import shutil
                temporary = folder / ('video-before-color-' + uuid.uuid4().hex + '.partial')
                try:
                    shutil.copyfile(folder / 'video.mp4', temporary)
                    os.replace(temporary, before)
                finally:
                    temporary.unlink(missing_ok=True)
        if (face_result and face_result.get('status') in ('completed', 'no_face', 'skipped')
                and spec.get('generation_mode') == 'edit' and not request.get('config', {}).get('clip_replacement')
                ):
            try:
                preserve_face_video()
            except OSError as exc:
                face_backup_error = str(exc)
        def apply_color(*, direct_edit=False, masked=False):
            if face_backup_error:
                raise StudioError('Не удалось сохранить результат FaceRefine перед коррекцией: ' + face_backup_error)
            if face_result and face_result.get('status') in ('completed', 'no_face', 'skipped'):
                # Preserve the exact bytes referenced by FaceRefine's receipt;
                # atomic replacement of video.mp4 then leaves this link intact.
                preserve_face_video()
            job.update(phase='color_correction', stage='Автокоррекция цвета', message='Проверяем цвет и яркость', progress=None)
            self.persist_job(job)
            if masked:
                from .masked_color import correct_masked_take
                result = correct_masked_take(self.store, folder, spec, cancelled=cancelled)
            else:
                result = correct_take(self, job, request, cancelled=cancelled, direct_edit=direct_edit)
            if result:
                if result.get('status') == 'cancelled':
                    raise MediaCancelled()
                job['color_correction'] = result
                if result.get('status') in ('failed', 'skipped'):
                    job.setdefault('warnings', []).append('Автокоррекция цвета не выполнена: ' + str(result.get('reason') or result.get('status')))
                self.persist_job(job)
            return result
        def safely_apply_color(*, direct_edit=False, masked=False):
            try:
                return apply_color(direct_edit=direct_edit, masked=masked)
            except MediaCancelled:
                raise
            except Exception as exc:
                result = {'status': 'failed', 'reason': str(exc)[:1000]}
                job['color_correction'] = result
                job.setdefault('warnings', []).append('Автокоррекция цвета не выполнена: ' + result['reason'])
                self.persist_job(job)
                return result
        color_result = None
        if spec.get('generation_mode') != 'edit' and not request.get('config', {}).get('clip_replacement'):
            try:
                color_result = safely_apply_color()
            except MediaCancelled:
                self.finish(job, 'interrupted', 'Коррекция цвета остановлена. Дубль сохранён; можно продолжить обработку без новой генерации.')
                return
        if finalizing:
            # The last GPU pass is complete. Release its cache before CPU-heavy
            # full-video assembly; the active job still prevents another render.
            self.release_idle_render_cache(job['id'], finalizing=True)
        if spec.get('generation_mode') == 'edit':
            from .take_edit import preserve_audio
            try:
                replacement = request.get('config', {}).get('clip_replacement')
                if replacement and replacement.get('audio_mode') == 'generated':
                    edit_audio = {'policy': 'generated_window'}
                else:
                    edit_audio = preserve_audio(self.store, job['project_id'], job['take_id'], spec['edit_source'], cancelled=cancelled)
                if replacement:
                    from .clip_edit import compose_full
                    job.update(message='Собираем полный ролик с выбранным звуком', stage='Сборка полного ролика', progress=None)
                    self.persist_job(job)
                    def assembly_progress(text):
                        job.update(message=text,stage=text,progress=None)
                        self.persist_job(job)
                    clip_result = compose_full(self.store, job['project_id'], job['take_id'], request['config']['clip_replacement'], cancelled=cancelled,progress=assembly_progress)
                elif not spec.get('edit_region'):
                    color_result = safely_apply_color(direct_edit=True)
                else:
                    color_result = safely_apply_color(direct_edit=True, masked=True)
            except MediaCancelled:
                self.finish(job, 'interrupted', 'Сборка остановлена. Сгенерированный дубль сохранён; «Повторить сборку» продолжит без новой генерации.')
                return
            except Exception as exc:
                self.finish(job, 'interrupted', 'Видео сгенерировано, но сборка со звуком не завершена. Повторите сборку без новой генерации. ' + str(exc))
                return
        if spec.get('generation_mode') in ('intro', 'outro') and not (folder / 'composite.json').is_file():
            from .source_media import compose_source
            with self.store.lock:
                job.update(stage='Склейка с исходным видео', message='Склейка с исходным видео', progress=None)
                self.persist_job(job)
            try:
                compose_source(self.store.root, job['project_id'], job['take_id'], spec, cancelled=cancelled)
            except MediaCancelled:
                self.finish(job, 'interrupted', 'Склейка остановлена. Повторите сборку без новой генерации.')
                return
            except Exception as exc:
                import traceback
                path = self.store.root / 'runtime' / 'logs' / ('compose-' + job['id'] + '.log')
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(traceback.format_exc(), encoding='utf-8')
                detail = str(exc) if isinstance(exc, StudioError) else 'Подробности в журнале сборки.'
                self.finish(job, 'interrupted', 'Генерация сохранена, но склейка не завершена. Нажмите «Повторить сборку» — новая генерация не нужна. ' + detail)
                return
        with self.store.lock:
            folder = self.store.project_dir(job["project_id"]) / "takes" / job["take_id"]
            if finalizing and cancelled():
                self.finish(job, 'interrupted', 'Сборка остановлена. Сгенерированный дубль сохранён; можно повторить сборку без новой генерации.')
                return
            metadata = read_json(folder / "complete.json")
            if not metadata or not (folder / "video.mp4").is_file() or (not job.get('face_only') and not (folder / "context.safetensors").is_file()):
                raise StudioError("Движок завершился, но полный дубль и контекст не сохранены.")
            project = self.store.get(job["project_id"])
            scene = project["scenes"][job["scene_index"]]
            completed_take = None
            for take in scene["takes"]:
                if take["id"] == job["take_id"]:
                    completed_take = take
                    take.update(status="completed", metadata=metadata)
                    if job.get('execution_profile'):
                        take['config']['execution_profile']=job['execution_profile']
                    take.pop('error', None)
                    if face_result:
                        take['face_refine'] = face_result
                    if color_result:
                        take['color_correction'] = color_result
                    if edit_audio:
                        take['edit_audio'] = edit_audio
                    if clip_result:
                        take['clip_result'] = clip_result
                    if take.get('config', {}).get('generation_mode') in ('intro', 'outro'):
                        composite = read_json(folder / 'composite.json')
                        if not composite or not composite.get('full_decode') or not (folder / 'composite.mp4').is_file():
                            raise StudioError('Генерация сохранена, но склейка исходника не прошла проверку.')
                        take['composite'] = composite
                        take['metadata'] = composite
                    if metadata.get("decode"):
                        take["decode"] = metadata["decode"]
                    if "engine_log_offset" in job and take["attention"] == "sla":
                        log_path = self.store.root / "runtime" / "logs" / "engine.log"
                        with log_path.open("rb") as log:
                            log.seek(job["engine_log_offset"])
                            excerpt = log.read(4 * 1024 * 1024).decode("utf-8", errors="replace")
                        lines = [line.strip() for line in excerpt.splitlines() if "[H3Utils] SLA:" in line]
                        verified = bool(re.search(r"SLA: [1-9]\d* calls", excerpt))
                        fallback = "kernel fell back" in excerpt or "patch installed but never invoked" in excerpt
                        take["attention_report"] = {"sparse_observed": verified, "fallback_warning": fallback, "summary": lines[-4:]}
                        if not verified or fallback:
                            project["notice"] = "Дубль готов, но ускорение SLA не подтверждено полностью: проверьте отчёт attention и runtime/logs/engine.log. На коротких последовательностях dense-режим может быть штатным."
                        elif str(project.get("notice", "")).startswith("Дубль готов, но ускорение SLA не подтверждено"):
                            # A later verified render supersedes the warning from an older
                            # dense fall-through take in the same project.
                            project.pop("notice", None)
            if completed_take is None:
                raise StudioError("Готовый дубль не найден в сцене.")
            from .single_film import add_single_films
            add_single_films(project, self.store.project_dir(job['project_id']), new_take_id=job['take_id'])
            native_review = job["scene_index"] > 0 and completed_take.get("config", {}).get("continuity") == "extender"
            if scene.get('job_id')==job['id']:scene['status']='review'
            if project.get('active_job_id')==job['id']:project['status']='review'
            self.store.save(project, "take_ready")
            job.update(preserve_completed_take=True, submitted=False, engine_prompt_completed=True)
            self.persist_job(job)
            if native_review:
                # Persisted only after the take itself is safely completed.
                # Recovery may stop/retry review but must never downgrade H3.
                job.update(submitted=False, engine_prompt_completed=True, phase="post_render_review",
                           preserve_completed_take=True)
                self.persist_job(job)
        from .output_jobs import publish
        output_info = publish(self, job, take_id=job['take_id'], clip=bool(clip_result))
        with self.store.lock:
            project = self.store.get(job['project_id'])
            take = next(t for t in project['scenes'][job['scene_index']]['takes'] if t['id'] == job['take_id'])
            output_record = take['clip_result'] if clip_result else take
            output_record.pop('save_warning', None)
            output_record.update(output_info)
            self.store.save(project, 'output_saved')
            chain=project.get('auto_film_chain') or {}
            auto_film=(chain.get('scene_index')==job['scene_index'] and
                       job['scene_index']==len(project['scenes'])-1 and not cancelled())
            if auto_film:
                previous=project['scenes'][job['scene_index']-1]
                config=take.get('config',{})
                if uses_previous(config) and config.get('previous_take_id')!=previous.get('accepted_take_id'):
                    auto_film=False
                if any(not s.get('accepted_take_id') for s in project['scenes'][:-1]):
                    auto_film=False
            if auto_film:
                scene=project['scenes'][job['scene_index']]
                scene.update(accepted_take_id=take['id'],status='accepted',
                             selection={'origin':'continuation','user_reviewed':False,'selected_at':now()})
                self.store.save(project,'continuation_take_ready')
                self.finish(job,'completed','Продолжение готово. Собираем новую версию фильма.')
                try:
                    current=self.store.get(project['id'])
                    self.export(project['id'],{'revision':current['revision']})
                except Exception as exc:
                    current=self.store.get(project['id'])
                    current['notice']='Продолжение сохранено. Сборку фильма можно повторить без генерации: '+str(exc)
                    self.store.save(current,'continuation_export_deferred')
                return
            if finalizing:
                self.finish(job, 'completed', 'Полный исправленный ролик готов к просмотру.' if clip_result else 'Дубль готов. Посмотрите видео и выберите подходящий вариант.')
                return
        if native_review:
            try:
                from .boundary_review import build_boundary_review
                review = build_boundary_review(self, job)
            except Exception as exc:
                if not isinstance(exc, StudioError):
                    import traceback
                    path = self.store.root / "runtime" / "logs" / ("review-after-render-" + job["id"] + ".log")
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(traceback.format_exc(), encoding="utf-8")
                review_error = str(exc) if isinstance(exc, StudioError) else "Внутренняя ошибка сборки просмотра; дубль сохранён."
                with self.store.lock:
                    project = self.store.get(job["project_id"])
                    take = next(t for t in project["scenes"][job["scene_index"]]["takes"] if t["id"] == job["take_id"])
                    take["review_error"] = review_error
                    project["notice"] = "Дубль сохранён, но единый просмотр стыка не собран. Его можно повторить без новой H3-генерации."
                    self.store.save(project, "boundary_review_failed")
                if self.cancel_events.get(job["id"], threading.Event()).is_set():
                    job["preserve_completed_take"] = True
                    self.finish(job, "cancelled", "Генерация уже была готова; остановлена только сборка просмотра. Дубль сохранён.")
                else:
                    self.finish(job, "completed", "Дубль готов. Единый просмотр стыка нужно повторить перед принятием.")
                return
            with self.store.lock:
                project = self.store.get(job["project_id"])
                take = next(t for t in project["scenes"][job["scene_index"]]["takes"] if t["id"] == job["take_id"])
                take["review"] = review
                take.pop("review_error", None)
                self.store.save(project, "boundary_review_ready")
        self.finish(job, "completed", "Полный исправленный ролик готов к просмотру." if clip_result else "Дубль готов. Посмотрите видео и выберите подходящий вариант.")

    def review(self, project_id, index, payload):
        with self.store.lock:
            project = self.checked(project_id, payload)
            if not 0 < index < len(project["scenes"]):
                raise StudioError("Для стыка нужны две соседние сцены.")
            take = next((item for item in project["scenes"][index]["takes"] if item["id"] == payload.get("take_id")), None)
            if not take or take.get("status") != "completed" or take.get("stale"):
                raise StudioError("Можно проверить стык только готового актуального дубля.")
            if take.get("config", {}).get("continuity") != "extender":
                raise StudioError("Единый просмотр обязателен для режима Extender.")
            scene = project["scenes"][index]
            was_accepted = bool(scene.get("accepted_take_id"))
            return self.launch(project, "review", self.review_worker, index,
                               {"take_id": take["id"], "scene_was_accepted": was_accepted,
                                "accepted_take_id_before": scene.get("accepted_take_id"),
                                "project_status_before": project.get("status", "scenes")})

    def review_worker(self, job):
        from .boundary_review import build_boundary_review
        review = build_boundary_review(self, job)
        with self.store.lock:
            project = self.store.get(job["project_id"])
            scene = project["scenes"][job["scene_index"]]
            take = next(item for item in scene["takes"] if item["id"] == job["take_id"])
            take["review"] = review
            take.pop("review_error", None)
            scene["status"] = ("accepted" if job.get("scene_was_accepted")
                               and scene.get("accepted_take_id") == job.get("accepted_take_id_before") else "review")
            project["status"] = job.get("project_status_before", "scenes") if scene["status"] == "accepted" else "review"
            self.store.save(project, "boundary_review_ready")
            self.finish(job, "completed", "Единый просмотр стыка готов. Принятие дубля не выполнялось.")

    def accept(self, project_id, index, payload, *, selection_origin='user', authorization_id=None, film_revision=None, continuous=False):
        with self.store.lock:
            project = self.checked(project_id, payload)
            scene = project["scenes"][index]
            take = next((t for t in scene["takes"] if t["id"] == payload.get("take_id")), None)
            if not take or take["status"] != "completed" or take.get("stale"):
                raise StudioError("Можно принять только готовый актуальный дубль.")
            if index and uses_previous(take.get("config", {})) and take["config"].get("previous_take_id") != project["scenes"][index - 1]["accepted_take_id"]:
                raise StudioError("Предыдущая сцена изменилась. Этот дубль нужно переснять.", 409)
            boundary_parent = take.get('config', {}).get('boundary_parent_take_id')
            if index and boundary_parent and boundary_parent != project['scenes'][index - 1].get('accepted_take_id'):
                raise StudioError('Кадр этого дубля взят из другого родителя. Выберите его родителя или создайте новый вариант.', 409)
            if index and take.get("config", {}).get("continuity") == "extender" and not (film_revision and film_revision.get('boundary_verified')) and not continuous:
                from .boundary_review import validate_boundary_review
                validate_boundary_review(project, self.store.project_dir(project_id), index, take)
            if scene["accepted_take_id"] != take["id"]:
                from .take_dependencies import invalidate_dependents
                invalidate_dependents(project, index, scene["accepted_take_id"])
            scene.update(accepted_take_id=take["id"], status="accepted")
            scene['selection'] = {'origin': selection_origin, 'authorization_id': authorization_id,
                                  'user_reviewed': selection_origin == 'user', 'selected_at': now()}
            if film_revision is not None:
                for i in range(index + 1, film_revision['reshoot_through'] + 1):
                    project['scenes'][i]['accepted_take_id'] = None
                    project['scenes'][i].pop('selection', None)
                    project['scenes'][i]['status'] = 'draft'
                project['agent_film'] = copy.deepcopy(film_revision['authorization'])
                from .agent_film import advance_preserved
                advance_preserved(project, project['agent_film'])
            project["status"] = "scenes"
            self.store.save(project, "take_accepted")
            if payload.get("continue") and index + 1 < len(project["scenes"]) and not project["scenes"][index + 1]["accepted_take_id"]:
                try:
                    self.prepare_prompt(project_id, index + 1, {"revision": project["revision"]}, auto_render=True)
                except StudioError as exc:
                    project = self.store.get(project_id)
                    project["notice"] = "Дубль принят. Подготовка следующей сцены не запущена: " + str(exc)
                    self.store.save(project, "continue_deferred")
            return self.project(project_id)

    def cancel(self, job_id):
        with self.store.lock:
            job = self.jobs.get(identifier(job_id))
            if not job or not job.get('owned'):
                raise StudioError('Собственное задание не найдено.', 404)
            if job['status'] not in ACTIVE | {'interrupted'}:
                return {'job_id':job_id, 'status':job['status']}
            previous_status = job['status']
            interrupted = previous_status == 'interrupted'
            serial = getattr(self.engine, 'switch_serial', 0)
            execution = (job.get('face_execution_profile') if job.get('phase') == 'face_refine' else None) or job.get('execution_profile')
            submitted = bool(job.get('submitted'))
            renderer_url = ((execution or {}).get('renderer_url') or self.settings.get()['comfy_url']) if submitted else None
            prompt_id = job.get('prompt_id')
            kind = job['kind']
            if job.get('preview_token') and job.get('preview', {}).get('state') in ('preparing', 'ready'):
                job['preview_cancel_requested'] = True
            needs_history = kind == 'render' and submitted and not job.get('engine_prompt_completed')
            job.update(status='cancelling', message='Запрошена отмена…', cancel_requested_at=now())
            self.cancel_events.setdefault(job_id, threading.Event()).set()
            self.persist_job(job)
            if job.get('director_parent'):
                self.cancel_events.setdefault(job['director_parent'], threading.Event()).set()
            child_id = job.get('child_job_id') if kind in ('director', 'continuous_video') else None
            child = self.jobs.get(child_id, {})
            if child.get('director_parent') != job_id or child.get('status') not in ACTIVE:
                child_id = None

        def current():
            with self.store.lock:
                return (getattr(self.engine, 'switch_serial', 0) == serial and
                        job.get('status') in ACTIVE and job.get('submitted') and job.get('prompt_id') == prompt_id)

        if child_id:
            self.cancel(child_id)
        if submitted and execution:
            try:
                self.engine.attest_execution(execution, instance_id=execution.get('instance_id'), base_url=renderer_url)
            except StudioError:
                with self.store.lock:
                    if job.get('status') in ACTIVE:
                        job['submitted'] = False
                        self.finish(job, 'cancelled', 'Прерванное задание закрыто. Прежний движок уже недоступен; готовые файлы сохранены.')
                    return {'job_id':job_id, 'status':job['status']}
        elif interrupted and submitted:
            try:
                identity=self.engine.call('/studio/identity',timeout=2,base_url=renderer_url)
                owned=identity.get('root_hash')==hashlib.sha256(str(self.store.root).lower().encode()).hexdigest()
            except StudioError:
                owned=False
            if not owned:
                with self.store.lock:
                    if job.get('status') in ACTIVE:
                        job['submitted']=False
                        self.finish(job,'cancelled','Старое задание закрыто; его движок больше не подключён. Файлы сохранены.')
                    return {'job_id':job_id,'status':job['status']}
        if needs_history and current():
            try:
                history = self.engine.call('/history/' + prompt_id, base_url=renderer_url)
                entry = history.get(prompt_id)
                if entry and entry.get('status', {}).get('status_str') == 'success':
                    with self.store.lock:
                        if current():
                            job.update(submitted=False, engine_prompt_completed=True)
                            self.persist_job(job)
            except StudioError:
                pass
        if kind in ('render', 'export', 'publish') and current():
            try:
                self.engine.call('/queue', {'delete':[prompt_id]}, base_url=renderer_url)
                if current():self.engine.call('/interrupt', {'prompt_id':prompt_id}, base_url=renderer_url)
            except StudioError as exc:
                with self.store.lock:
                    if job.get('status') in ACTIVE:
                        job['cancel_transport_error']=str(exc)
                        self.persist_job(job)
        with self.store.lock:
            if job.get('status') not in ACTIVE:
                return {'job_id':job_id, 'status':job['status']}
            if interrupted or previous_status == 'queued' or not getattr(self, 'workers', {}).get(job_id, threading.Thread()).is_alive():
                self.finish(job, 'cancelled', 'Задание отменено. Настройки и готовые файлы сохранены.')
                return {'job_id':job_id, 'status':'cancelled'}
            return {'job_id':job_id, 'status':'cancelling'}

    def force_stop(self,job_id,payload):
        with self.store.lock:
            job=self.jobs.get(identifier(job_id))
            if payload.get('confirmed') is not True:
                raise StudioError('Подтвердите аварийную остановку текущего задания.',409)
            if not job or not job.get('owned'):
                raise StudioError('Собственное задание не найдено.',404)
            if not job.get('submitted'):
                self.cancel_events.setdefault(job_id,threading.Event()).set()
                self.finish(job,'cancelled','Задание остановлено до отправки в движок.')
                return {'job_id':job_id,'status':'cancelled'}
            other_running = getattr(self, 'force_stop_token', None) is not None or any(other['id'] not in (job_id, job.get('director_parent')) and other.get('owned') and uses_gpu(other) and
                                other.get('status') in ('running', 'cancelling') for other in self.jobs.values())
            if other_running:
                fallback = True
            else:
                fallback = False
                token = object()
                self.force_stop_token = token
            prompt_id=job['prompt_id']
        if fallback:
            return self.cancel(job_id)
        try:
            result=self.engine.stop_job_process(prompt_id)
        finally:
            with self.store.lock:
                if getattr(self, 'force_stop_token', None) is token:
                    self.force_stop_token = None
            self.events.publish({'id':'engine', 'status':'force_stop_finished'})
        with self.store.lock:
            if job.get('status') not in ACTIVE:
                return {'job_id':job_id, 'status':job['status'], 'renderer':result}
            self.cancel_events.setdefault(job_id,threading.Event()).set()
            job.update(force_stopped=result,submitted=False)
            self.finish(job,'cancelled','Процесс своего движка завершён. Незавершённое задание остановлено; сохранённые файлы и готовые дубли оставлены. Следующая генерация запустит движок заново.')
            parent = self.jobs.get(job.get('director_parent'), {})
            if parent.get('status') in ACTIVE:
                self.cancel_events.setdefault(parent['id'], threading.Event()).set()
                self.finish(parent, 'cancelled', 'Автоматический фильм остановлен пользователем. Снятые дубли сохранены.')
            if job.get('phase') == 'face_refine' and job.get('engine_prompt_completed') and not job.get('face_film'):
                try:
                    finalizer = self.finalize_stopped_face(job)
                except (StudioError, OSError, ValueError) as exc:
                    job['message'] += ' Основное видео не опубликовано: ' + str(exc)
                    self.persist_job(job)
                else:
                    job['face_fallback_job_id'] = finalizer['job_id']
                    job['message'] = 'Движок остановлен. Сохраняем проверенное основное видео без доработки лица.'
                    self.persist_job(job)
                    return {'job_id':job_id,'status':'cancelled','renderer':result,'finalizer_job_id':finalizer['job_id']}
            return {'job_id':job_id,'status':'cancelled','renderer':result}

    def finalize_stopped_face(self, job):
        """Reuse only the pinned, completed primary clip; never resume the killed prompt."""
        from .take_edit import digest
        folder = self.store.project_dir(job['project_id'])/'takes'/identifier(job['take_id'])
        receipt = read_json(folder/'face-refine.json', {})
        request = read_json(folder/'request.json', {})
        metadata = read_json(folder/'complete.json', {})
        if (not job.get('force_stopped', {}).get('stopped') or job.get('submitted')
                or not request.get('config', {}).get('face_refine')
                or receipt.get('prompt_id') != job.get('prompt_id')
                or receipt.get('status') not in ('submitted', 'submitting', 'failed', 'skipped', 'no_face')
                or not metadata or not (folder/'audio.wav').is_file()
                or (not job.get('face_only') and not (folder/'context.safetensors').is_file())
                or (folder/'video-before-face.mp4').exists()
                or not receipt.get('source_sha256')
                or not (folder/'video.mp4').is_file()
                or digest(folder/'video.mp4') != receipt['source_sha256']):
            raise StudioError('Не подтверждена целостность завершённого основного дубля. Файлы сохранены; новая генерация не запускалась.', 409)
        project = self.store.get(job['project_id'])
        if project.get('active_job_id'):
            raise StudioError('В проекте уже выполняется другое задание.', 409)
        receipt.update(status='skipped', message='Доработка лица остановлена пользователем. Основное видео сохранено без доработки.',
                       stopped_process=job['force_stopped'], fallback_job_id=job['id'])
        atomic_json(folder/'face-refine.json', receipt)
        # Keep the old cancellation event set: its worker may still be unwinding.
        # A new job gets its own event and uses the durable skipped receipt above.
        return self.launch(project, 'render', self.complete_take, job['scene_index'], {
            'take_id':job['take_id'], 'face_only':job.get('face_only', False),
            'engine_prompt_completed':True, 'submitted':False, 'phase':'finalizing',
            'face_fallback_from_job_id':job['id'],
            'face_fallback_receipt':copy.deepcopy(receipt),
            'message':'Сохраняем основное видео без повторной генерации и доработки лица'})

    def sample_recovery_available(self, job):
        if job.get('kind') != 'render' or job.get('refmod') or not job.get('take_id'):
            return False
        try:
            folder = self.store.project_dir(job['project_id']) / 'takes' / identifier(job['take_id'])
            from .sample_checkpoint import inspect_checkpoint
            return inspect_checkpoint(folder / 'sample-recovery.safetensors')
        except (StudioError, OSError, ValueError):
            return False

    def partial_sampler_recovery(self, job):
        if (job.get('kind')!='render' or job.get('refmod') or not job.get('take_id')
                or job.get('phase')=='face_refine' or job.get('engine_prompt_completed')):
            return []
        from .euler_checkpoint import available
        return available(self.store.root,job.get('partial_recovery_source') or job.get('prompt_id'))

    def recover_partial_sampler_worker(self, job):
        """Explicitly continue a verified H3 step checkpoint in the same take."""
        from urllib.parse import quote
        from .process_identity import capture, state as process_state
        source=job.get('partial_recovery_source') or job.get('prompt_id')
        candidates=self.partial_sampler_recovery(job)
        if not candidates:
            raise StudioError('Сохранённые промежуточные шаги недоступны.',409)
        profile=job.get('execution_profile')
        if not isinstance(profile,dict) or not profile.get('instance_id'):
            raise StudioError('Не удалось подтвердить исходный процесс движка. Сохраните граф восстановления и запустите его в отдельный дубль.',409)
        current=self.engine.attest_execution(profile)
        instance=current.get('instance_id')
        writer=candidates[0].get('writer_process')
        origin=job.get('partial_origin_process') or writer
        previous=job.get('partial_attempt_process') if source!=job.get('prompt_id') else origin
        if not origin or (source!=job.get('prompt_id') and job.get('submitted') and not previous):
            raise StudioError('В старом checkpoint нет подтверждения процесса. Откройте граф восстановления и сохраните результат в новый дубль.',409)
        if writer!=origin and writer!=previous:
            raise StudioError('Процесс записи checkpoint не совпал с известными попытками; повтор не отправлен.',409)
        def must_check_history(proof):
            state=process_state(proof)
            if state=='dead':return False
            if state=='alive' and proof.get('instance_id')==instance:return True
            raise StudioError('Прежний процесс ещё работает или его состояние не подтверждено; повтор не отправлен.',409)
        # A writer can have changed after a previous resumed attempt. Never
        # read/reuse its checkpoint while a different writer may still run.
        must_check_history(writer)
        checks={source:must_check_history(origin)}
        if source!=job.get('prompt_id') and job.get('submitted'):
            checks[job.get('prompt_id')]=must_check_history(previous)
        queue=self.engine.call('/queue')
        if (not isinstance(queue,dict) or any(not isinstance(queue.get(key),list) for key in ('queue_pending','queue_running'))
                or any(not isinstance(row,(list,tuple)) or len(row)<2 or not isinstance(row[1],str)
                       for key in ('queue_pending','queue_running') for row in queue[key])):
            raise StudioError('Движок не подтвердил состояние очереди. Повторите проверку перед восстановлением; данные сохранены.',409)
        active_ids={row[1] for row in queue['queue_pending']+queue['queue_running']}
        if job.get('prompt_id') in active_ids:
            return self.monitor_render(job)
        if source in active_ids:
            raise StudioError('Исходное задание ещё находится в очереди движка. Дождитесь его завершения; повтор не отправлен.',409)
        for checked_id,need_history in checks.items():
            if not checked_id:raise StudioError('Неизвестен ID исходного задания; повтор не отправлен.',409)
            if not need_history:continue
            previous=self.engine.call('/history/'+quote(str(checked_id),safe=''))
            entry=previous.get(checked_id) if isinstance(previous,dict) else None
            status=entry.get('status') if isinstance(entry,dict) else None
            if not isinstance(status,dict) or status.get('status_str') not in ('success','error'):
                raise StudioError('Не удалось подтвердить завершение попытки '+str(checked_id)+'. Проверьте историю движка и сохранённые файлы; повтор не отправлен.',409)
            if status['status_str']=='success' and checked_id==job.get('prompt_id'):
                return self.monitor_render(job)
            if status['status_str']=='success':
                raise StudioError('Предыдущее задание '+str(checked_id)+' завершено; проверьте его результат перед восстановлением.',409)
        folder=self.store.project_dir(job['project_id'])/'takes'/identifier(job['take_id'])
        if (folder/'complete.json').is_file():
            with self.store.lock:
                job.update(submitted=False,engine_prompt_completed=True)
                self.persist_job(job)
            return self.complete_take(job)
        from .euler_checkpoint import available as available_euler
        if not available_euler(self.store.root,source,verify=True):
            raise StudioError('Контрольная сумма промежуточного checkpoint не совпала. Можно восстановить связь или начать новый дубль.',409)
        receipt=self.engine.call('/studio/recovery/'+quote(str(source),safe=''))
        graph=receipt.get('prompt')
        if not isinstance(graph,dict) or not receipt.get('partial_samplers'):
            raise StudioError('Движок не подтвердил промежуточный checkpoint; исходный результат сохранён.',409)
        # Never redirect a Studio job to an unrelated or already completed take.
        output=graph.get('17',{}).get('inputs',{})
        if output.get('project_id')!=job['project_id'] or output.get('take_id')!=job['take_id']:
            raise StudioError('Исходный граф сохранения не совпадает с заданием.',409)
        if self.cancel_events[job['id']].is_set() or self.closing.is_set():
            self.finish(job,'cancelled','Восстановление остановлено до отправки; checkpoint сохранён.')
            return
        identity=self.engine.call('/studio/identity')
        if not isinstance(identity,dict) or (identity.get('execution_profile') or {}).get('instance_id')!=instance:
            raise StudioError('Движок сменился во время проверки; повтор не отправлен.',409)
        attempt=capture(identity.get('pid'),instance)
        if not attempt:raise StudioError('Не удалось подтвердить новый процесс движка; повтор не отправлен.',409)
        with self.store.lock:
            from .job_attempt_errors import archive, reset_progress
            archive(job,'new_partial_sampler_recovery');reset_progress(job)
            job.update(partial_recovery_source=source,partial_origin_process=origin,partial_attempt_process=attempt,
                       execution_profile=current,prompt_id=str(uuid.uuid4()),submitted=True,
                       engine_prompt_completed=False,submit_started_at=now(),phase='recovery',
                       message='Продолжаем сохранённые шаги H3 без повторного выполнения предыдущих.')
            self.persist_job(job)
        try:
            result=self.engine.call('/prompt',{'prompt':graph,'prompt_id':job['prompt_id'],'client_id':self.client_id},timeout=30)
            if result.get('prompt_id') == job['prompt_id']:
                # Comfy can accept a prompt while reporting errors for other
                # output branches. The accepted ID is authoritative.
                pass
            elif result.get('error') or result.get('node_errors'):
                job['submitted']=False
                raise StudioError('Не удалось отправить граф восстановления: '+str(result.get('error',result.get('node_errors')))[:1000])
            else:
                # An ambiguous response must not permit a duplicate submit.
                raise StudioError('Движок не подтвердил отправку; проверьте очередь по ID '+job['prompt_id'],409)
        except StudioError as exc:
            if getattr(exc,'engine_validation',None):job['submitted']=False
            raise
        self.monitor_render(job)

    def recover_sample_worker(self, job):
        """Explicit retry decodes the saved sampler output; never runs the sampler."""
        folder = self.store.project_dir(job['project_id']) / 'takes' / identifier(job['take_id'])
        graph = read_json(folder / 'workflow.json', {})
        if not self.sample_recovery_available(job) or '990' not in graph:
            raise StudioError('Сохранённый результат генерации недоступен.', 409)
        # A lost connection is not evidence that the old prompt stopped.
        if job.get('submitted'):
            queue = self.engine.call('/queue')
            if any(row[1] == job['prompt_id'] for row in queue.get('queue_pending', []) + queue.get('queue_running', [])):
                return self.monitor_render(job)
        if (folder / 'complete.json').is_file():
            with self.store.lock:
                from .job_attempt_errors import archive, reset_progress
                archive(job, 'resume_finalization')
                reset_progress(job)
                job.update(submitted=False, engine_prompt_completed=True)
                self.persist_job(job)
            return self.complete_take(job)
        graph['990'] = {'class_type': 'StudioLoadCheckpoint', 'inputs': {
            'project_id': job['project_id'], 'take_id': job['take_id']}}
        if graph.get('56', {}).get('class_type') == 'StudioMaskedComposite':
            # The original mask node also depends on the text encoder and VAE
            # encoding. Rebuild only the identical alpha from pinned source.
            graph['991'] = {'class_type': 'StudioRecoveryMask', 'inputs': {
                'images': graph['56']['inputs']['source'],
                'region_json': graph['9']['inputs']['region_json']}}
            graph['56']['inputs']['mask'] = ['991', 0]
        # Retain only transitive dependencies of the save node. This removes the
        # model, sampler, text encoder and reference preparation from the retry.
        needed = set()
        def visit(node):
            if node in needed: return
            needed.add(node)
            for value in graph[node].get('inputs', {}).values():
                if isinstance(value, list) and len(value) == 2 and isinstance(value[0], str) and value[0] in graph and isinstance(value[1], int):
                    visit(value[0])
        visit('17')
        graph = {key: value for key, value in graph.items() if key in needed}
        if self.cancel_events[job['id']].is_set() or self.closing.is_set():
            self.finish(job, 'cancelled', 'Восстановление остановлено до отправки; сохранённый результат доступен.')
            return
        if job.get('execution_profile'):
            # A new decoding prompt may use a restarted owned renderer with the
            # same frozen GPU policy; it must not inherit the old process id.
            job['execution_profile'] = self.engine.attest_execution(job['execution_profile'])
        with self.store.lock:
            from .job_attempt_errors import archive, reset_progress
            archive(job, 'new_recovery_prompt')
            reset_progress(job)
            if job.get('phase') != 'face_refine':
                job['phase'] = 'recovery'
            job.update(prompt_id=str(uuid.uuid4()), submitted=True, engine_prompt_completed=False,
                       submit_started_at=now(), message='Восстанавливаем видео из сохранённого результата без новой генерации.')
            self.persist_job(job)
        try:
            result = self.engine.call('/prompt', {'prompt': graph, 'prompt_id': job['prompt_id'], 'client_id': self.client_id}, timeout=30)
            if result.get('node_errors') or result.get('error'):
                job['submitted'] = False
                raise StudioError('Не удалось запустить восстановление: ' + str(result.get('error', result.get('node_errors')))[:1000])
        except StudioError as exc:
            if getattr(exc, 'engine_validation', None): job['submitted'] = False
            raise
        self.monitor_render(job)

    def reconnect(self, job_id):
        # Partial continuation produces a separate take, never writes back to
        # an unfinished source. It is a raw attempt and does not finalize job.
        saved=self.jobs.get(identifier(job_id))
        if (saved and saved.get('owned') and saved.get('status') in ('interrupted','failed','cancelled')
                and not saved.get('engine_prompt_completed') and not self.sample_recovery_available(saved)
                and self.partial_sampler_recovery(saved)):
            from .raw_job_recovery import get,submit
            from .author_context import request_id as current_request_id
            graph=get(self,job_id)['prompt']
            attempt=current_request_id.get() or str(uuid.uuid4())
            result=submit(self,job_id,graph,attempt)
            return {'job_id':job_id,'status':'recovery_graph','attempt':result,
                    'message':result.get('message','Статус восстановления не подтверждён.')}
        with self.store.lock:
            if getattr(getattr(self,'engine',None),'switching',False) is True:
                raise StudioError('Дождитесь переключения видеокарт.',409)
            job = self.jobs.get(identifier(job_id))
            sample_recovery = bool(job and self.sample_recovery_available(job) and not job.get('engine_prompt_completed'))
            partial_recovery = bool(job and not sample_recovery and self.partial_sampler_recovery(job))
            finalize_only = bool(job and (job.get('face_film') or (job.get('kind') == 'render' and job.get('engine_prompt_completed'))))
            if not job or not job.get("owned") or not (job.get("submitted") or finalize_only or sample_recovery or partial_recovery) or job["kind"] not in ("render", "export"):
                raise StudioError("Нет сохранённого задания движка для восстановления.", 404)
            if job["status"] in ACTIVE:
                return {"job_id": job_id, "status": job["status"]}
            if job['status'] not in ('interrupted', 'failed', 'cancelled'):
                raise StudioError('Это задание не требует восстановления.', 409)
            if partial_recovery and not sample_recovery and not finalize_only:
                return {'job_id':job_id,'status':'recovery_available',
                        'recovery_url':'/api/jobs/'+job_id+'/raw-recovery',
                        'message':'Найден checkpoint. Откройте граф восстановления для отдельного дубля.'}
            project = self.store.get(job["project_id"])
            if project.get("active_job_id"):
                raise StudioError("В проекте уже выполняется другое задание.", 409)
            if finalize_only:
                from .job_attempt_errors import archive, reset_progress
                archive(job, 'resume_finalization')
                reset_progress(job)
            job['face_retry_requested'] = True
            job.update(status="running", message="Проверяется сохранённый prompt_id, новая генерация не отправляется.")
            project["active_job_id"] = job_id
            project["status"] = "rendering" if job["kind"] == "render" else "exporting"
            self.cancel_events[job_id] = threading.Event()
            self.persist_job(job)
            self.store.save(project, "reconnect")
            if job.get('face_film'):
                from .face_film import worker
            else:
                worker = self.complete_take if finalize_only else (self.recover_sample_worker if sample_recovery else (self.monitor_render if job["kind"] == "render" else self.recover_export_worker))
            threading.Thread(target=self.run_worker, args=(job_id, worker), daemon=True).start()
            return {"job_id": job_id, "status": "running"}

    def recover_export_worker(self, job):
        while not self.closing.wait(2):
            if job.get('execution_profile'):
                self.engine.attest_execution(job['execution_profile'], instance_id=job['execution_profile'].get('instance_id'))
            queue = self.engine.call("/queue")
            active = any(row[1] == job["prompt_id"] for row in queue.get("queue_running", []) + queue.get("queue_pending", []))
            if not active:
                cancelled = self.cancel_events[job["id"]].is_set()
                job.update(submitted=False, export_stage_finished=True)
                self.finish(job, "cancelled" if cancelled else "interrupted", "Этап движка завершён. Для полной сборки повторите экспорт; принятые сцены сохранены.")
                return

    def export(self, project_id, payload):
        with self.store.lock:
            project = self.checked(project_id, payload)
            if not all(s["accepted_take_id"] for s in project["scenes"]):
                raise StudioError("Сначала примите актуальный дубль каждой сцены.")
            from .output_processing import validate as output_policy
            policy = output_policy(project.get('output_processing'))
            fps = payload.get("fps", policy['fps'])
            interpolation = payload.get("interpolation", 'rife' if fps != 24 else 'none')
            rtx = payload.get('rtx', policy['rtx'])
            output_policy({'rtx': rtx, 'fps': fps})
            if fps not in (24, 48, 60, 72, 96) or interpolation not in ("none", "rife"):
                raise StudioError("Некорректные параметры экспорта.")
            if interpolation == "none" and fps != 24:
                raise StudioError("Для повышения плавности выберите RIFE; простое дублирование кадров отключено.")
            if fps != 24:
                from .rife import require
                require(self)
            if rtx:
                from .director_context import current
                from .rtx_native import verify_runtime
                verify_runtime(self.store.root)
            return self.launch(project, "export", self.export_worker, extra={"fps": fps, "interpolation": interpolation, 'rtx_upscale': rtx})

    def export_worker(self, job):
        from .exporter import assemble
        output = assemble(self, job)
        with self.store.lock:
            if self.cancel_events[job["id"]].is_set():
                self.finish(job, "cancelled", "Сборка отменена, исходные дубли сохранены.")
                return
            project = self.store.get(job["project_id"])
            project["exports"].append(output)
            project["status"] = "completed"
            if project.get('auto_film_chain'):
                project.pop('auto_film_chain', None)
                project['auto_film_mode']=True
            self.store.save(project, "export_ready")
            job['export_id'] = output['id']
            job['submitted'] = False
            self.persist_job(job)
        from .output_jobs import publish
        output_info = publish(self, job, export_id=output['id'])
        with self.store.lock:
            project = self.store.get(job['project_id'])
            record = next(e for e in project['exports'] if e['id'] == output['id'])
            record.update(output_info)
            self.store.save(project, 'output_saved')
            self.finish(job, "completed", "Фильм собран и полностью проверен декодированием.")

    def recover_unreadable_jobs(self, job_ids):
        """Release journal-less project locks, retaining media and accepted takes."""
        message = 'Журнал задания повреждён. Сохранённые результаты оставлены; повторите нужное действие. Автоматического продолжения нет.'
        for row in self.store.list() + self.store.list(trashed=True):
            if row.get('status') == 'corrupt':
                continue
            project = self.store.get(row['id'])
            orphaned = project.get('active_job_id') in job_ids
            changed = orphaned
            if orphaned:
                project['active_job_id'] = None
                project['status'] = 'interrupted'
            for scene in project.get('scenes', []):
                if scene.get('job_id') not in job_ids:
                    continue
                changed = True
                scene['job_id'] = None
                for take in scene['takes']:
                    if take.get('status') in ACTIVE and take.get('id') != scene.get('accepted_take_id'):
                        take.update(status='interrupted', error=message)
                scene['status'] = ('accepted' if scene.get('accepted_take_id') else
                                   'review' if any(t.get('status') == 'completed' for t in scene['takes']) else 'interrupted')
            if changed:
                project['notice'] = message
                self.store.save(project, 'unreadable_job_recovered')

    def recover(self):
        def resume(job,worker):
            thread=threading.Thread(target=self.run_worker,args=(job['id'],worker),daemon=True)
            self.workers[job['id']]=thread
            thread.start()
        closed_marker = self.store.root / 'runtime/desktop-closed.txt'
        forcibly_closed = closed_marker.is_file()
        for job in list(self.jobs.values()):
            retake = job.get('preview_retake')
            if isinstance(retake, dict) and (retake.get('state') in ('stopping', 'starting') or (retake.get('state') == 'started' and not retake.get('render_job_id'))):
                retake.update(state='failed', error='Studio перезапущена. Правка сохранена; запустите новое превью вручную.')
                self.persist_job(job)
            if job["status"] not in ACTIVE:
                continue
            job["recovery_count"] = job.get("recovery_count", 0) + 1
            job["recovered_at"] = now()
            self.persist_job(job)
            self.cancel_events[job["id"]] = threading.Event()
            if job["status"] == "cancelling" or job.get('preview_cancel_requested'):
                self.cancel_events[job["id"]].set()
            if job['kind'] in ('director', 'continuous_video', 'sweep') or job.get('director_parent'):
                self.cancel_events[job['id']].set()
                self.finish(job, 'interrupted', 'Автоматический режим прерван закрытием Studio. Все дубли сохранены; продолжение возможно только новым явным запуском.')
            elif forcibly_closed:
                self.cancel_events[job['id']].set()
                self.finish(job, 'interrupted', 'Окно Studio было закрыто: задание остановлено. Проект и готовые файлы сохранены; автоматического продолжения нет.')
            elif job.get('face_film'):
                self.finish(job, 'interrupted', 'Обработка лица в фильме прервана закрытием Studio. Исходник и готовые участки сохранены. Можно явно продолжить обработку.')
            elif job["kind"] == "render" and job.get("phase") == "post_render_review":
                self.finish(job, "interrupted", "Генерация H3 готова; сборка просмотра была прервана. Повторите только просмотр.")
            elif job["kind"] == "render" and job.get("engine_prompt_completed"):
                # Success was observed before a possible process exit. Finalize
                # the already written artifacts; never submit H3 again.
                resume(job,self.complete_take)
            elif job["kind"] == "render" and job.get("submitted"):
                # Reattach to the same prompt; no new sampling request.
                resume(job,self.monitor_render)
            elif job["kind"] == "export" and job.get("submitted"):
                resume(job,self.recover_export_worker)
            elif job['kind']=='render' and not job.get('submitted') and not job.get('submit_started_at') and job.get('render_snapshot'):
                thread=threading.Thread(target=self.run_worker,args=(job['id'],self.prepare_render_worker),daemon=True)
                self.workers[job['id']]=thread
                thread.start()
            else:
                self.finish(job, "interrupted", "Приложение было закрыто. Задание не перезапущено автоматически.")
        if forcibly_closed:
            closed_marker.unlink(missing_ok=True)
