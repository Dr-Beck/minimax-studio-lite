"""Turn a director's instruction into an edit of the currently open motion scene."""
from ..storage import StudioError, uid


DIRECTOR_RULES = """
You are directing a saved 3D animatic. Return a JSON object with exactly one
field, patch, containing only the fields required by the latest instruction.
Use the current editable_scene as the starting point. The current performance
is a phone pickup, a look at the display and a tap. The controls can restage
this performance. If the request needs a different performance or a control
that is unavailable, return {"unsupported":"a short specific reason in Russian"}.

event_time is the Play contact time in seconds. orbit_side changes the side
of the built-in camera orbit. camera_points is a list of camera keys; replacing
it means returning all the keys, retaining every unedited one. Each key has
time in seconds, eye and target as XYZ metre vectors (Y is up). With anchor
"play", time is an offset from event_time. With "absolute", time starts at
the beginning of the shot. An empty list
uses the staged shot. Preserve any existing timing anchors. pose contains
palm_roll_degrees, gaze_strength (0 to 1) and contact_offset in metres
along the screen normal. Use a partial pose object
to adjust just the relevant joint control. For a later tap, change event_time;
do not rewrite the camera or the rest of the pose unless the instruction calls
for that. Never invent filenames, new actors, gestures or lighting controls.
"""


def propose_patch(planner, project, scene_index, scene, instruction, *, validate_patch, cancelled=None):
    if not isinstance(instruction, str) or not instruction.strip():
        raise StudioError("Опишите, что поменять в движении или камере.")
    free = scene.get("mode") == "free"
    keys = ("camera_points", "pose_edits", "prop") if free else ("event_time", "orbit_side", "camera_points", "pose")
    editable = {key: scene[key] for key in keys if key in scene}
    packet = {
        "schema": "studio.motion.direction.v1",
        "request_id": uid(),
        "editable_scene": editable,
        "user_feedback_for_target": instruction.strip(),
    }

    def validate(answer):
        if isinstance(answer, dict) and isinstance(answer.get("unsupported"), str):
            return {"unsupported": answer["unsupported"]}
        patch = answer.get("patch") if isinstance(answer, dict) else None
        if not isinstance(patch, dict) or not patch or patch.keys() - editable.keys():
            raise StudioError("Сценарист должен вернуть patch с изменениями доступных параметров.", 422)
        validate_patch(patch)
        return {"patch": patch}

    # Give the configured writer only the selected scene. Media and host paths
    # are not needed to change camera or gesture parameters.
    selected = project["scenes"][scene_index]
    context = {"id": project["id"], "idea": selected.get("description", ""),
               "scenes": [{"id": selected["id"], "duration": selected["duration"]}]}
    rules = DIRECTOR_RULES
    if free:
        rules = """Edit the current 3D movement. Return {"patch":{...}} with only the requested changes.
The movement has already been generated from the supplied segments. Camera keys use time in seconds
and eye/target XYZ vectors in metres with Y up. pose_edits is a list of {joint,time,duration,
rotation_degrees:[x,y,z]} for SOMA77, e.g. Chest, LeftArm, LeftLeg. Preserve every unrelated
key when returning a changed list. The chair uses position in metres, yaw_degrees and seat_height.
For a change requiring a new performance return {"unsupported":"кратко объясните на русском,
что требуется отредактировать описание и снова сгенерировать движение"}. Do not invent paths or tools."""
        from .pose_contract import POSE_EDIT_RULES
        rules += '\n\n' + POSE_EDIT_RULES
        packet["segments"] = scene.get("segments", [])
    result = planner.validated_call(context, "motion_direction", rules,
                                    packet, validate, cancelled=cancelled)
    if "unsupported" in result:
        raise StudioError(result["unsupported"] or "Для этой постановки нужен другой макет.", 422)
    return result["patch"]


def direct(service, pid, data):
    from ..author_context import external_author
    from .. import motion_workspace as workspace

    instruction = data.get("instruction")
    if not isinstance(instruction, str) or not instruction.strip():
        raise StudioError("Введите указание для сценариста.")
    if service.agent_mode or external_author.get():
        raise StudioError("В агентском режиме прочитайте motion и передайте правку через motion_patch.", 409)
    index = data.get("scene_index", 0)
    with service.store.lock:
        project = service.checked(pid, data)
        before = workspace.view(service, pid, index)["scene"]
        scene_id = project["scenes"][index]["id"]

        def worker(job):
            cancelled = service.cancel_events[job["id"]].is_set
            delta = service.writer_call(job, "Сценарист меняет постановку", lambda: propose_patch(
                service.planner, project, index, before, instruction,
                validate_patch=lambda p: workspace._validate(workspace._merge(before, p)),
                cancelled=cancelled))
            with service.store.lock:
                current = service.store.get(pid)
                if cancelled():
                    service.finish(job, "cancelled", "Правка движения отменена.")
                    return
                if (index >= len(current["scenes"]) or current["scenes"][index]["id"] != scene_id
                        or workspace.view(service, pid, index)["scene"] != before):
                    job["suggested_patch"] = delta
                    raise StudioError("Пока сценарист отвечал, постановка изменилась. Его предложение сохранено в задании.", 409)
                workspace.change(service, pid, {"scene_index": index, "revision": current["revision"],
                                                 "patch": delta}, "patch")
                service.finish(job, "completed", "Сценарист сохранил правку движения.")

        return service.launch(project, "prepare", worker, extra={"motion_direction": True})
