"""Keep long films within the writer's per-answer budget while retaining the brief."""
import re

from .storage import uid

# Batch planning preserves full film context while keeping each request manageable.
# This is a batch size only. It never limits the length of the film.
PARTS_PER_ANSWER = 5

PLAN_CONTINUITY = """Plan one evolving film on a single clock. Render boundaries are technical.
Begin at the actual first image when supplied. Track each subject once, its identity, position,
scale, direction, action progress and sound across the whole duration. Distribute motion over
the available time. Each entry_anchor inherits the preceding exit_anchor. Never replay a
completed beat or reset a moving subject to its initial pose merely to fill another part.
Respect explicit returns, repetitions and transformations. Establish a coherent camera path.
Changes of viewpoint, lens, framing and motivated cuts are allowed. Specify when and why the
view changes, what the camera does, and how the same ongoing action looks from the new view.
Keep the horizon and camera behaviour consistent with the brief. If a final image is supplied,
approach it through plausible motion and reach it only at the end. Check every adjacent pair
for contradictory positions, repeated entrances, impossible camera instructions or lost action."""

PLAN_CONTINUITY += """
Use the control_card as a record of story progress. In state_before and entry_anchor identify
where each subject is and the effects of completed actions (position, objects held, clothing,
wetness, open doors, etc. when relevant). In state_after and exit_anchor record what changed,
what is finished and what remains in progress. Carry these consequences into the next part.
Give each successive part its own forward beat. A sustained action may span several parts.
Check the sequence in order and repair accidental returns, repeated milestones and missing
causes before returning it. Preserve deliberate flashbacks, loops and user-directed returns."""

TAKE_CONTINUITY = """Write only the current interval of the finished film. Apply these rules in
the draft and its review. At a continuation, the actual previous exit shown in the visual
evidence is the starting state. It outranks guessed opening positions in generated staging.
The 22-frame native AV prefix already contains the preceding movement. Describe its continuation
from the same instant, with consistent speed, direction, sound and subject identity. Reconcile
the rest of the action with the actual progress. If ahead of schedule, continue naturally
instead of rewinding. Depict each recurring subject once, even when several inputs show it.
Preserve visible distinctions, clothing, proportions, lighting and spatial relationships until
the action changes them. A change of view is allowed: describe a specific camera move or
motivated cut, the resulting view and the matching action across it. Keep the same world state
through a change of angle. A render boundary alone gives no reason to change composition.
Avoid contradictory framing, arbitrary zoom, dissolving into a reference, ghost copies and
unrequested reappearances. Express the result as positive, concrete, timed motion in H3.
Respect the user's explicit changes, including intentional transitions and repetitions."""

TAKE_CONTINUITY += """
Use story_progress to distinguish earlier events from the action to depict now. Earlier beats
are context. Carry their consequences forward. Never restage them as an introduction, recap,
new entrance or background duplicate. If someone has left a place, keep them outside it until
a motivated return. A new camera position does not move the subject back in time. In review,
compare the opening and every timed action with the previous exit and planned next beat.
Repair any regression, identity duplication or premature ending in the actual prompt text.
When a real exit differs from a planned one, bridge from what is visible to the next plausible
action without undoing completed events. Latest explicit user corrections take priority."""


# Location memory informs continuity; it is not an instruction to redraw
# everything that ever belonged to the location in the current camera view.
VISIBLE_FRAME_RULES = """Distinguish what is visible in the current frame from knowledge of the
larger location and earlier events. The actual preceding exit, when available, establishes
what the next view starts with; preserve world state without forcing off-screen surroundings
back into view. In scene staging and the text intended for H3, do not list objects that have
left the frame, previous surroundings or completed events merely because they remain in story
or location memory. Do not mention them negatively either: omit them from the visual wording
unless the screenplay or an explicit user instruction brings them back. Keep the memory in
planning context when useful; omission from a view does not erase the world or its consequences.
If the story intentionally reveals or returns to a different part of the space, describe the
camera movement or motivated edit and when and how the new view becomes visible. Camera motion,
angle changes and deliberate cuts remain available. Continue the current action and preserve
explicit user directions, required reference roles, exact speech and mandatory inputs."""

PLAN_CONTINUITY += "\n" + VISIBLE_FRAME_RULES
TAKE_CONTINUITY += "\n" + VISIBLE_FRAME_RULES


def story_progress(scenes, index):
    """Only screenplay facts. Never import other takes' prompts, reviews or corrections."""
    def anchor(i, keys):
        if not 0 <= i < len(scenes):
            return None
        scene = scenes[i]
        card = scene.get('control_card') or {}
        return dict(part=i+1, title=scene.get('title', ''),
                    **{key:card[key] for key in keys if card.get(key)})
    return dict(earlier_parts=list(range(1,index+1)),
                previous_planned_exit=anchor(index-1, ('state_after','exit_anchor')),
                current_part=index+1,
                next_planned_entry=anchor(index+1, ('state_before','entry_anchor')),
                later_parts=list(range(index+2,len(scenes)+1)),
                meaning='Part numbers refer to edited_screenplay. These are planned states. '
                        'Use the actual exit observation when available. Depict only current_part.')


def screenplay_batches(request, write):
    rows = request['existing_scenes']
    finished = []
    title = bible = ''
    elapsed = 0
    for start in range(0, len(rows), PARTS_PER_ANSWER):
        end = min(start + PARTS_PER_ANSWER, len(rows))
        batch = rows[start:end]
        duration = sum(row['timing']['requested_seconds'] for row in batch)
        edges = [{'part': i+1, 'input_contract': rows[i]['input_contract']}
                 for i in (0, len(rows)-1) if not start <= i < end
                 and any(label.get('role') in ('first_frame','last_frame')
                         for label in rows[i]['input_contract']['labels'])]
        section = dict(request, request_id=uid(), scene_count=len(batch), existing_scenes=batch,
                       story_bible=bible or request['story_bible'],
                       film_window=dict(first_part=start+1, last_part=end, parts_in_film=len(rows),
                                        start_seconds=elapsed, end_seconds=elapsed+duration,
                                        outside_boundary_images=edges,
                                        previous_action=[s['description'] for s in finished[-2:]],
                                        previous_exit=finished[-1]['control_card'] if finished else None))
        section['instruction'] = request.get('instruction','') + (
            f' Write ONLY parts {start+1} through {end} of {len(rows)}. Return exactly {len(batch)} scenes. '
            f'This interval is {elapsed} to {elapsed+duration} seconds of the full {request["total_duration"]} seconds. '
            'Use the original brief and its full timeline. Keep a compact global arc for the whole film in story_bible. '
            'Follow the prior exit without replaying it. Images outside this interval describe global boundaries only. '
            'Reach the ending only in the very last part. Use local times within each part.')
        result = write(section, start)
        if not finished:
            title, bible = result['title'], result['story_bible']
        finished.extend(result['scenes'])
        elapsed += duration
    return dict(title=title, story_bible=bible, scenes=finished)


def scope_prompt(request, target):
    """Keep the finished screenplay and only the requested part's production data."""
    row = request['all_scenes'][target]
    history = []
    for item in row.get('instruction_history', []):
        if item.get('kind') == 'director_review':
            continue
        text = item.get('text', '').strip()
        if not text:
            history.clear()
        elif not history or history[-1] != text:
            history.append(text)
    request['target_instructions_in_order'] = history
    request['part_count'] = len(request['all_scenes'])
    request['target_part'] = target + 1
    request['target_timing'] = row['timing']
    request['continuity'] = row['continuity']
    request['context_frames'] = row['context_frames']
    for key in ('all_scenes', 'accepted_history', 'reviewed_take', 'scene_memory',
                'previous_director_staging', 'original_user_idea_verbatim'):
        request.pop(key, None)
    reminder = request['user_brief_reminder']
    reminder['scene_instructions'] = [s for s in reminder['scene_instructions'] if s['index'] == target]
    reminder.pop('original_idea', None)
    request['continuous_instruction'] = (
        'edited_screenplay is the complete finished film. Write only target_part (one-based), '
        'using target_timing and the current input_contract. Match the ongoing action across '
        'any motivated change of angle. Only reach the ending in the final part. '
        'Apply target_instructions_in_order only here. The latest user_feedback_for_target '
        'overrides conflicts. Keep compatible earlier corrections, dialogue and reference roles. '
        'Do not rewrite the screenplay.')
    if target and row['continuity'] == 'extender':
        request['continuous_instruction'] += (
            ' The preceding video and sound are native continuation context. They have no numbered '
            'Video or Audio labels. Use numbered references only for explicitly listed inputs.')


def name_native_context(prompt, contract):
    """Keep sound and action instructions when the writer numbers unlabelled AV context."""
    for kind, name in (('Audio', 'sound'), ('Video', 'video')):
        if contract[kind.lower() + '_count'] == 0:
            prompt = re.sub(r'<' + kind + r'\s+[1-9]\d*>', 'the preceding ' + name + ' context', prompt)
    return prompt
