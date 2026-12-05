"""Small, deterministic checks for the H3 serialized prompt contract."""
from __future__ import annotations

import json
import re

from .storage import StudioError


BASE_FIELDS = ("integrated_multimodal_description", "overall_soundscape", "non_diegetic_music")
REFERENCE_FIELDS = ("subject_definitions", "summary", "retention_analysis", "detailed_description", "overall_soundscape", "non_diegetic_music")
KNOWN_FIELDS = BASE_FIELDS + REFERENCE_FIELDS[:4]
KNOWN_ALTERNATION = "|".join(map(re.escape, KNOWN_FIELDS))
FIELD_RE = re.compile(r"(?m)^[ \t]*(" + KNOWN_ALTERNATION + r")[ \t]*:")
DECORATION = r"(?:[-+*][ \t]+)?(?:#{1,6}[ \t]+)?(?:\*\*|__|`)?[\"']?"
WRAPPED_FIELD_RE = re.compile(r"(?im)^[ \t]*" + DECORATION + r"(" + KNOWN_ALTERNATION +
                              r")[\"']?(?:\*\*|__|`)?[ \t]*:(?:[ \t]*(?:\*\*|__|`))?(?:[ \t]*([|>])[ \t]*)?")
BARE_FIELD_RE = re.compile(r"(?im)^[ \t]*" + DECORATION + r"(" + KNOWN_ALTERNATION + r")[\"']?(?:\*\*|__|`)?[ \t]*$")
GENERIC_FIELD_RE = re.compile(r"(?m)^[ \t]*" + DECORATION + r"([A-Za-z][A-Za-z0-9_-]{2,})[\"']?(?:\*\*|__|`)?[ \t]*:")
REFERENCE_RE = re.compile(r"<(Picture|Video|Audio|Subject)\s+(\d+)>")


def normalize_generated_opening(prompt, *, film_start=None, sampled_seconds=None):
    """Normalize an unambiguous generated opening, without moving timed events."""
    if not isinstance(prompt, str):
        return prompt, None
    pattern = r'(\[Shot\s+1\])[ \t]+at[ \t]+(\d+(?::\d+)*(?:\.\d+)?)(?:[ \t]*(?:seconds?|secs?|s)\b)?(?=[ \t,;:.]|$)(?:[ \t]*[.,;:][ \t]*|[ \t]+)'
    match = re.search(pattern, prompt, re.IGNORECASE)
    if not match:
        return prompt, None
    # Never reinterpret wall-clock times or anything inside marked dialogue.
    tail = prompt[match.end():]
    if re.match(r'[ap]\.?m\b', tail, re.IGNORECASE):
        return prompt, None
    before = prompt[:match.start()].lower()
    if (before.rfind('<d>') > before.rfind('</d>') or before.count('"') % 2
            or before.count('«') > before.count('»') or before.count('“') > before.count('”')):
        return prompt, None
    parts = match.group(2).split(':')
    try:
        values = [float(p) for p in parts]
    except ValueError:
        return prompt, None
    if len(values) > 3 or any(v >= 60 for v in values[1:]):
        return prompt, None
    seconds = sum(value * 60 ** (len(values)-i-1) for i, value in enumerate(values))
    kind = None
    if seconds == 0:
        kind = 'local_zero'
    elif (type(film_start) in (int, float) and type(sampled_seconds) in (int, float)
          and film_start >= sampled_seconds and abs(seconds-film_start) < 0.0005
          and not re.search(r'\b\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?\b|\b(?:at|by|from|between)\s+\d|\b\d+(?:\.\d+)?\s*(?:seconds?|secs?)\b', tail, re.I)):
        kind = 'film_start_as_opening'
    if not kind:
        return prompt, None
    return prompt[:match.start()] + match.group(1) + ' ' + tail, {'kind':kind, 'source_seconds':seconds}


def deduplicate_generated_sections(prompt):
    """Remove only repeated generated section bodies identical apart from edge whitespace.

    This is called solely on model answers, never on a manually supplied prompt.
    If any repeated heading has different content, leave the entire answer for
    normal validation and explicit repair; no dialogue or competing value wins.
    """
    if not isinstance(prompt, str):
        return prompt
    matches = list(FIELD_RE.finditer(prompt))
    bodies = {}
    for i, match in enumerate(matches):
        body = prompt[match.end():matches[i + 1].start() if i + 1 < len(matches) else len(prompt)].strip()
        bodies.setdefault(match.group(1), []).append(body)
    if any(len(set(values)) > 1 for values in bodies.values()):
        return prompt
    seen = set()
    result = [prompt[:matches[0].start()]] if matches else [prompt]
    for i, match in enumerate(matches):
        name = match.group(1)
        end = matches[i + 1].start() if i + 1 < len(matches) else len(prompt)
        if name not in seen:
            result.append(prompt[match.start():end])
            seen.add(name)
    return ''.join(result)


def readable_timeline(prompt):
    """Only insert paragraph breaks before explicit timed sentences or shots."""
    if not isinstance(prompt, str):
        return prompt
    return re.sub(r'(?<=[.!?])[ \t]+(?=(?:(?:At|By|From)\s+\d{1,2}:\d{2}\b|\[Shot\s+\d+\]))',
                  '\n\n', prompt)


def alignment_tokens(value):
    """Punctuation, whitespace and decimal padding do not change a binding."""
    return [float(token) if re.fullmatch(r'\d+(?:\.\d+)?', token) else token
            for token in re.findall(r'\d+(?:\.\d+)?|[a-z_]+', value.lower())]


def validate_generated_shot_clock(prompt, duration):
    """Check explicit generated cut times without inventing or clipping shots."""
    section = re.search(r'(?m)^(?:detailed_description|integrated_multimodal_description):', prompt)
    if section is None:
        return
    body = prompt[section.end():].split('overall_soundscape:', 1)[0]
    previous = -1.0
    for match in re.finditer(r'\[Shot\s+(\d+)\]\s+At\s+(\d+):(\d+(?:\.\d+)?)', body, re.I):
        seconds = int(match[2]) * 60 + float(match[3])
        if float(match[3]) >= 60 or seconds >= duration or seconds <= previous:
            raise StudioError(
                f'Время плана [Shot {match[1]}] {match[2]}:{match[3]} не соответствует сцене длительностью {duration:g} с. '
                'Расположите все планы по времени внутри сцены; сохраните события и заданные пользователем моменты. Не обрезайте сюжет.', 502)
        previous = seconds


def _object_prompt(prompt):
    try:
        value = json.loads(prompt)
    except (ValueError, TypeError):
        return prompt
    if not isinstance(value, dict):
        return prompt
    keys = next((fields for fields in (BASE_FIELDS, REFERENCE_FIELDS) if set(value) == set(fields)), None)
    if keys is None or any(not isinstance(value[key], str) for key in keys):
        return prompt
    return "\n\n".join(f"{key}: {value[key]}" for key in keys)


def alignment_prefix(h3_mode, last_sampled_frame_seconds=0, last_shot=1):
    if h3_mode == "i2va":
        return "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced."
    stamp = f"{last_sampled_frame_seconds:.2f}"
    if h3_mode == "l2va":
        return f"How the reference pictures align with the target video — <Picture 1> (from [Shot {last_shot}]) aligns with the {stamp}-second mark of the target video."
    if h3_mode == "fl2va":
        return f"How the reference pictures align with the target video — Picture 1 (from Shot 1) aligns with the 0.00-second mark of the target video; Picture 2 (from Shot {last_shot}) aligns with the {stamp}-second mark of the target video."
    return ""


def ref_keyframe_anchors(last_sampled_frame_seconds, pictures=None):
    """Canonical prose bindings shipped to the writer and checked before render."""
    pictures = pictures if pictures is not None else [{"role": "first_frame"}, {"role": "last_frame"}]
    return "\n".join(f"<Picture {i+1}> is the {'first' if row['role'] == 'first_frame' else 'last'} frame of the target video at {0.0 if row['role'] == 'first_frame' else last_sampled_frame_seconds:.2f} seconds."
                     for i, row in enumerate(pictures) if row.get("role") in ("first_frame", "last_frame"))


def validate_ref_keyframe_prompt(prompt, last_sampled_frame_seconds, pictures=None):
    """Validate explicit endpoint assignments, not unrelated label/time substrings."""
    matches = list(FIELD_RE.finditer(prompt))
    sections = {match.group(1): prompt[match.end():matches[i+1].start() if i+1 < len(matches) else len(prompt)]
                for i, match in enumerate(matches)}
    detail = sections.get("detailed_description", "").strip()
    definitions = sections.get("subject_definitions", "").strip()
    anchors = ref_keyframe_anchors(last_sampled_frame_seconds, pictures)
    count = len(anchors.splitlines())
    bound_lines = ["\n".join(section.splitlines()[:count]) for section in (definitions, detail)]
    if any(alignment_tokens(block) != alignment_tokens(anchors) for block in bound_lines):
        raise StudioError("Ref2VA: укажите загруженные крайние кадры в subject_definitions и detailed_description:\n" + anchors, 409)
    return prompt


def validate_h3_prompt(prompt, picture_count=0, *, video_count=0, audio_count=0, h3_mode=None):
    """Reject objectively malformed prompts without pretending to judge the film."""
    if not isinstance(prompt, str) or not prompt.strip():
        raise StudioError("В сцене отсутствует H3-промпт.", 409)
    if len(prompt) > 60000:
        raise StudioError("H3-промпт длиннее 60 000 символов. Сократите описание сцены.", 409)
    prompt = prompt.replace("\r\n", "\n").strip()
    if prompt.startswith("```") and prompt.endswith("```"):
        prompt = prompt.split("\n", 1)[1].rsplit("```", 1)[0].strip()
    prompt = _object_prompt(prompt)
    if not FIELD_RE.search(prompt) and "\\n" in prompt:
        candidate = prompt.replace("\\r\\n", "\n").replace("\\n", "\n")
        if WRAPPED_FIELD_RE.search(candidate):
            prompt = candidate
    prompt = BARE_FIELD_RE.sub(lambda match: match.group(1).lower() + ":", prompt)
    original = prompt
    prompt = WRAPPED_FIELD_RE.sub(lambda match: match.group(1).lower() +
                                  (": " if match.group(2) and original[match.end():match.end() + 1] not in ("", "\r", "\n") else ":"), original)
    fields = tuple(FIELD_RE.findall(prompt))
    counts = {"Picture": picture_count, "Video": video_count, "Audio": audio_count}
    if any(type(count) is not int or count < 0 for count in counts.values()):
        raise StudioError("Некорректное число входных референсов H3.", 409)
    mode = h3_mode or ("ref2va" if any(counts.values()) else "t2va")
    if mode not in ("t2va", "ref2va", "i2va", "l2va", "fl2va"):
        raise StudioError("Неизвестный режим H3-промпта.", 409)
    if ((mode == "t2va" and any(counts.values())) or
            (mode in ("i2va", "l2va", "fl2va") and
             (picture_count != (2 if mode == "fl2va" else 1) or video_count or audio_count))):
        raise StudioError("Входные референсы не соответствуют режиму H3.", 409)
    expected = REFERENCE_FIELDS if mode == "ref2va" else BASE_FIELDS
    if fields != expected and len(fields) == len(expected) and set(fields) == set(expected):
        # All sections occur exactly once. Move whole blocks, preserving their
        # content; never invent missing sections or merge ambiguous duplicates.
        matches = list(FIELD_RE.finditer(prompt))
        sections = {m.group(1): prompt[m.start():matches[i+1].start() if i+1 < len(matches) else len(prompt)].rstrip()
                    for i, m in enumerate(matches)}
        prompt = prompt[:matches[0].start()] + '\n\n'.join(sections[key] for key in expected)
        fields = expected
    if fields != expected:
        readable = ", ".join(expected)
        found = ", ".join(GENERIC_FIELD_RE.findall(prompt)[:12]) or "не найдены"
        raise StudioError(f"H3-промпт должен содержать разделы ровно в таком порядке: {readable}. Найдены заголовки: {found}.", 409)
    first_shot = re.search(r"\[Shot\s+1\]\s+At\s+([^\n]*)", prompt, re.IGNORECASE)
    # Clock time is prose, not a position on the clip timeline. Match the whole
    # numeric token before classifying it, so 12:30 pm cannot backtrack to 12:.
    clock_time = r"\d{1,2}(?::\d{2})?\s*[ap]\.?m\.?(?!\w)"
    timestamp = r"\d+(?:[:.]\d+)*(?![\d:.])(?:\s*(?:seconds?|s)\b|\s*[,;:]|\s*$)"
    if first_shot and not re.match(clock_time, first_shot[1], re.IGNORECASE) and re.match(timestamp, first_shot[1], re.IGNORECASE):
        raise StudioError("Первый план H3 начинается с [Shot 1] без отметки времени. Исправьте синтаксис локального начала сцены, сохранив отдельные события, их время и точные реплики.", 409)
    labels = REFERENCE_RE.findall(prompt)
    if mode == "t2va" and labels:
        raise StudioError("H3-промпт выдумывает референс, которого нет в проекте.", 409)
    for kind, raw_index in labels:
        index = int(raw_index)
        if index < 1 or (kind in counts and index > counts[kind]) or (kind == "Subject" and mode != "ref2va"):
            raise StudioError("H3-промпт ссылается на отсутствующий референс.", 409)
    if mode in ("i2va", "l2va", "fl2va"):
        body = prompt[FIELD_RE.search(prompt).start():]
        shots = [int(n) for n in re.findall(r"\[Shot (\d+)\]", body)]
        last_shot = max(shots, default=1)
        first_line = prompt.splitlines()[0]
        stamp = re.search(r"(\d+(?:\.\d+)?)[ -]+second mark of the target video[.!]?\s*$", first_line, re.IGNORECASE)
        seconds = float(stamp.group(1)) if stamp else 0
        prefix = alignment_prefix(mode, seconds, last_shot)
        if (mode != "i2va" and (not stamp or seconds <= 0)) or alignment_tokens(first_line) != alignment_tokens(prefix):
            raise StudioError("Укажите привязку кадров H3: номера картинок, время и номер последнего плана.", 409)
        prompt = prefix + "\n\n" + prompt[prompt.index(expected[0] + ':'):]
    elif mode == "t2va" and not prompt.startswith(BASE_FIELDS[0] + ":"):
        raise StudioError("T2VA начинается сразу с integrated_multimodal_description, без привязки картинок.", 409)
    return prompt
