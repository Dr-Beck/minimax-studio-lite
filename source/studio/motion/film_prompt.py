"""Prepare one reusable, scoped visual and audio plan for a Motion film."""
import json
import logging

from ..storage import StudioError

RULES = '''Return only JSON with this exact structure:
{"appearance":"", "location":"", "lighting_style":"", "sound":"", "music":"",
 "parts":[{"index":0,"staging":"","speech":"","sound":""}]}.
Read the original request and accepted edits in order; later edits override only conflicts.
Write descriptions for H3 in English. Keep exact spoken words and titles in the original language and script.
Describe stable identity, clothing, place, light and style in the global fields; preserve the initial appearance.
Global fields must not contain choreography, sequential actions or camera movements.
When the author leaves a visual detail open, choose one concise consistent visual solution for the film without adding events or words; avoid unexpected changes in performer, costume, location or lighting.
Preserve exact spoken words in their original language and script, assigned only to their actual part.
Keep requested music and sound in the appropriate global or part field. Do not invent words or music.
Each part must appear exactly once using the supplied index and real absolute time interval.
The normalized timeline and attached motion video define movement, order, framing and timing only for the current clip.
Part staging must cover only that part; never move future actions earlier or repeat the whole story.
Do not output editor instructions, revision history, editing commands or instructions about this task.
Titles are overlaid separately: preserve their timing and exact spelling in the input; do not recreate text in the image.'''


def _fallback(story, parts, reason=''):
    revisions = story.get('revision_instructions')
    if revisions is None:
        revisions = [story.get('instruction') or '']
    if not isinstance(revisions, list) or any(not isinstance(x, str) for x in revisions):
        raise StudioError('Не удалось прочитать историю принятых правок сценария.', 409)
    return {'schema':'studio.motion.film_prompt.v1', 'source':'fallback' if len(parts)>1 else 'single',
            'appearance':story.get('visual_description') or '', 'location':'', 'lighting_style':'', 'sound':'', 'music':'',
            'parts':[{'index':p['index'],'staging':'','speech':'','sound':''} for p in parts],
            'context':{'brief':story.get('brief') or '', 'revisions':revisions},
            'warning':('Не удалось разделить общий замысел на части: проверьте движение, речь и музыку в каждом фрагменте.' if len(parts)>1 else ''),
            'reason':reason}


def prepare(service, story, parts, cancelled=None):
    """Use only the configured local writer; retain an explicit usable fallback."""
    fallback = _fallback(story, parts)
    if len(parts)<=1:
        return fallback
    try:
        settings=service.planner.writer_settings()
        if settings.get('provider') not in ('local','builtin'):
            return _fallback(story,parts,'local_writer_not_selected')
        from ..director_context import writer_authorized
        from ..llm import writer_config
        request={'brief':story.get('brief',''), 'visual_description':story.get('visual_description',''),
                 'revision_instructions':fallback['context']['revisions'], 'titles':story.get('titles',[]),
                 'parts':[{k:p[k] for k in ('index','start','end','duration','description')} for p in parts]}
        def stopped():
            shutdown=getattr(service,'_motion_shutdown',None)
            return bool((cancelled and cancelled()) or service.closing.is_set() or (shutdown and shutdown.is_set()))
        if stopped(): raise InterruptedError('Сборка остановлена.')
        token=writer_authorized.set(True)
        try:
            # Freeze the locally verified provider for the entire call.
            with writer_config(settings):
                result=service.planner.call(RULES,json.dumps(request,ensure_ascii=False),cancelled=stopped)
        finally:
            writer_authorized.reset(token)
        if stopped(): raise InterruptedError('Сборка остановлена.')
        if not isinstance(result,dict): raise ValueError('not an object')
        keys=('appearance','location','lighting_style','sound','music')
        if any(not isinstance(result.get(k),str) or len(result[k])>12000 for k in keys): raise ValueError('invalid global fields')
        rows=result.get('parts')
        if not isinstance(rows,list) or len(rows)!=len(parts): raise ValueError('invalid part count')
        expected={p['index'] for p in parts}; seen=set()
        for row in rows:
            if not isinstance(row,dict) or type(row.get('index')) is not int or row['index'] not in expected or row['index'] in seen:
                raise ValueError('invalid part index')
            if any(not isinstance(row.get(k),str) or len(row[k])>12000 for k in ('staging','speech','sound')):
                raise ValueError('invalid part fields')
            seen.add(row['index'])
        return {'schema':'studio.motion.film_prompt.v1','source':'local_writer',**{k:result[k] for k in keys},
                'parts':[{k:row[k] for k in ('index','staging','speech','sound')} for row in rows], 'warning':''}
    except Exception as exc:
        if (cancelled and cancelled()) or service.closing.is_set() or getattr(service,'_motion_shutdown',None) and service._motion_shutdown.is_set():
            raise
        detail=type(exc).__name__
        if isinstance(exc,AttributeError) and getattr(exc,'name',None): detail+=':'+str(exc.name)
        if isinstance(exc,ValueError) and str(exc) in ('not an object','invalid global fields','invalid part count','invalid part index','invalid part fields'):
            detail+=':'+str(exc)
        logging.getLogger(__name__).warning('Motion film prompt map fallback: %s',detail)
        return _fallback(story,parts,'local_writer_unavailable_or_invalid:'+detail)


def build(story, part, labels, asset_id, prompt_map):
    from .video_take import _prompt
    from ..h3_prompt import ref_keyframe_anchors
    from ..render_spec import render_timing
    def without_titles(text):
        text=str(text or '')
        for title in story.get('titles',[]):
            literal=title.get('text','') if isinstance(title,dict) else ''
            if literal: text=text.replace(literal,'[exact lettering added in final overlay]')
        return text
    m=prompt_map or _fallback(story,[part])
    row=next((x for x in m['parts'] if x['index']==part['index']),{'staging':'','speech':'','sound':''})
    global_text='\n'.join(f'{name}: {without_titles(m.get(key))}' for name,key in
        (('Appearance','appearance'),('Location','location'),('Lighting and style','lighting_style')) if m.get(key))
    movement=without_titles(part['description'])
    if row.get('staging'): movement+='\nPart-specific staging: '+without_titles(row['staging'])
    prompt=_prompt(global_text, movement, labels,asset_id)
    if m.get('context'):
        ctx=m['context']; context='\n'.join([without_titles(ctx.get('brief','')),*[without_titles(x) for x in ctx.get('revisions',[]) if x]])
        if context:
            prompt=prompt.replace('\n\noverall_soundscape:', '\n\nOriginal context for appearance, sound and exact dialogue only; the current part timeline and reference video override all actions or camera directions in this context. Editor instructions are not scene actions.\n'+context+'\n\noverall_soundscape:',1)
    sound='\n'.join(without_titles(x) for x in (m.get('sound'),row.get('sound'),row.get('speech')) if x)
    if sound: prompt=prompt.replace('Natural location sound synchronized with the action.',sound)
    if m.get('music'): prompt=prompt.replace('non_diegetic_music:\nN/A','non_diegetic_music:\n'+without_titles(m['music']))
    if story.get('titles'): prompt=prompt.replace('Render a natural human performer and real furnishings.', 'Render a natural human performer and real furnishings. Exact lettering will be added as a separate overlay; do not invent lettering.')
    pictures=[x for x in labels if x.get('kind')=='image']
    anchors=ref_keyframe_anchors(render_timing(part['duration'])['last_sampled_frame_seconds'],pictures)
    if anchors:
        prompt=prompt.replace('subject_definitions:\n','subject_definitions:\n'+anchors+'\n',1)
        prompt=prompt.replace('detailed_description:\n','detailed_description:\n'+anchors+'\n',1)
    return prompt
