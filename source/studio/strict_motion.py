"""Studio-owned motion instructions, resolved against the actual reference order."""
import math
import re

BEGIN = '[Studio strict motion instruction]'
END = '[/Studio strict motion instruction]'
CAST_BEGIN = '[Studio reference roles]'
CAST_END = '[/Studio reference roles]'


def video_size(width, height, pixels=300_000):
    """Fit a reference inside its source and requested area, on H3's 32-pixel grid."""
    scale = min(1.0, math.sqrt(pixels / (width * height)))
    w, h = (max(32, math.floor(side * scale / 32) * 32) for side in (width, height))
    if w * h > pixels:
        if w >= h:
            w = max(32, math.floor(pixels / h / 32) * 32)
        else:
            h = max(32, math.floor(pixels / w / 32) * 32)
    return w, h


def native_video_size(width, height):
    """Match the installed H3 reference node's 768-short-edge canvas policy."""
    ratio = width / height
    w, h = (768 * ratio, 768) if ratio >= 1 else (768, 768 / ratio)
    if w * h > 768 * 1344:
        scale = math.sqrt((768 * 1344) / (w * h))
        w, h = w * scale, h * scale
    w, h = (max(32, round(side / 32) * 32) for side in (w, h))
    if width * height < w * h:
        w, h = (max(32, round(side / 32) * 32) for side in (width, height))
    return w, h


def selected(inputs):
    return [row['label'] for row in inputs.get('labels', [])
            if row.get('kind') == 'video'
            and (row.get('preparation') or {}).get('strict_motion') is True]


def missing_observations(inputs, prompt):
    return [label for label in selected(inputs)
            if f'Observed motion timeline for <{label}>' not in (prompt or '')]


def writer_policy(inputs):
    labels = selected(inputs)
    if not labels:
        return ''
    return (f"Strict motion references: {', '.join('<'+label+'>' for label in labels)}. "
            "The application adds the mandatory motion and camera instruction at render time. "
            "Do not invent or prescribe actions, poses, timing, contacts, viewpoint or camera moves "
            "that conflict with these videos. Put subject identity, appearance, clothing and setting in "
            "subject_definitions or summary, and all exact dialogue in overall_soundscape. "
            "For pictures use only identity, anatomy, clothing and texture; do not copy their static pose, viewpoint or position. "
            "The motion video determines pose, screen position, viewpoint and camera. "
            "In detailed_description write only "
            "a neutral reference to the motion video, without actions or camera directions. "
            "Do not claim to have observed uninspected reference content or duplicate the application instruction.")


def neutralize_writer_body(prompt, inputs, user_context=''):
    """Discard automatic choreography and retain marked dialogue and user intent."""
    if not selected(inputs) or inputs.get('generation_mode') != 'standard':
        return prompt
    pattern = r'(?ms)^(detailed_description:)\s*(.*?)(?=^overall_soundscape:)'
    def replace(match):
        body = match.group(2)
        dialogue = re.findall(r'<d>.*?</d>', body, flags=re.S | re.I)
        # Titles and other quoted names are not necessarily spoken dialogue.
        rest = prompt[match.end():]
        dialogue = list(dict.fromkeys(q for q in dialogue if q not in rest and q not in user_context))
        context = (' User scene context for subject identity, appearance and location only; '
                   'the video determines movement and camera: ' + user_context.strip()) if user_context.strip() else ''
        speech = (' ' + ' '.join(dialogue)) if dialogue else ''
        return match.group(1) + '\n[Shot 1] Follow the selected reference for movement and camera.' + context + speech + '\n\n'
    return re.sub(pattern, replace, prompt, count=1)


def apply(prompt, inputs, max_seconds=None):
    # A saved or replayed prompt may already contain our previous instruction.
    if not isinstance(prompt, str):
        return prompt  # The shared prompt validator reports the normal missing-prompt error.
    if BEGIN in prompt:
        prompt = re.sub(re.escape(BEGIN) + r'.*?' + re.escape(END) + r'\s*', '', prompt, flags=re.S)
    if CAST_BEGIN in prompt:
        prompt = re.sub(re.escape(CAST_BEGIN) + r'.*?' + re.escape(CAST_END) + r'\s*', '', prompt, flags=re.S)
    labels = selected(inputs)
    if not labels:
        return prompt
    targets = ', '.join('<'+label+'>' for label in labels)
    observations = []
    for item in inputs.get('labels', []):
        if item.get('label') not in labels:
            continue
        analysis = (item.get('preparation') or {}).get('motion_analysis')
        if not isinstance(analysis, dict):
            continue
        try:
            from .motion_anchors import format_prompt
            timeline = format_prompt(analysis, max_seconds=max_seconds)
        except Exception:
            timeline = ''
        if isinstance(timeline, str) and timeline.strip():
            observations.append(f"Observed motion timeline for <{item['label']}> (times relative to the selected clip):\n{timeline.strip()}")
    timeline_text = ('\n' + '\n'.join(observations)) if observations else ''
    pictures = [row['label'] for row in inputs.get('labels', []) if row.get('kind') == 'image']
    picture_binding = (" Use the supplied picture roles for identity, anatomy, clothing and texture from " +
                       ', '.join('<'+label+'>' for label in pictures) +
                       "; do not copy the photo's static pose, camera angle, framing or screen position."
                       if pictures else '')
    if pictures:
        cast = (f"{CAST_BEGIN}\nUse the supplied roles of " +
                ', '.join('<'+label+'>' for label in pictures) +
                f" to identify characters and preserve their identity, anatomy, clothing and texture. {targets} determines poses, screen position, "
                "viewpoint and camera; do not preserve static photo pose or composition.\n" + CAST_END + '\n')
        prompt = re.sub(r'(?m)^(subject_definitions:)\s*', lambda m: m.group(1)+'\n'+cast, prompt, count=1)
    instruction = (f"{BEGIN}\nFollow {targets} precisely for the sequence and order of actions, "
                   "body movement and poses, interactions and physical contacts, rhythm and timing, "
                   "viewpoint, framing and camera movement throughout the reference. "
                   "The video governs pose, screen position, viewpoint and camera when photo descriptions or other instructions conflict. "
                   "Perform these actions with the subject and anatomy specified by the user's text and picture references; "
                   "adapt the movement to that subject rather than making the reference performer the subject. "
                   "Preserve the requested identity, appearance, clothing, setting and audio. "
                   "Do not import the video performer's identity, clothing, background or soundtrack unless requested."
                   f"{picture_binding}"
                   f"{timeline_text}\n"
                   f"{END}\n")
    return re.sub(r'(?m)^(detailed_description:)\s*', lambda m: m.group(1)+'\n'+instruction, prompt, count=1)
