"""One-file A-tail -> candidate-B review built from immutable accepted media."""
from __future__ import annotations

import hashlib
import json
import subprocess
import wave

from .engine import local_environment
from .take_dependencies import uses_previous, needs_previous
from .storage import StudioError, atomic_json, contained, identifier, read_json


def _sha256(path):
    digest = hashlib.sha256()
    try:
        before = path.stat()
        with path.open("rb") as source:
            for block in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(block)
        after = path.stat()
    except OSError as exc:
        raise StudioError("Медиафайл для просмотра стыка недоступен.", 409) from exc
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise StudioError("Медиафайл изменился во время проверки стыка.", 409)
    return digest.hexdigest(), after.st_size


def _take_media(project_dir, take_id):
    folder = contained(project_dir, f"takes/{identifier(take_id)}")
    metadata = read_json(contained(folder, "complete.json"))
    if (not isinstance(metadata, dict) or metadata.get("fps") != 24
            or type(metadata.get("frames")) is not int or not 0 < metadata["frames"] <= 362
            or any(type(metadata.get(key)) is not int or metadata[key] <= 0 for key in ("width", "height"))):
        raise StudioError("Нет точных данных исходного дубля для просмотра стыка.")
    video, audio = contained(folder, "video.mp4"), contained(folder, "audio.wav")
    if not video.is_file() or not audio.is_file():
        raise StudioError("Для просмотра стыка нужны видео и исходный PCM обоих дублей.")
    try:
        with wave.open(str(audio), "rb") as stream:
            rate, channels, width, samples = (stream.getframerate(), stream.getnchannels(),
                                               stream.getsampwidth(), stream.getnframes())
            if stream.getcomptype() != "NONE" or channels not in (1, 2) or width != 2 or not 8000 <= rate <= 192000:
                raise ValueError("unsupported PCM")
    except (OSError, EOFError, ValueError, wave.Error) as exc:
        raise StudioError("Не удалось проверить PCM дубля.") from exc
    if samples != round(metadata["frames"] * rate / 24):
        raise StudioError("PCM дубля не совпал с его кадровой длиной.")
    return {"folder": folder, "video": video, "audio": audio, "metadata": metadata,
            "rate": rate, "channels": channels, "samples": samples}


def boundary_review_plan(project, project_dir, scene_index, take_id, tail_frames=48):
    if type(scene_index) is not int or not 0 < scene_index < len(project.get("scenes", [])):
        raise StudioError("Для стыка нужны две соседние сцены.")
    scene, previous_scene = project["scenes"][scene_index], project["scenes"][scene_index - 1]
    parent_id = previous_scene.get("accepted_take_id")
    candidates = [take for take in scene.get("takes", []) if take.get("id") == take_id]
    parents = [take for take in previous_scene.get("takes", []) if take.get("id") == parent_id and parent_id]
    if len(candidates) != 1 or len(parents) != 1:
        raise StudioError("Не найден дубль или его принятый родитель.", 409)
    candidate, parent = candidates[0], parents[0]
    if any(take.get("status") != "completed" or take.get("stale") for take in (candidate, parent)):
        raise StudioError("Для стыка нужны готовый дубль и актуальный принятый родитель.", 409)
    if uses_previous(candidate.get("config", {})) and candidate.get("config", {}).get("previous_take_id") != parent_id:
        raise StudioError("Кандидат продолжает другой дубль.", 409)
    parent_media, candidate_media = _take_media(project_dir, parent_id), _take_media(project_dir, take_id)
    if (parent_media["metadata"]["width"], parent_media["metadata"]["height"]) != (candidate_media["metadata"]["width"], candidate_media["metadata"]["height"]):
        raise StudioError("Разрешение соседних дублей различается; скрытое масштабирование запрещено.")
    tail = min(int(tail_frames), parent_media["metadata"]["frames"])
    if tail < 1:
        raise StudioError("Нечего показывать перед стыком.")
    parent_start = parent_media["metadata"]["frames"] - tail
    candidate_frames = candidate_media["metadata"]["frames"]
    parent_audio_start = round(parent_start * parent_media["rate"] / 24)
    parent_audio_end = round(parent_media["metadata"]["frames"] * parent_media["rate"] / 24)
    candidate_audio_end = round(candidate_frames * candidate_media["rate"] / 24)
    filters = [
        f"[0:v]trim=start_frame={parent_start}:end_frame={parent_media['metadata']['frames']},setpts=PTS-STARTPTS,setsar=1,fps=24[v0]",
        f"[1:a]atrim=start_sample={parent_audio_start}:end_sample={parent_audio_end},aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,apad=whole_len={tail * 2000},atrim=end_sample={tail * 2000},asetpts=PTS-STARTPTS[a0]",
        f"[2:v]trim=start_frame=0:end_frame={candidate_frames},setpts=PTS-STARTPTS,setsar=1,fps=24[v1]",
        f"[3:a]atrim=start_sample=0:end_sample={candidate_audio_end},aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,apad=whole_len={candidate_frames * 2000},atrim=end_sample={candidate_frames * 2000},asetpts=PTS-STARTPTS[a1]",
        "[v0][a0][v1][a1]concat=n=2:v=1:a=1[vout][aout]",
    ]
    return {"schema": "studio.boundary_review_plan.v1", "parent_take_id": parent_id, "take_id": take_id,
            "scene_index": scene_index, "tail_frames": tail, "parent_tail_start_frame": parent_start,
            "candidate_frames": candidate_frames, "boundary_frame": tail, "total_frames": tail + candidate_frames,
            "duration": (tail + candidate_frames) / 24,
            "inputs": [str(parent_media["video"]), str(parent_media["audio"]),
                       str(candidate_media["video"]), str(candidate_media["audio"])],
            "filters": filters, "width": candidate_media["metadata"]["width"],
            "height": candidate_media["metadata"]["height"]}


def _report_from_log(path):
    text = path.read_text(encoding="utf-8", errors="replace")
    starts = [text.rfind("{\n"), text.rfind("{\r\n")]
    start = max(starts)
    if start < 0:
        raise StudioError("Не найден отчёт проверки единого видео стыка.")
    try:
        return json.loads(text[start:])
    except ValueError as exc:
        raise StudioError("Повреждён отчёт проверки единого видео стыка.") from exc


def build_boundary_review(service, job):
    project = service.store.get(job["project_id"])
    project_dir = service.store.project_dir(project["id"])
    plan = boundary_review_plan(project, project_dir, job["scene_index"], job["take_id"])
    source_fingerprints = []
    for path in map(type(project_dir), plan["inputs"]):
        digest, size = _sha256(path)
        source_fingerprints.append({"name": path.name, "sha256": digest, "bytes": size})
    take_dir = contained(project_dir, f"takes/{identifier(job['take_id'])}")
    work = contained(take_dir, "review-work")
    work.mkdir(parents=True, exist_ok=True)
    filters = contained(work, "filters.txt")
    filters.write_text(";\n".join(plan["filters"]), encoding="utf-8")
    output = contained(take_dir, "review.mp4")
    specification = {"inputs": plan["inputs"], "filter_graph": str(filters), "output": str(output),
                     "expected": {"width": plan["width"], "height": plan["height"], "fps": 24,
                                  "sample_rate": 48000, "channels": 2, "frames": plan["total_frames"]}}
    job_path = contained(work, "review-job.json")
    atomic_json(job_path, specification)
    log_path = contained(work, "render.log")
    command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
               str(service.store.root / "scripts" / "build_semantic_master.ps1"), "-JobPath", str(job_path)]
    with log_path.open("wb") as log:
        with service.store.lock:
            job.update(stage="Собирается единый просмотр стыка", message="Проверка конца предыдущей и начала новой сцены", progress=None)
            service.persist_job(job)
        process = subprocess.Popen(command, cwd=service.store.root, env=local_environment(service.store.root),
                                   stdout=log, stderr=subprocess.STDOUT,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            while process.poll() is None:
                if service.closing.wait(0.25) or service.cancel_events[job["id"]].is_set():
                    subprocess.run(["taskkill.exe", "/PID", str(process.pid), "/T", "/F"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=15)
                    process.wait(timeout=20)
                    raise StudioError("Проверка стыка остановлена; сам дубль сохранён.")
            if process.returncode:
                raise StudioError("Единый просмотр стыка не собран. Исходный дубль сохранён.")
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=20)
    report = _report_from_log(log_path)
    if report.get("status") != "PASS" or not report.get("full_decode"):
        raise StudioError("Единый просмотр стыка не прошёл полную проверку.")
    if report.get("frames") != plan["total_frames"]:
        raise StudioError("Единый файл стыка потерял или добавил кадры.")
    if abs(float(report.get("duration", 0)) - plan["duration"]) > 0.12:
        raise StudioError("Длина единого просмотра стыка не совпала с кадровым планом.")
    for expected, path in zip(source_fingerprints, map(type(project_dir), plan["inputs"])):
        actual, size = _sha256(path)
        if actual != expected["sha256"] or size != expected["bytes"]:
            raise StudioError("Исходный дубль изменился во время сборки просмотра.", 409)
    output_sha, output_size = _sha256(output)
    result = {"schema": "studio.boundary_review.v1", "status": "ready", "parent_take_id": plan["parent_take_id"],
              "take_id": plan["take_id"], "scene_index": plan["scene_index"], "fps": 24,
              "tail_frames": plan["tail_frames"], "parent_tail_start_frame": plan["parent_tail_start_frame"],
              "candidate_frames": plan["candidate_frames"], "boundary_frame": plan["boundary_frame"],
              "total_frames": plan["total_frames"], "duration": plan["duration"],
              "source_fingerprints": source_fingerprints, "output_sha256": output_sha,
              "output_bytes": output_size, "verification": report}
    atomic_json(contained(take_dir, "review.json"), result)
    return result


def validate_boundary_review(project, project_dir, scene_index, take):
    plan = boundary_review_plan(project, project_dir, scene_index, take.get("id"))
    take_dir = contained(project_dir, f"takes/{identifier(take.get('id'))}")
    stored = read_json(contained(take_dir, "review.json"))
    if not isinstance(stored, dict) or stored != take.get("review"):
        raise StudioError("Единый просмотр стыка не привязан к этому дублю.", 409)
    expected = {"schema": "studio.boundary_review.v1", "status": "ready", "parent_take_id": plan["parent_take_id"],
                "take_id": plan["take_id"], "scene_index": scene_index, "fps": 24,
                "tail_frames": plan["tail_frames"], "parent_tail_start_frame": plan["parent_tail_start_frame"],
                "candidate_frames": plan["candidate_frames"], "boundary_frame": plan["boundary_frame"],
                "total_frames": plan["total_frames"], "duration": plan["duration"]}
    if any(stored.get(key) != value for key, value in expected.items()):
        raise StudioError("Координаты единого просмотра стыка устарели.", 409)
    verification = stored.get("verification")
    if not isinstance(verification, dict) or verification.get("status") != "PASS" or verification.get("full_decode") is not True:
        raise StudioError("Единый файл стыка не имеет подтверждённой полной проверки.", 409)
    current_sources = []
    for path in map(type(project_dir), plan["inputs"]):
        digest, size = _sha256(path)
        current_sources.append({"name": path.name, "sha256": digest, "bytes": size})
    if stored.get("source_fingerprints") != current_sources:
        raise StudioError("Исходные дубли изменились после сборки просмотра стыка.", 409)
    output = contained(take_dir, "review.mp4")
    digest, size = _sha256(output)
    if digest != stored.get("output_sha256") or size != stored.get("output_bytes"):
        raise StudioError("Файл просмотра стыка изменился; принятие остановлено.", 409)
    return stored
