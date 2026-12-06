"""Read-only Comfy websocket telemetry; queue/history remain completion authority."""
from __future__ import annotations

import json
import math
from urllib.parse import urlsplit, urlunsplit

from .storage import now, read_json

STAGES = {
    "UNETLoader": "Загрузка видеомодели", "CLIPLoader": "Загрузка текстовой модели",
    "StudioH3CLIPLoader": "Загрузка текстово-визуальной модели на GPU",
    "StudioCLIPLoader": "Загрузка текстово-визуальной модели на выбранную GPU",
    "CLIPTextEncode": "Обработка промпта", "VAELoader": "Загрузка кодировщика",
    "StudioFaceLoad": "Поиск лица и референса", "H3FaceTrackCrop": "Отслеживание лица",
    "H3FaceStitch": "Возвращаем лицо в кадр", "StudioFaceSave": "Сохранение лица",
    "StudioFacePad": "Подготовка кадров лица", "H3InjectVideoLatent": "Подготовка движения лица",
    "H3PerFrameDenoise": "Настройка рефайна лица",
    "KSampler": "Генерация видео", "SamplerCustomAdvanced": "Генерация видео",
    "VAEDecode": "Декодирование видео", "StudioContinuation": "Подготовка продолжения",
    "StudioSaveTake": "Сохранение видео и контекста", "FrameInterpolate": "Повышение плавности RIFE",
    "StudioLoadTake": "Чтение исходного дубля", "StudioSaveInterpolated": "Сохранение плавного видео",
    "MiniMaxH3ReferenceToVideo": "Обработка промпта и референсов", "StudioStrictH3ReferenceToVideo": "Обработка промпта и референсов", "VAEDecodeAudio": "Декодирование звука",
    "LoraLoaderModelOnly": "Подключение ускоряющей модели", "H3SLAAttention": "Настройка attention",
    "MiniMaxH3SigmaShift": "Подготовка генератора", "FrameInterpolationModelLoader": "Загрузка RIFE",
}


def reduce_event(job, event, graph):
    """Never apply another prompt's progress or infer an overall percentage."""
    data = event.get("data", {})
    if not isinstance(data, dict) or data.get("prompt_id") != job.get("prompt_id"):
        return False
    kind = event.get("type")
    if kind == 'studio_recovery_model_hash':
        node = str(data.get('node'))
        if job.get('engine_error') or graph.get(node, {}).get('class_type') not in ('UNETLoader', 'LoraLoaderModelOnly'):
            return False
        stage = 'Проверка модели для восстановления — первое чтение может занять время'
        job.update(stage=stage, message=stage, node_id=node, progress=None, step=None, steps=None,
                   progress_updated_at=now(), telemetry='connected')
        return True
    if kind == 'studio_deno_memory':
        if job.get('engine_error'):
            return False
        node = graph.get(str(data.get('node')), {})
        automatic = any(n.get('class_type') == 'StudioDenoAutoMemory' for n in graph.values())
        if not automatic or node.get('class_type') not in ('StudioDenoAutoMemory', 'SamplerCustomAdvanced') or data.get('mode') not in ('accelerated', 'economical'):
            return False
        job['memory_optimization'] = {k: data[k] for k in ('mode', 'phase', 'reason', 'policy', 'total_bytes', 'available_budget_bytes') if k in data}
        job['progress_updated_at'] = now()
        return True
    if kind == 'execution_error':
        from .user_errors import render_failure
        error = {k: data.get(k) for k in ('exception_type', 'exception_message', 'node_id', 'node_type')}
        message, details = render_failure({'status': {'messages': [['execution_error', error]]}})
        job.update(engine_error=error, error_details=details, engine_error_at=now(),
                   message=message + ' Ожидаем завершения задания движка.',
                   stage='Ошибка движка', progress=None, step=None, steps=None,
                   progress_updated_at=now(), telemetry='connected')
        return True
    if job.get('engine_error'):
        return False
    if kind == "progress_state":
        active = [v for v in data.get("nodes", {}).values() if v.get("state") == "running"]
        if not active:
            return False
        item = active[-1]
        data = {**item, "node": item.get("display_node_id", item.get("node_id"))}
        kind = "progress"
    if kind not in ("executing", "progress"):
        return False
    node = data.get("node")
    if node is None:
        job.update(stage="Проверка результата", node_id=None, node_title=None, progress=None, step=None, steps=None, progress_updated_at=now())
        return True
    node = str(node)
    spec = graph.get(node, {})
    cls = spec.get("class_type", node)
    if cls in ('SamplerCustomAdvanced', 'KSampler') and job.get('phase') != 'face_refine':
        job['sampling_started'] = True
    title = spec.get("_meta", {}).get("title") or cls
    stage = STAGES.get(cls, "Обработка: " + title)
    if job.get("phase") == "face_refine" and cls == "SamplerCustomAdvanced": stage = "Рефайн лица"
    previous = (job.get('node_id'), job.get('step'), job.get('steps'), job.get('stage'))
    previous_stamp = job.get('progress_updated_at')
    job.update(node_id=node, node_title=title, stage=stage, progress_scope="node",
               progress=None, step=None, steps=None, progress_updated_at=now(), telemetry="connected")
    if kind == "progress":
        value, maximum = data.get("value"), data.get("max")
        if (isinstance(value, (int, float)) and isinstance(maximum, (int, float))
                and math.isfinite(value) and math.isfinite(maximum) and maximum > 0):
            job.update(step=value, steps=maximum, progress=max(0, min(1, value / maximum)))
            # Small audit trail survives the following decode/save stage.
            observed = job.setdefault("observed_node_progress", {})
            observed[node] = {"node_title": title, "step": value, "steps": maximum}
    if previous == (job.get('node_id'), job.get('step'), job.get('steps'), job.get('stage')) and previous_stamp:
        job['progress_updated_at'] = previous_stamp
    if job.get("status") != "cancelling":
        job["message"] = stage
    return True


def client_for(service):
    for job in service.jobs.values():
        if job.get("status") in ("queued", "running", "cancelling") and job.get("submitted"):
            return job.get("client_id", "minimax-studio")  # Existing pre-upgrade queue entries.
    return service.client_id


def graph_for(service,job):
    if job.get('kind') != 'render' or job.get('phase') == 'face_refine':
        return job.get('progress_graph',{})
    folder=service.store.project_dir(job['project_id'])
    path=folder/'refmod-workflow.json' if job.get('refmod') else folder/'takes'/job['take_id']/'workflow.json'
    return read_json(path) or {}


def listen(service):
    # The dependency is bundled inside runtime/vendor, never installed globally.
    from websockets.sync.client import connect
    last_error = None
    while not service.closing.is_set():
        try:
            endpoint = service.settings.get()["comfy_url"]
            parts = urlsplit(endpoint)
            with service.store.lock:
                client_id = client_for(service)
            url = urlunsplit(("wss" if parts.scheme == "https" else "ws", parts.netloc,
                              parts.path.rstrip("/") + "/ws", "clientId=" + client_id, ""))
            with connect(url, open_timeout=3, close_timeout=1, max_size=8 * 1024 * 1024,
                         compression=None, proxy=None) as ws:
                last_error = None
                while not service.closing.is_set():
                    if service.settings.get()["comfy_url"] != endpoint:
                        break
                    with service.store.lock:
                        if client_for(service) != client_id:
                            break
                    try:
                        raw = ws.recv(timeout=1)
                    except TimeoutError:
                        continue
                    if not isinstance(raw, str):
                        continue  # Image previews are not progress.
                    event = json.loads(raw)
                    with service.store.lock:
                        for job in service.jobs.values():
                            if job.get("status") not in ("running", "queued", "cancelling") or not job.get("submitted"):
                                continue
                            graph = graph_for(service,job)
                            if reduce_event(job, event, graph):
                                service.persist_job(job)
        except Exception as exc:
            # A lost telemetry socket must not cancel or resubmit generation.
            try:
                import traceback
                root = getattr(getattr(service, 'store', None), 'root', None)
                # A stopped engine normally refuses localhost connections.
                # Keep the first unexpected failure until the connection recovers.
                signature = (type(exc), str(exc))
                if root and not isinstance(exc, ConnectionRefusedError) and signature != last_error:
                    last_error = signature
                    log = root / 'runtime/logs/progress.log'
                    log.parent.mkdir(parents=True, exist_ok=True)
                    with log.open('a', encoding='utf-8') as handle:
                        handle.write(traceback.format_exc() + '\n')
            except (OSError, AttributeError):
                pass
            with service.store.lock:
                for job in service.jobs.values():
                    if job.get("status") in ("running", "queued", "cancelling") and job.get("submitted"):
                        job.update(telemetry="reconnecting", progress=None, step=None, steps=None,
                                   stage="Восстанавливается связь с прогрессом", node_title=None, node_id=None)
            service.closing.wait(3)
