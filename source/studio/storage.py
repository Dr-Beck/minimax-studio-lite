"""Atomic, versioned local projects; never accept client-owned render states."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from pathlib import Path


class StudioError(Exception):
    def __init__(self, message, status=400, **details):
        super().__init__(message)
        self.status = status
        self.details = details


def revision_error(project, supplied=None):
    if type(supplied) is not int:
        supplied = None
    return StudioError(f"Проект изменился. Переданная revision: {supplied}. Актуальная revision: {project['revision']}. Перечитайте проект и примените правку к текущим данным.",
                       409, code='revision_conflict', project_id=project['id'], supplied_revision=supplied, current_revision=project['revision'],
                       expected_revision=supplied, actual_revision=project['revision'],
                       next_action={'tool': 'studio_read', 'arguments': {'kind': 'project', 'project_id': project['id']}})


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def uid():
    return secrets.token_hex(12)


def atomic_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uid() + ".tmp")
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.flush()
            os.fsync(handle.fileno())
        for attempt in range(6):
            try:
                os.replace(temporary, path)
                break
            except PermissionError:
                # Windows scanners/readers can briefly hold the destination open.
                if os.name != 'nt' or attempt == 5:
                    raise
                time.sleep(.02 * (attempt + 1))
    finally:
        temporary.unlink(missing_ok=True)


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return copy.deepcopy(default)


def contained(root, relative):
    root = Path(root).resolve()
    path = (root / str(relative)).resolve()
    if not path.is_relative_to(root) or path == root:
        raise StudioError("Путь выходит за пределы проекта.", 403)
    return path


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", value):
        raise StudioError("Некорректный идентификатор.")
    return value


def legal_frames(seconds, context=0):
    import math
    return max(22, math.ceil((float(seconds) * 24 + int(context) - 5) / 17) * 17 + 5)


SCENE_FIELDS = {"seed_mode", "face_refine", "steps", "generation", "title", "description", "prompt", "duration", "seed", "attention", "quality", "continuity", "context_frames", "feedback", "control_card", "continuity_guide", "generation_mode", "keyframe_model", "memory_source", "location"}
PROJECT_FIELDS = {"title", "idea", "scene_count", "scene_duration", "duration_mode", "total_duration", "aspect_ratio", "resolution_mp", "story_bible", "notes", "plan", "output_processing", "reference_workspace"}


def editable_values(project):
    """Content accepted by user-facing controls, independent of job bookkeeping."""
    return ({key: project.get(key) for key in PROJECT_FIELDS},
            [{key: scene.get(key) for key in SCENE_FIELDS} for scene in project.get('scenes', [])])


def idea_title(idea):
    """A useful draft name before the writer supplies a film title."""
    text = ' '.join(str(idea or '').split()).strip()
    if not text:
        return 'Новый проект'
    text = re.split(r'(?<=[.!?…])\s+', text, maxsplit=1)[0]
    if len(text) > 70:
        shortened = text[:70].rsplit(' ', 1)[0]
        text = (shortened if len(shortened) >= 20 else text[:70]).rstrip(' ,;:.-') + '…'
    return text


def folder_name(title):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', str(title or 'Новый проект'))[:70].strip(' .') or 'Новый проект'
    if name.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))}:
        name = 'Проект ' + name
    return name


def available_folder(base, title):
    name = folder_name(title)
    folder = base / name
    number = 2
    while folder.exists():
        folder = base / f'{name} ({number})'
        number += 1
    return folder


def new_scene(index, duration=10):
    return {"id": uid(), "index": index, "title": f"Сцена {index + 1}", "description": "", "prompt": "", "duration": duration,
            "seed": secrets.randbelow(2**53), "attention": "sla", "quality": "final", "continuity": "none" if index == 0 else "extender", "context_frames": 22,
            "status": "draft", "takes": [], "accepted_take_id": None, "feedback": "", "control_card": {}, "job_id": None,
            "generation_mode": "standard", "keyframe_model": "fl2va", "media": {},
            "generation": {"extra_lora":"", "extra_lora_strength":1.0}}


def validate_scene(scene):
    from .scene_memory import validate_options as validate_memory
    validate_memory(scene)
    from .seed_options import validate
    validate(scene.get("seed"), scene.get("seed_mode", "fixed"))
    if type(scene.get("face_refine", False)) is not bool:
        raise StudioError("faceRefine должен быть включён или выключен.")
    from .generation_options import validate_options
    validate_options(scene)
    from .media_inputs import MODES, SLOTS, validate_asset
    if scene.get("generation_mode", "standard") not in MODES:
        raise StudioError("Неизвестный режим создания сцены.")
    if scene.get("keyframe_model", "fl2va") not in ("fl2va", "ref2va"):
        raise StudioError("Выберите FL2VA или Ref2VA для кадров.")
    media = scene.get("media", {})
    if not isinstance(media, dict) or any(slot not in SLOTS for slot in media):
        raise StudioError("Некорректные слоты медиа сцены.")
    for slot, asset in media.items():
        if asset is not None:
            validate_asset(asset, "video" if slot == "source_video" else "image")
    for key in ("title", "description", "prompt", "feedback"):
        if not isinstance(scene.get(key, ""), str) or len(scene.get(key, "")) > 60000:
            raise StudioError(f"Некорректное поле сцены: {key}.")
    if scene.get("attention") not in ("sla", "sage", "comfy_kitchen"):
        raise StudioError("Attention должен быть SLA, Sage или Comfy Kitchen.")
    if scene.get("quality") not in ("draft", "final"):
        raise StudioError("Режим должен быть draft или final.")
    if scene.get("continuity") not in ("none", "guide", "masked_av", "extender"):
        raise StudioError("Неизвестный режим продолжения.")
    if type(scene.get("seed")) is not int or not 0 <= scene["seed"] < 2**53:
        raise StudioError("Seed должен быть целым числом от 0 до 9007199254740991.")
    if type(scene.get("duration")) not in (int, float) or not 2 <= scene["duration"] <= 15:
        raise StudioError("Длительность одной H3-сцены: от 2 до 15 секунд.")
    if scene.get("context_frames") not in (5, 22, 39, 56):
        raise StudioError("Контекст: 5, 22, 39 или 56 кадров.")
    if not isinstance(scene.get("control_card"), dict):
        raise StudioError("Карточка сцены должна быть структурированным объектом.")


class Store:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.data = self.root / "data"
        self.projects = self.data / "projects"
        self.named_projects = self.root / "Output"
        self.legacy_named_projects = self.root / "Проекты"
        self.lock = threading.RLock()
        self.projects.mkdir(parents=True, exist_ok=True)
        contained(self.root, 'Input').mkdir(exist_ok=True)

    def project_dir(self, project_id):
        pid=identifier(project_id)
        legacy=self.projects/pid
        if (legacy/'project.json').is_file():return legacy
        for base in (self.named_projects, self.legacy_named_projects):
            contained(self.root, base.name)
            for file in base.glob('*/project.json'):
                try:
                    value = read_json(file)
                    if isinstance(value, dict) and value.get('id') == pid:
                        if file.parent.is_symlink() or getattr(file.parent, 'is_junction', lambda: False)() or not file.resolve().is_relative_to(base.resolve()):
                            raise StudioError('Папка проекта заменена ссылкой.', 403)
                        return file.parent
                except (ValueError, OSError):
                    continue
        from .character_library import find
        return find(self.root,pid) or legacy

    def get(self, project_id):
        with self.lock:
            try:
                value = read_json(self.project_dir(project_id) / "project.json")
            except (ValueError, UnicodeDecodeError) as exc:
                raise StudioError("Файл проекта повреждён. Сохраните папку проекта и восстановите её из резервной копии; остальные проекты доступны.", 409) from exc
            if value is None:
                raise StudioError("Проект не найден.", 404)
            return value

    def list(self, trashed=False, public=False):
        with self.lock:
            rows = []
            internal_ids = set()
            from .character_library import NAME
            for path in [*self.projects.glob("*/project.json"), *self.named_projects.glob("*/project.json"), *self.legacy_named_projects.glob("*/project.json"), *(self.root/NAME).glob('*/project.json')]:
                try:
                    project = read_json(path)
                    if public:
                        if isinstance(project.get('motion_story_source'), dict):
                            internal_ids.add(project.get('id'))
                        for scene in project.get('scenes', []):
                            motion = scene.get('motion') or {}
                            for film in [motion.get('story_film'), *(motion.get('story_film_history') or [])]:
                                if not isinstance(film, dict):
                                    continue
                                for segment in film.get('segments', []):
                                    if not isinstance(segment, dict):
                                        continue
                                    internal_ids.add(segment.get('child_project_id'))
                                    internal_ids.update(a.get('child_project_id') for a in segment.get('attempts', []) if isinstance(a, dict))
                    if bool(project.get('trashed_at')) != trashed:
                        continue
                    rows.append({key: project.get(key) for key in ("id", "title", "idea", "updated_at", "created_at", "status", "aspect_ratio", "revision")}
                                | {"scene_count": len(project.get("scenes", [])), "accepted_count": sum(bool(s.get("accepted_take_id")) for s in project.get("scenes", []))})
                    if len(project.get('scenes', [])) == 1 and project.get('workspace') not in ('audio', 'clip_edit'):
                        from .single_film import add_single_films, available_single_film
                        snapshot=copy.deepcopy(project)
                        add_single_films(snapshot, path.parent)
                        rows[-1]['single_film_ready']=available_single_film(snapshot, path.parent)
                    if project.get('workspace'):
                        rows[-1]['workspace'] = project['workspace']
                    if public:
                        for index, scene in enumerate(project.get('scenes', [])):
                            motion = scene.get('motion') or {}
                            films = [motion.get('story_film'), *reversed(motion.get('story_film_history') or [])]
                            film = next ( (f for f in films if isinstance(f, dict) and f.get('status') == 'completed' and f.get('output_url')), None)
                            if film:
                                rows[-1]['motion_film'] = {'scene_index': index, 'output_url': film['output_url']}
                                if rows[-1]['status'] == 'draft':
                                    rows[-1]['status'] = 'motion_completed'
                                break
                except (ValueError, OSError, TypeError, AttributeError):
                    rows.append({"id": path.parent.name, "title": "Повреждённый проект — проверьте history", "status": "corrupt"})
            return sorted((row for row in rows if not public or row.get('id') not in internal_ids), key=lambda x: x.get("updated_at") or "", reverse=True)

    def set_trashed(self, project_id, revision, trashed):
        with self.lock:
            project = self.get(project_id)
            if revision != project['revision']:
                raise StudioError('Проект изменился. Обновите список и повторите.', 409)
            if project.get('active_job_id'):
                raise StudioError('Сначала дождитесь завершения или остановки задания проекта.', 409)
            if trashed:
                for child_id in project.get('clip_editor', {}).get('extensions', []):
                    try: child = self.get(child_id)
                    except StudioError: continue
                    if (child.get('clip_extension_parent', {}).get('project_id') == project_id and
                            (child.get('clip_extension_preparation') == 'copying' or child.get('active_job_id'))):
                        raise StudioError('Дождитесь копирования или завершения расширения видео.', 409)
            if not trashed:
                # Cancel before publishing restore. A crash between these two
                # writes can only leave a trashed project without a request.
                from .deferred_deletion import location
                location(self.root,project_id).unlink(missing_ok=True)
            project['trashed_at'] = now() if trashed else None
            self.save(project, 'project_trashed' if trashed else 'project_restored')
            return {'id': project_id, 'trashed': trashed}

    def prepare_create(self, payload):
        """Build a validated new project without publishing it."""
        if isinstance(payload.get('generation'), dict) and payload['generation'].get('pipeline') == 'deno_7_1':
            raise StudioError('Для новых видео доступен стандартный метод генерации.')
        from .duration_plan import normalize
        payload, duration_plan = normalize(payload)
        count = payload.get("scene_count", 4)
        duration = payload.get("scene_duration", 10)
        if type(count) is not int or not 1 <= count <= 60:
            raise StudioError("Выберите от 1 до 60 сцен.")
        if type(duration) not in (int, float) or not 2 <= duration <= 15:
            raise StudioError("Длительность сцены должна быть от 2 до 15 секунд.")
        project = {"id": uid(), "title": "Новый фильм", "idea": "", "scene_count": count, "scene_duration": duration, "aspect_ratio": "16:9",
                   "story_bible": "", "plan": "", "notes": "", "references": [], "scenes": [new_scene(i, duration) for i in range(count)],
                   "created_at": now(), "updated_at": now(), "revision": 0, "status": "draft", "plan_approved": False, "exports": [], "active_job_id": None}
        for scene in project['scenes']:
            scene['seed_mode'] = payload.get('seed_mode', 'fixed')
            scene['seed'] = payload.get('seed', scene['seed'])
            scene['face_refine'] = payload.get('face_refine', True)
            scene['steps'] = payload.get('steps')
            from .generation_options import validate_options
            validate_options({'steps': scene['steps'], 'generation': payload.get('generation', {})})
            scene['generation'].update(copy.deepcopy(payload.get('generation', {})))
        for key in PROJECT_FIELDS:
            if key in payload:
                project[key] = copy.deepcopy(payload[key])
        if duration_plan:
            for scene, seconds in zip(project['scenes'], duration_plan['durations']):
                scene.update(duration=seconds, duration_custom=True)
        if isinstance(project.get('title'), str) and len(project['title']) > 120:
            raise StudioError('Название проекта не должно быть длиннее 120 символов.')
        self.validate_project(project)
        with self.lock:
            project['auto_title'] = not bool(str(payload.get('title', '')).strip())
            project['title'] = self.unique_title(project['title'] if not project['auto_title'] else idea_title(project.get('idea')))
            return project

    def create(self, payload):
        with self.lock:
            request_id = payload.get('request_id')
            if request_id is None:
                return self.save(self.prepare_create(payload), "create")
            if not isinstance(request_id, str) or not re.fullmatch(r'[A-Za-z0-9-]{1,80}', request_id):
                raise StudioError('Некорректный идентификатор запроса.')
            digest = hashlib.sha256(request_id.encode('utf-8')).hexdigest()
            fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False,
                                                   separators=(',', ':')).encode('utf-8')).hexdigest()
            receipt_path = self.data / 'private' / 'create-requests' / (digest + '.json')
            receipt = read_json(receipt_path)
            if receipt:
                if receipt.get('fingerprint') != fingerprint:
                    raise StudioError('Этот запрос создания уже использован с другими параметрами.', 409, code='create_request_closed')
                project_id = receipt['project_id']
                candidate = None
                folder = receipt.get('folder')
                if folder:
                    location = contained(self.root, folder) / 'project.json'
                    try:
                        candidate = read_json(location)
                    except (ValueError, OSError):
                        candidate = None
                    if not isinstance(candidate, dict) or candidate.get('id') != project_id:
                        candidate = None
                if candidate is None:
                    try: candidate = self.get(project_id)
                    except StudioError as exc:
                        if exc.status != 404: raise
                if candidate is not None:
                    if candidate.get('trashed_at'):
                        raise StudioError('Созданный этим запросом проект находится в корзине.', 409, code='create_request_closed')
                    if not receipt.get('complete') or not folder:
                        receipt.update(complete=True, folder=str(self.project_dir(project_id).relative_to(self.root)))
                        atomic_json(receipt_path, receipt)
                    return candidate
                if receipt.get('complete'):
                    raise StudioError('Созданный этим запросом проект больше недоступен.', 409, code='create_request_closed')
            else:
                project_id = digest[:24]
                receipt = {'fingerprint': fingerprint, 'project_id': project_id, 'complete': False}
                atomic_json(receipt_path, receipt)
            project = self.prepare_create(payload)
            project['id'] = project_id
            project['_create_request_id'] = request_id
            project = self.save(project, "create")
            receipt.update(complete=True, folder=str(self.project_dir(project_id).relative_to(self.root)))
            atomic_json(receipt_path, receipt)
            return project

    def unique_title(self, title, project_id=None):
        """Called under Store.lock so simultaneous writer replies cannot collide."""
        base = ' '.join(str(title).split())[:120].strip() or 'Новый проект'
        used = {str(p.get('title', '')).casefold() for p in self.list() + self.list(trashed=True)
                if p['id'] != project_id}
        candidate, number = base, 2
        while candidate.casefold() in used:
            suffix = f' · {number}'
            candidate = base[:120-len(suffix)] + suffix
            number += 1
        return candidate

    @staticmethod
    def validate_project(project):
        from .media_inputs import validate_references
        validate_references(project.get("references", []))
        if 'reference_workspace' in project and type(project['reference_workspace']) is not bool:
            raise StudioError('Некорректный режим референсов.')
        for key in ("title", "idea", "notes", "story_bible"):
            if not isinstance(project.get(key), str) or len(project[key]) > 100000:
                raise StudioError(f"Некорректное поле: {key}.")
        from .resolution import aspect_pair
        from .output_processing import validate as validate_output
        validate_output(project.get('output_processing'))
        aspect_pair(project['aspect_ratio'])
        if 'resolution_mp' in project:
            from .resolution import dimensions
            dimensions(project['aspect_ratio'], project['resolution_mp'])
        for scene in project["scenes"]:
            validate_scene(scene)

    def save(self, project, reason):
        with self.lock:
            folder = self.project_dir(project["id"])
            if not (folder / 'project.json').exists():
                folder = available_folder(self.named_projects, project.get('title'))
            current = folder / "project.json"
            previous = read_json(current)
            if (previous and previous.get('title') != project.get('title') and reason in ('user_edit', 'plan_ready')
                    and folder.parent == self.named_projects and (reason=='plan_ready' or not project.get('active_job_id'))):
                destination = available_folder(self.named_projects, project.get('title'))
                try:
                    from .project_layout import has_linked_source, remap_saved_paths
                    if not has_linked_source(self, folder):
                        folder.rename(destination)
                        remap_saved_paths(project, folder, destination)
                        folder, current = destination, destination / 'project.json'
                except OSError:
                    # A title edit remains usable even if Explorer temporarily holds the folder.
                    pass
            # Worker bookkeeping does not edit the screenplay. Keep its clock
            # separate, while real writer replies and user edits still conflict.
            runtime_change = reason.endswith('_queued') or reason.startswith('job_') or reason in {
                'render_started', 'render_preflight', 'take_ready', 'output_saved', 'boundary_review_failed',
                'boundary_review_ready', 'reconnect', 'export_ready', 'postprocess_ready',
                'postprocess_output_saved', 'take_reassembled', 'video_start_deferred',
                'prompt_render_deferred', 'rewrite_render_deferred', 'continue_deferred'}
            # Queueing can also persist controls (including a resolved random
            # seed). Only unchanged content may keep the optimistic edit clock.
            if previous and runtime_change:
                runtime_change = editable_values(previous) == editable_values(project)
            if previous and not runtime_change:
                atomic_json(folder / "history" / f"{previous['revision']:06d}.json", previous)
            project["revision"] = int(project.get("revision", 0)) + (0 if previous and runtime_change else 1)
            project['state_revision'] = int((previous or {}).get('state_revision', 0)) + 1
            project["updated_at"] = now()
            project["last_change"] = reason
            atomic_json(current, project)
            if reason in ('take_ready', 'take_reassembled', 'export_ready', 'face_film_ready', 'project_trashed', 'project_restored'):
                from .results_gallery import sync_project_if_enabled
                sync_project_if_enabled(self, project)
            if project.get('workspace')=='refmod':
                from .character_library import write_info
                write_info(folder,project)
            return copy.deepcopy(project)

    def update(self, project_id, payload, *, feedback_kind='instruction'):
        with self.lock:
            if "references" in payload or "media" in payload:
                raise StudioError("Медиа назначаются только через загрузку и удаление назначения.")
            project = self.get(project_id)
            if payload.get("revision") != project["revision"]:
                raise revision_error(project, payload.get('revision'))
            if 'notes' in payload:
                from .prompt_state import upgrade_reference_bindings
                upgrade_reference_bindings(project)
            before = copy.deepcopy(project)
            from .duration_plan import normalize
            payload, duration_plan = normalize(payload, project)
            if 'title' in payload and payload['title'] != project['title']:
                if not isinstance(payload['title'], str):
                    raise StudioError('Название должно быть текстом.')
                if len(payload['title']) > 120:
                    raise StudioError('Название проекта не должно быть длиннее 120 символов.')
                payload = dict(payload)
                project['auto_title'] = not bool(payload['title'].strip())
                payload['title'] = self.unique_title(payload['title'], project_id)
            if 'aspect_ratio' in payload:
                project['_agent_source_aspect'] = False
            from .prompt_state import state as prompt_state
            pending = before.get('pending_extension', {})
            prefix = pending.get('plan_prefix')
            tail_only = (isinstance(prefix,str) and isinstance(payload.get('plan'),str)
                         and payload['plan'].startswith(prefix+'\n\n')
                         and all(payload.get(k,before.get(k))==before.get(k) for k in ('idea','story_bible','aspect_ratio','scene_duration','references'))
                         and not payload.get('scenes'))
            preserved_prompts = [i for i in range(pending.get('start',0)) if prompt_state(before,i)=='ready'] if tail_only else []
            bind_prompts = []
            media_changed = []
            for key in PROJECT_FIELDS:
                if key in payload:
                    project[key] = copy.deepcopy(payload[key])
            if 'plan' in payload:
                project['_plan_author'] = 'user'
                project['_manual_plan'] = copy.deepcopy(payload['plan'])
            if "scenes" in payload:
                incoming = payload["scenes"]
                if not isinstance(incoming, list) or not 1 <= len(incoming) <= len(project['scenes']):
                    raise StudioError("Изменения должны относиться к существующим сценам.")
                changed = []
                seen = set()
                for patch in incoming:
                    if not isinstance(patch, dict) or "media" in patch or "references" in patch:
                        raise StudioError("Медиа сцены назначаются только через загрузку и удаление назначения.")
                    i = patch.get("index")
                    if 'id' in patch:
                        found = next((n for n, s in enumerate(project['scenes']) if s['id'] == patch['id']), None)
                        if found is None or i is not None and i != found:
                            raise StudioError('Сцена id не найдена или не соответствует index.', 409,
                                              current_revision=project['revision'], project_id=project['id'])
                        i = found
                    if type(i) is not int or not 0 <= i < len(project["scenes"]) or i in seen:
                        raise StudioError("Некорректный индекс изменения сцены.")
                    seen.add(i)
                    scene = project["scenes"][i]
                    original = copy.deepcopy(scene)
                    incoming_generation = patch.get('generation')
                    if (isinstance(incoming_generation, dict) and incoming_generation.get('pipeline') == 'deno_7_1'
                            and (original.get('generation') or {}).get('pipeline') != 'deno_7_1'):
                        raise StudioError('Метод 7+1 сохранён только для существующих сцен; выберите стандартный метод.')
                    for key in SCENE_FIELDS:
                        if key in patch:
                            scene[key] = copy.deepcopy(patch[key])
                    for key in ('title', 'description', 'control_card'):
                        if key in patch:
                            scene.setdefault('_staging_authors', {})[key] = 'user'
                            scene.setdefault('_manual_staging', {})[key] = copy.deepcopy(patch[key])
                    if 'duration' in patch:
                        scene['duration_custom'] = abs(float(scene['duration']) - float(project['scene_duration'])) > 1e-9
                    if any(k in patch and scene.get(k) != original.get(k) for k in ('generation_mode', 'continuity', 'context_frames')):
                        scene.pop('continuous_endpoint', None)
                        scene.pop('continuous_boundary_reference', None)
                    if any(scene.get(k, default) != original.get(k, default)
                           for k, default in (('memory_source', 'auto'), ('location', ''))):
                        scene.pop('scene_memory', None)
                        if scene.get('prompt'):
                            scene['prompt_stale'] = True
                    if (scene.get("generation_mode", "standard") != original.get("generation_mode", "standard") or
                            scene.get("keyframe_model", "fl2va") != original.get("keyframe_model", "fl2va")):
                        media_changed.append(i)
                    if "continuity_guide" in patch or "feedback" in patch:
                        text = patch.get("continuity_guide", patch.get("feedback", ""))
                        if not isinstance(text, str) or len(text) > 20000:
                            raise StudioError("Замечание должно быть текстом до 20000 символов.")
                        scene["continuity_guide"] = scene["feedback"] = text
                        if text != (original.get("continuity_guide") or original.get("feedback", "")):
                            scene.setdefault("feedback_history", []).append({"id": uid(), "text": text,
                                "created_at": now(), "take_id": scene.get("accepted_take_id"), "kind": feedback_kind})
                            scene['feedback_pending'] = bool(text.strip())
                    if scene["prompt"] != original["prompt"]:
                        scene['feedback_pending'] = False
                    if scene["prompt"] != original["prompt"] or patch.get("confirm_prompt") is True:
                        bind_prompts.append(i)
                    # Render controls and the editable H3 prompt describe a future
                    # take. Existing accepted media keeps its immutable request
                    # snapshot and screenplay approval. Only story structure edits
                    # invalidate the approved chain.
                    if any(scene.get(k) != original.get(k) for k in {"title", "description", "duration", "control_card"}):
                        changed.append(i)
                if changed:
                    self.invalidate(project, min(changed))
            if project["scene_count"] != len(project["scenes"]):
                count = project["scene_count"]
                if type(count) is not int or not 1 <= count <= max(60, len(project['scenes'])):
                    raise StudioError("Для новых сцен используйте «Продолжить фильм».")
                if any(s["takes"] for s in project["scenes"]):
                    raise StudioError("После съёмки нельзя менять число сцен: создайте другой проект.", 409)
                additions = [new_scene(i, project["scene_duration"]) for i in range(len(project["scenes"]), count)]
                from .generation_options import profile_key
                template = project['scenes'][-1]
                for scene in additions:
                    scene['face_refine'] = template.get('face_refine', False)
                    if profile_key(scene) == profile_key(template):
                        for key in ('quality', 'attention', 'steps', 'generation'):
                            if key in template:
                                scene[key] = copy.deepcopy(template[key])
                from .refmods import inherit_cast
                inherit_cast(project, additions)
                project["scenes"] = (project["scenes"] + additions)[:count]
            if before["scene_duration"] != project["scene_duration"] or (before.get('duration_mode') == 'total' and project.get('duration_mode') == 'scenes'):
                for scene in project["scenes"]:
                    if before.get('duration_mode') == 'total' and project.get('duration_mode') == 'scenes':
                        scene['duration_custom'] = False
                    if not scene.get('duration_custom'):
                        scene["duration"] = project["scene_duration"]
                self.invalidate(project, 0)
            if duration_plan:
                for scene, seconds in zip(project['scenes'], duration_plan['durations']):
                    scene.update(duration=seconds, duration_custom=True)
                self.invalidate(project, 0)
            if any(before.get(k) != project.get(k) for k in ("idea", "story_bible", "references", "plan")):
                self.invalidate(project, pending['start'] if tail_only else 0)
            self.validate_project(project)
            from .prompt_state import bind
            for i in preserved_prompts:
                bind(project,i,'preserved_before_extension')
            for i in media_changed:
                self.invalidate_media_prompt(project, i)
            for i in bind_prompts:
                if project["scenes"][i]["prompt"].strip():
                    bind(project, i, "manual")
            from .prompt_state import preserve_technical_changes
            preserve_technical_changes(before, project)
            return self.save(project, "user_edit")

    @staticmethod
    def invalidate_media_prompt(project, index=None):
        # New input choices describe future takes, never revoke accepted media.
        if project.get('workspace') == 'clip_edit':
            editor = project['clip_editor']
            agreement = editor.get('agreement')
            if agreement and agreement.get('ready') and not agreement.get('question'):
                # Preserve the requested edit, but rebuild its prompt for new
                # reference inputs on the next explicit Apply action.
                editor['reference_agreement'] = copy.deepcopy(agreement)
            editor['agreement'] = None
            editor.pop('prepared_prompt', None)
        scenes = project["scenes"] if index is None else [project["scenes"][index]]
        for scene in scenes:
            scene.pop("prompt_binding", None)
            if scene.get("prompt", "").strip():
                scene["prompt_stale"] = True

    def media_project(self, project_id, revision):
        """Caller holds lock across validation, asset preparation and save."""
        project = self.get(project_id)
        if type(revision) is not int or revision != project["revision"]:
            raise revision_error(project, revision)
        if project.get('workspace') == 'clip_edit' and project.get('trashed_at'):
            raise StudioError('Сначала восстановите ролик из корзины.', 409)
        from .prompt_state import upgrade_reference_bindings
        upgrade_reference_bindings(project)
        return project

    def remove_media(self, project_id, revision, *, scene_index=None, slot=None, asset_id=None):
        from .media_inputs import SLOTS
        with self.lock:
            project = self.media_project(project_id, revision)
            if project.get('workspace') == 'clip_edit' and (scene_index is not None or slot is not None):
                raise StudioError('В правке участка доступны только фотографии-референсы.', 409)
            if scene_index is not None:
                if type(scene_index) is not int or not 0 <= scene_index < len(project["scenes"]) or slot not in SLOTS:
                    raise StudioError("Некорректная сцена или слот медиа.")
                project["scenes"][scene_index].setdefault("media", {}).pop(slot, None)
                if slot == 'last_frame':
                    project['scenes'][scene_index].pop('continuous_endpoint', None)
                self.invalidate_media_prompt(project, scene_index)
            else:
                identifier(asset_id)
                asset = next((a for a in project["references"] if a["id"] == asset_id), None)
                if asset is None:
                    raise StudioError("Референс не найден.", 404)
                project["references"] = [a for a in project["references"] if a["id"] != asset_id]
                scope = asset.get('reference_scene_id') or asset.get('motion_scene_id')
                if not scope:
                    self.invalidate_media_prompt(project)
                else:
                    for index, scene in enumerate(project['scenes']):
                        if scene['id'] == scope:
                            self.invalidate_media_prompt(project, index)
            return self.save(project, "media_unassigned")

    @staticmethod
    def invalidate(project, start):
        project["plan_approved"] = False
        project["status"] = "draft"
        for scene in project["scenes"][start:]:
            scene.pop('scene_memory', None)
            if scene.get("prompt", "").strip():
                scene["prompt_stale"] = True
            scene["accepted_take_id"] = None
            scene["status"] = "stale" if scene["takes"] else "draft"
            for take in scene["takes"]:
                take["stale"] = True
        for output in project["exports"]:
            output["stale"] = True
