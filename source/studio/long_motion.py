"""Prepare one selected long video as scene-scoped H3 references, resumably."""
import copy
import math
import re
import threading

from .storage import StudioError, atomic_json, contained, identifier, read_json

_lock = threading.RLock()


def parts_for_duration(duration):
    if type(duration) not in (int, float) or not math.isfinite(duration) or not 2 <= duration <= 60.01:
        raise StudioError('Выберите участок движения от 2 до 60 секунд.')
    frames = round(duration * 24)
    # The first reference fits 360 frames; later ones reserve 22 of 360.
    count = 1 if frames <= 360 else 1 + math.ceil((frames-360) / 338)
    # Make every non-final output land exactly on H3's 5+17N grid (or
    # 17N delivered frames with a 22-frame prefix). This keeps the tail used
    # by the next Extender aligned to the selected reference cut; only the
    # final segment may need the existing export duration normalization.
    while True:
        boundaries = [0]
        for index in range(count-1):
            remaining = count-index-1
            low=max(48,frames-boundaries[-1]-338*remaining)
            high=min(360 if index==0 else 338,frames-boundaries[-1]-48*remaining)
            candidates=[n for n in range(low,high+1) if n%17 == (5 if index==0 else 0)]
            if not candidates: break
            ideal=(frames-boundaries[-1])/(remaining+1)
            boundaries.append(boundaries[-1]+min(candidates,key=lambda n:abs(n-ideal)))
        if len(boundaries)==count:
            boundaries.append(frames)
            break
        count+=1
        if count*48 > frames:
            raise StudioError('Не удалось согласовать выбранный участок с кадровой сеткой H3.')
    return [{'index':i, 'start':boundaries[i]/24, 'end':boundaries[i+1]/24,
             'duration':(boundaries[i+1]-boundaries[i])/24,
             'reference_start':max(0,boundaries[i]-(22 if i else 0))/24,
             'reference_end':boundaries[i+1]/24, 'reference_context_frames':22 if i else 0}
            for i in range(count)]


def _fallback_prompt(project, scene, labels, part, original_prompt=''):
    identities = ' '.join(f"<{r['label']}>: {r.get('description') or r.get('role') or 'reference'}."
                          for r in labels if r['kind'] in ('image','video','audio'))
    intent = project.get('idea') or scene.get('description') or 'Continue the selected motion.'
    dialogue = ' '.join(dict.fromkeys(re.findall(r'<d>.*?</d>', scene.get('prompt') or '', flags=re.S | re.I)))
    if part['index']:
        for tag in re.findall(r'<d>.*?</d>', original_prompt, flags=re.S | re.I):
            if tag in dialogue: continue
            words=re.sub(r'^\s*\[[^\]]+\]\s*','',re.sub(r'</?d>','',tag,flags=re.I)).strip()
            if words: intent=intent.replace(words,'[earlier dialogue]')
    speech_policy=(' Do not repeat earlier dialogue; speak only the lines assigned to this interval.'
                   if part['index'] else '')
    directions=re.sub(r'<d>.*?</d>','',scene.get('prompt') or '',flags=re.S|re.I)
    valid={r['label'] for r in labels}
    directions=re.sub(r'<((?:Picture|Video|Audio)\s+\d+)>',
                      lambda m:m.group(0) if m.group(1) in valid else '[reference unavailable]',directions)
    directions=re.sub(r'(?im)^\s*(?:subject_definitions|summary|retention_analysis|detailed_description|integrated_multimodal_description|overall_soundscape|non_diegetic_music)\s*:', '',directions)
    directions=re.sub(r'\[Shot\s+\d+\]','',directions,flags=re.I)
    directions=' '.join(directions.split())
    if directions: directions=' User scene directions: '+directions
    intent=' '.join(str(intent).split())
    return (f'subject_definitions: {identities}\n\nsummary: [reference generation] {intent}\n\n'
            f'retention_analysis: Preserve the subject, appearance, location and requested sound.\n\n'
            f'detailed_description: [Shot 1] {intent} {dialogue}{speech_policy}{directions}\n\n'
            'overall_soundscape: Follow the user’s specified sound and dialogue.\n\nnon_diegetic_music: N/A')


def _dialogue_for_part(text, part):
    """Keep timed shot dialogue in its window; untimed lines belong to part one."""
    shots=list(re.finditer(r'\[Shot\s+(\d+)\](?:\s+At\s+(\d+):(\d+(?:\.\d+)?))?',text,re.I))
    def keep(match):
        preceding=next((s for s in reversed(shots) if s.start()<match.start()),None)
        if preceding and preceding.group(2) is not None:
            at=int(preceding.group(2))*60+float(preceding.group(3))
            return match.group(0) if part['start'] <= at < part['end'] else ''
        return match.group(0) if part['index']==0 else ''
    return re.sub(r'<d>.*?</d>',keep,text,flags=re.S|re.I)


def _scene_prompt(source, source_scene, target, index, remap, part):
    from .media_inputs import input_contract
    from .h3_prompt import validate_h3_prompt
    before = input_contract(source, source_scene['index'], require_complete=False)
    after = input_contract(target, index, require_complete=False)
    new_labels = {(x['asset_id'],x['kind']):x['label'] for x in after['labels']}
    label_map = {x['label']:new_labels.get((remap.get(x['asset_id'],x['asset_id']),x['kind'])) for x in before['labels']}
    text = _dialogue_for_part(source_scene.get('prompt') or '',part)
    def replace(match):
        mapped = label_map.get(match.group(1))
        return '<'+mapped+'>' if mapped else match.group(0)
    text = re.sub(r'<((?:Picture|Video|Audio)\s+\d+)>', replace, text)
    if index:
        text = re.sub(r'(?m)^(detailed_description:)\s*',
                      lambda m:m.group(1)+'\nDo not repeat earlier dialogue; speak only the lines assigned to this interval.\n',
                      text,count=1)
    try:
        return validate_h3_prompt(text, after['picture_count'], video_count=after['video_count'],
                                  audio_count=after['audio_count'], h3_mode=after['h3_mode'])
    except StudioError:
        return _fallback_prompt(source, {**source_scene,'prompt':text}, after['labels'],part,source_scene.get('prompt') or '')


def prepare(service, project_id, payload, *, cancelled=None):
    """Create/reuse a linked native-scene project; every split is immutable and scoped."""
    from .media_inputs import asset_path, upload_asset
    from .motion.film import _clone_reference
    from .clip_edit import reference_roles
    store=service.store
    run_id=identifier(payload.get('request_id'))
    asset_id=identifier(payload.get('asset_id'))
    root=store.project_dir(project_id)
    receipt_path=contained(root, 'long-motion/'+run_id+'.json')
    def check_cancelled():
        if cancelled and cancelled():
            raise StudioError('Подготовка длинного движения остановлена; уже созданные части сохранены.',409,code='cancelled')
    with _lock:
        check_cancelled()
        receipt=read_json(receipt_path)
        if receipt:
            if receipt.get('source_asset_id') != asset_id or receipt.get('source_project_id') != project_id:
                raise StudioError('Этот номер запуска уже относится к другому исходнику.',409)
            source=receipt['source_snapshot']
            child_id=receipt['project_id']
            parts=receipt['parts']
            if receipt.get('status') == 'ready':
                child=store.get(child_id)
                result={k:copy.deepcopy(receipt[k]) for k in ('project_id','source_project_id','source_asset_id','parts')}
                result['revision']=child['revision']
                return result
        else:
            with store.lock:
                source=store.get(project_id)
                if payload.get('revision') != source['revision']:
                    from .storage import revision_error
                    raise revision_error(source, payload.get('revision'))
                asset=next((a for a in source.get('references',[]) if a.get('id')==asset_id),None)
                if not asset or asset.get('kind')!='video' or not (asset.get('video_reference') or {}).get('long_motion'):
                    raise StudioError('Выберите видеореференс с включённым длинным режимом.',409)
                selection=asset['video_reference']
                parts=parts_for_duration(selection['end']-selection['start'])
                index=payload.get('scene_index',0)
                if type(index) is not int or not 0 <= index < len(source['scenes']):
                    raise StudioError('Сцена не найдена.',404)
                scoped_id = asset.get('motion_scene_id') or asset.get('reference_scene_id')
                if scoped_id and scoped_id != source['scenes'][index]['id']:
                    raise StudioError('Выберите движение, привязанное к этой сцене.',409)
                options=payload.get('render_options') or {}
                if not isinstance(options,dict):raise StudioError('Некорректные настройки генерации.')
                for key in ('prompt','steps','generation','seed','seed_mode','quality','attention','face_refine'):
                    if key in options: source['scenes'][index][key]=copy.deepcopy(options[key])
                if 'resolution_mp' in options: source['resolution_mp']=options['resolution_mp']
                child=store.prepare_create({'title':source['title']+' · длинное движение', 'idea':source.get('idea',''),
                    'scene_count':len(parts),'scene_duration':parts[0]['duration'],
                    'aspect_ratio':source['aspect_ratio'],'resolution_mp':source.get('resolution_mp',.6)})
                child_id=child['id']
                receipt={'schema':'studio.long_motion.prepare.v1','request_id':run_id,'source_project_id':project_id,
                    'source_asset_id':asset_id,'source_scene_index':index,'project_id':child_id,'parts':parts,
                    'source_snapshot':copy.deepcopy(source),'child_draft':child,'status':'preparing'}
                atomic_json(receipt_path,receipt)
        asset=next(a for a in source['references'] if a['id']==asset_id)
        base=source['scenes'][receipt['source_scene_index']]
        try:
            child=store.get(child_id)
        except StudioError as exc:
            if exc.status != 404: raise
            if receipt.get('child_created'):
                raise StudioError('Связанный проект длинного движения не найден. Восстановите его перед продолжением.',409) from exc
            child=copy.deepcopy(receipt['child_draft'])
            child['long_motion_source']={'project_id':project_id,'asset_id':asset_id,'request_id':run_id}
            child['notes']=source.get('notes','')
            child['story_bible']=source.get('story_bible','')
            for key in ('output_processing','motion_exact_aspect'):
                if key in source: child[key]=copy.deepcopy(source[key])
            child['plan']=source.get('plan','') or source.get('idea','') or 'Длинное движение'
            child['plan_approved']=True
            for i, part in enumerate(parts):
                scene=child['scenes'][i]
                for key in ('seed','seed_mode','steps','generation','quality','attention','face_refine','refmods','control_card','location','continuity_guide'):
                    if key in base: scene[key]=copy.deepcopy(base[key])
                scene.update(title=f'Движение · часть {i+1}',description=base.get('description') or source.get('idea',''),
                    duration=part['duration'],duration_custom=True,continuity='none' if i==0 else 'extender',context_frames=22)
            child=store.save(child,'long_motion_child')
            receipt['child_created']=True
            atomic_json(receipt_path,receipt)
        roles=reference_roles(source)
        remap={a.get('long_motion_source_asset_id'):a['id'] for a in child['references'] if a.get('long_motion_source_asset_id')}
        active_refs=[a for a in source.get('references',[]) if not (a.get('motion_scene_id') or a.get('reference_scene_id')) or (a.get('motion_scene_id') or a.get('reference_scene_id'))==base['id']]
        long_refs=[a for a in active_refs if a.get('kind')=='video' and (a.get('video_reference') or {}).get('long_motion')]
        for original in active_refs:
            check_cancelled()
            if original in long_refs or original['id'] in remap:
                continue
            attached=_clone_reference(store,source,child,original,remap)
            attached['long_motion_source_asset_id']=original['id']
            role=roles.get(original['id'],{})
            if isinstance(role,dict) and role.get('description'): attached['description']=role['description']
            child['references'].append(attached)
            child=store.save(child,'long_motion_shared_reference')
        for row in child['references']:
            if row.get('speaker_asset_id') in remap: row['speaker_asset_id']=remap[row['speaker_asset_id']]
        child=store.save(child,'long_motion_bind_references')
        for part in parts:
            check_cancelled()
            index=part['index']; scene_id=child['scenes'][index]['id']
            part['reference_asset_ids']=part.get('reference_asset_ids',{})
            for n, original in enumerate(long_refs):
                check_cancelled()
                edit=original.get('video_reference') or {}
                duration=edit['end']-edit['start']
                start=part['reference_start']; end=min(part['reference_end'],duration)
                if end-start < 5/24:
                    part.setdefault('reference_warnings',[]).append(f"Видео «{original.get('name') or 'Референс'}»: для части {index+1} нет доступного участка.")
                    continue
                token=run_id+'_'+str(index)+'_'+str(n)
                existing=next((a for a in child['references'] if a.get('upload_id')==token),None)
                if existing is None:
                    role=roles.get(original['id'],{})
                    description=role.get('description',original.get('description','')) if isinstance(role,dict) else original.get('description','')
                    result=upload_asset(store,child_id,child['revision'],asset_path(store,project_id,original),original['name'],'reference',
                        upload_id=token,motion_scene_id=scene_id,description=description,
                        video_edit={'start':start,'end':end,'role':edit.get('role','motion'),
                        'include_audio':bool(original.get('has_audio')),'strict_motion':edit.get('strict_motion',False),
                        'strict_motion_mp':edit.get('strict_motion_mp',.3),'long_motion':False})
                    child=store.get(child_id)
                else:
                    result=existing
                part['reference_asset_ids'][original['id']]=result['id']
                if original['id']==asset_id: part['reference_asset_id']=result['id']
                if end < part['reference_end']:
                    part.setdefault('reference_warnings',[]).append(f"Видео «{original.get('name') or 'Референс'}»: в части {index+1} выбранный участок заканчивается на {duration:.2f} с.")
            part['scene_id']=scene_id
            receipt['parts']=parts
            atomic_json(receipt_path,receipt)
        for part in parts:
            index=part['index']
            child['scenes'][index]['prompt']=_scene_prompt(source,base,child,index,{**remap,**part['reference_asset_ids']},part)
        child=store.save(child,'long_motion_prompts_ready')
        receipt.update(status='ready',revision=child['revision'])
        atomic_json(receipt_path,receipt)
        return {k:copy.deepcopy(receipt[k]) for k in ('project_id','revision','source_project_id','source_asset_id','parts')}
