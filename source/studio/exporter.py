"""Final assembly delegates to the portable copy of the canonical QC wrapper."""
from __future__ import annotations

import json
import subprocess
import uuid

from .engine import local_environment
from .assembly_plan import accepted_sources, continuous_anchors, pcm_concat_plan
from .storage import StudioError, atomic_json, read_json


def assemble(service, job):
    project = service.store.get(job["project_id"])
    folder = service.store.project_dir(project["id"])
    exports = folder / "exports"
    # Validate the entire chain before any RIFE/GPU request or output creation.
    sources = accepted_sources(project, folder)
    if job['interpolation'] == 'rife' and any(s['meta'].get('full_source_preserved') for s in sources):
        raise StudioError('Для видео с добавленным началом/концом выберите сборку 24 fps без RIFE. Исходник и генерация сохранены.', 409)
    exports.mkdir(parents=True, exist_ok=True)
    work = exports / (job["id"] + "-work")
    work.mkdir(parents=True, exist_ok=True)
    fps = job["fps"]
    videos = []
    for index, source in enumerate(sources):
        with service.store.lock:
            job.update(stage=f"Подготовка сцены {index + 1} из {len(project['scenes'])}",
                       export_scene_index=index, progress=None, step=None, steps=None, node_title=None)
            job["message"] = job["stage"]
            service.persist_job(job)
        video = source["video"]
        if job["interpolation"] == "rife":
            video = interpolate(service, job, source["take_id"])
        videos.append(video)
    run = project.get('continuous_video') or {}
    same_chain = run.get('take_ids') == [s['take_id'] for s in sources]
    anchors = continuous_anchors(service.store, project) if same_chain else None
    plan = pcm_concat_plan(sources, videos, fps, anchors=anchors)
    width, height = plan['width'], plan['height']
    inputs, filters, duration = plan["inputs"], plan["filters"], plan["duration"]
    graph = work / "filters.txt"
    graph.write_text(";\n".join(filters), encoding="utf-8")
    output = exports / (job["id"] + ".mp4")
    specification = {"inputs": inputs, "filter_graph": str(graph), "output": str(output),
                     "expected": {"width": width, "height": height, "fps": fps, "sample_rate": 48000, "channels": 2}}
    if anchors is not None:
        specification['expected']['frames'] = round(plan['canonical_frames'] * fps / 24)
    job_path = work / "master-job.json"
    atomic_json(job_path, specification)
    command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
               str(service.store.root / "scripts" / "build_semantic_master.ps1"), "-JobPath", str(job_path)]
    with (work / "render.log").open("wb") as log:
        with service.store.lock:
            job.update(stage="Склейка видео и проверка полного файла", message="Склейка видео и проверка полного файла",
                       submitted=False, progress=None, step=None, steps=None, node_title=None)
            service.persist_job(job)
        process = subprocess.Popen(command, cwd=service.store.root, env=local_environment(service.store.root),
                                   stdout=log, stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            while process.poll() is None:
                if service.closing.wait(0.5) or service.cancel_events[job["id"]].is_set():
                    if process.poll() is None:
                        # Only this known-live owned process tree, never a GPU/Comfy process.
                        subprocess.run(["taskkill.exe", "/PID", str(process.pid), "/T", "/F"], stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=15)
                    process.wait(timeout=20)
                    raise StudioError("Сборка остановлена; исходные принятые дубли сохранены.")
            if process.returncode != 0:
                raise StudioError("Сборка не прошла проверку. Подробности находятся в exports/*-work/render.log.")
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=20)
    text = (work / "render.log").read_text(encoding="utf-8", errors="replace")
    start = text.rfind('{\n')
    if start < 0:
        start = text.rfind('{\r\n')
    try:
        report = json.loads(text[start:])
    except ValueError:
        raise StudioError("Не найден отчёт PASS финальной проверки; файл не опубликован.") from None
    if report.get("status") != "PASS" or not report.get("full_decode"):
        raise StudioError("Финальный файл не прошёл проверку.")
    if abs(float(report["duration"]) - duration) > max(0.12, len(sources) * 0.04):
        raise StudioError("Длительность сборки не совпала с суммой сцен; файл оставлен для диагностики.")
    report.update(audio_source=plan["audio_source"], canonical_frames=plan["canonical_frames"],
                  geometry_policy=plan['geometry_policy'], source_dimensions=plan['source_dimensions'],
                  audio_samples_48000=plan["audio_samples_48000"],
                  timing_policy="requested_clock_video_resample_pitch_preserving_pcm",
                  native_frames=[s["meta"]["frames"] for s in sources],
                  target_frames=[s.get("target_frames",s["meta"]["frames"]) for s in sources])
    if anchors is not None:
        report['continuous_video'] = True
        report['pinned_images'] = {role: item[0] for role, item in anchors.items()}
    if job.get('rtx_upscale'):
        from .take_upscale import process_video
        from .gpu_policy import resolve
        policy = resolve(service.settings.get())
        def phase(message, name):
            job.update(stage=message, message=message, phase=name, submitted=False, progress=None)
            service.persist_job(job)
        rtx_file = exports / (job['id'] + '-rtx.mp4')
        receipt = process_video(service.store.root, output, rtx_file, phase=phase,
                                gpu_uuid=(policy or {}).get('primary_uuid'),
                                cancelled=lambda: service.closing.is_set() or service.cancel_events[job['id']].is_set())
        atomic_json(work / 'assembly-verification.json', report)
        output.replace(work / 'before-rtx.mp4')
        rtx_file.replace(output)
        report.update(width=receipt['width'], height=receipt['height'],
                      video=f"{receipt['width']}x{receipt['height']} {fps}fps", rtx=receipt)
    atomic_json(work / "verification.json", report)
    return {"id": job["id"], "url": f"/media/{project['id']}/exports/{job['id']}.mp4", "fps": fps, "stale": False,
            "take_ids": [s["accepted_take_id"] for s in project["scenes"]], "verification": report}


def interpolate(service, job, take_id):
    if job["fps"] == 24:
        return service.store.project_dir(job["project_id"]) / "takes" / take_id / "video.mp4"
    from .rife import require
    model_name = require(service)
    service.engine.preflight()
    from .gpu_policy import resolve
    planned = resolve(service.settings.get()) if service.settings.get().get('gpu_execution') else None
    if planned:
        job['execution_profile'] = service.engine.attest_execution(planned)
    multiplier = 2 if job["fps"] == 48 else 3 if job["fps"] in (60, 72) else 4
    source_name='composite.mp4' if (service.store.project_dir(job['project_id'])/'takes'/take_id/'composite.json').is_file() else 'video.mp4'
    graph = {
        "1": {"class_type": "StudioLoadTake", "inputs": {"project_id": job["project_id"], "take_id": take_id, "source_name":source_name}},
        "2": {"class_type": "FrameInterpolationModelLoader", "inputs": {"model_name": model_name}},
        "3": {"class_type": "FrameInterpolate", "inputs": {"images": ["1", 0], "interp_model": ["2", 0], "multiplier": multiplier}},
        "4": {"class_type": "StudioSaveInterpolated", "inputs": {"images": ["3", 0], "project_id": job["project_id"], "take_id": take_id,
                                                               "export_id": job["id"], "multiplier": multiplier, "fps": job["fps"], "source_name":source_name}},
    }
    prompt_id = str(uuid.uuid4())
    with service.store.lock:
        if service.cancel_events[job["id"]].is_set():
            raise StudioError("Экспорт отменён до интерполяции.")
        job.update(prompt_id=prompt_id, submitted=True, client_id=service.client_id, progress_graph=graph, message="RIFE: повышается плавность принятой сцены…")
        service.persist_job(job)
    service.engine.call("/prompt", {"prompt": graph, "prompt_id": prompt_id, "client_id": service.client_id}, timeout=30)
    while not service.closing.wait(2):
        if job.get('execution_profile'):
            service.engine.attest_execution(job['execution_profile'], instance_id=job['execution_profile'].get('instance_id'))
        history = service.engine.call("/history/" + prompt_id)
        if prompt_id in history:
            if history[prompt_id].get("status", {}).get("status_str") != "success":
                raise StudioError("Интерполяция не завершена; исходные сцены не изменены.")
            path = service.store.project_dir(job["project_id"]) / "exports" / (job["id"] + "-work") / (take_id + "-rife.mp4")
            if not path.is_file():
                raise StudioError("Не найден результат RIFE.")
            return path
        if service.cancel_events[job["id"]].is_set():
            service.force_stop(job['id'],{'confirmed':True})
            raise StudioError("RIFE остановлен; исходные сцены сохранены.")
        queue = service.engine.call('/queue')
        if not any(row[1] == prompt_id for row in queue.get('queue_running', []) + queue.get('queue_pending', [])):
            # History may have been committed between the two HTTP reads.
            history = service.engine.call('/history/' + prompt_id)
            if prompt_id not in history:
                job['submitted']=False
                raise StudioError('Задание RIFE исчезло из движка. Исходник сохранён; можно повторить интерполяцию.')
    raise StudioError("Приложение закрыто во время интерполяции. Задание не повторено.")
