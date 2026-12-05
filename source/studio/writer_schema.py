"""Constrain native writer replies to the actual requested scene identity/count."""
import json


def prompt_fields(user):
    from .h3_prompt import BASE_FIELDS, REFERENCE_FIELDS
    try: packet = json.loads(user)
    except (ValueError, TypeError): return ()
    if not isinstance(packet, dict) or packet.get('schema') in ('studio.writer.extension.v1', 'studio.writer.prompt_review.v1', 'studio.director.restaging.v1', 'studio.director.scope.v1') or not isinstance(packet.get('target'), dict):
        return ()
    contract = packet.get('input_contract')
    mode = contract.get('h3_mode') if isinstance(contract, dict) else None
    return REFERENCE_FIELDS if mode == 'ref2va' else BASE_FIELDS if mode in ('t2va', 'i2va', 'l2va', 'fl2va') else ()


def native_system(system, user):
    # The native grammar already supplies the shape. Long unrelated stories
    # compete with the actual user's plan in small writers; retain all rules.
    from .writer_prompts import USER_INTENT_POLICY
    from .multireference_example import MULTIREFERENCE_RULES, MULTIREFERENCE_WRITER_EXAMPLE
    if 'STRUCTURE EXAMPLE' in system and USER_INTENT_POLICY in system:
        before, after = system.split('STRUCTURE EXAMPLE', 1)
        system = before + USER_INTENT_POLICY + after.split(USER_INTENT_POLICY, 1)[1]
    system = system.replace(MULTIREFERENCE_WRITER_EXAMPLE, MULTIREFERENCE_RULES)
    if 'FULL-REFERENCE EXAMPLE:' in system and 'For an unlabeled internal Extender prefix' in system:
        before, after = system.split('FULL-REFERENCE EXAMPLE:', 1)
        system = before + 'For an unlabeled internal Extender prefix' + after.split('For an unlabeled internal Extender prefix', 1)[1]
    try: packet = json.loads(user)
    except (ValueError, TypeError): packet = {}
    if isinstance(packet, dict) and (prompt_fields(user) or type(packet.get('scene_count')) is int):
        system += ('\nNATIVE BRIEF CHECK: First fill user_requirements with short verbatim excerpts from the '
                   'actual user idea and latest scene instructions covering concrete actions, objects, clothing, '
                   'timings, dialogue and camera requests. Then make the screenplay or prompt fulfill those '
                   'requirements in the appropriate scene. These excerpts are an internal checklist, not video text. '
                   'Extract from user text, not the generated draft; latest corrections take precedence.')
    if isinstance(packet, dict) and (packet.get('draft_screenplay') or packet.get('draft_h3_prompt')):
        system += ('\nNATIVE REVIEW: First fill review_findings with concrete discrepancies between the draft and '
                   'the original request: omitted objects, timing attached to the wrong event, hidden reactions, '
                   'camera contradictions, incomplete action or conflicting final states. Then return the complete '
                   'correction in the requested response format, resolving those findings. An empty list means no discrepancy was found.')
    fields = prompt_fields(user)
    if not fields: return system
    return system + ('\n\nNATIVE OUTPUT TRANSPORT: For this request, the JSON prompt field is an OBJECT, '
        'not a serialized string. Fill these exact keys with nonempty text values: '+', '.join(fields)+'. '
        'Each value contains only that section content, without repeating its heading. Studio serializes the '
        'headings and any endpoint alignment sentence deterministically. Write the complete action and shot clock '
        'inside '+('detailed_description' if 'detailed_description' in fields else 'integrated_multimodal_description')+
        '. Other response fields remain as requested. This transport rule overrides string-shaped examples.')


def serialize_native_reply(user, content):
    """Keep the public writer result unchanged; compile grammar-enforced sections."""
    fields = prompt_fields(user)
    if not fields: return content
    try: result = json.loads(content)
    except (ValueError, TypeError): return content
    sections = result.get('prompt') if isinstance(result, dict) else None
    if not isinstance(sections, dict): return content
    from .storage import StudioError
    if set(sections) != set(fields) or any(not isinstance(sections[k], str) or not sections[k].strip() for k in fields):
        raise StudioError('Сценарист не заполнил все разделы H3.', 502)
    prompt = '\n\n'.join(k+':\n'+sections[k].strip().removeprefix(k+':').lstrip() for k in fields)
    import re
    prompt = re.sub(r'<Shot\s+(\d+)>', r'[Shot \1]', prompt, flags=re.I)
    from .h3_prompt import normalize_generated_opening
    prompt, _ = normalize_generated_opening(prompt)
    packet = json.loads(user)
    mode = packet['input_contract']['h3_mode']
    if mode in ('i2va', 'l2va', 'fl2va'):
        from .h3_prompt import alignment_prefix
        timing = packet.get('target_timing') or packet['all_scenes'][packet['target']['scene_index']]['timing']
        last_shot = max([int(n) for n in re.findall(r'\[Shot (\d+)\]', prompt)], default=1)
        prompt = alignment_prefix(mode, timing['last_sampled_frame_seconds'], last_shot)+'\n\n'+prompt
    result['prompt'] = prompt
    return json.dumps(result, ensure_ascii=False)


def response_format(user):
    try:packet=json.loads(user)
    except (ValueError,TypeError):return {'type':'json_object'}
    if not isinstance(packet,dict):return {'type':'json_object'}
    target=packet.get('target')
    if packet.get('schema') == 'studio.director.scope.v1':
        schema={'type':'object','properties':{'requirements':{'type':'array','items':{'type':'object',
            'properties':{'id':{'type':'integer'},'scene_indices':{'type':'array','items':{'type':'integer'}}},
            'required':['id','scene_indices'],'additionalProperties':False}}},
            'required':['requirements'],'additionalProperties':False}
    elif packet.get('schema') == 'studio.director.restaging.v1':
        schema={'type':'object','properties':{'guidance':{'type':'string','minLength':1,'maxLength':6000}},
                'required':['guidance'],'additionalProperties':False}
    elif packet.get('schema') == 'studio.director.review.v1':
        schema={'type':'object','properties':{'decision':{'type':'string','enum':['accept','retry']},
                'observations':{'type':'string'},'feedback':{'type':'string'}},
                'required':['decision','observations','feedback'],'additionalProperties':False}
    elif packet.get('schema') == 'studio.writer.prompt_review.v1':
        schema={'type':'object','properties':{'edits':{'type':'array','items':{
            'type':'object','properties':{'old':{'type':'string','minLength':1},'new':{'type':'string'}},
            'required':['old','new'],'additionalProperties':False}}},'required':['edits'],'additionalProperties':False}
        if packet.get('reconcile_scene_context'):
            schema['properties'].update(description={'type':'string'}, control_card={'type':'object',
                'properties':{key:{'type':'string'} for key in ('entry_anchor','exit_anchor','viewpoint','visible','state_before','cause','state_after','path','voice','audio_authority','location_id')},
                'required':['entry_anchor','exit_anchor']})
            schema['required'] += ['description','control_card']
    elif packet.get('schema') == 'studio.writer.extension.v1':
        count = packet.get('extension', {}).get('count')
        if type(count) is not int or not 1 <= count <= 12:return {'type':'json_object'}
        scene={'type':'object','properties':{'title':{'type':'string'},'description':{'type':'string'},
            'control_card':{'type':'object','properties':{'entry_anchor':{'type':'string'},'exit_anchor':{'type':'string'},'location_id':{'type':'string'}},
                            'required':['entry_anchor','exit_anchor','location_id']}},'required':['title','description','control_card'],'additionalProperties':False}
        schema={'type':'object','properties':{'scenes':{'type':'array','minItems':count,'maxItems':count,'items':scene}},
                'required':['scenes'],'additionalProperties':False}
    elif isinstance(target,dict) and isinstance(target.get('scene_id'),str) and type(target.get('scene_index')) is int:
        schema={'type':'object','properties':{
            'scene_id':{'type':'string','const':target['scene_id']},
            'scene_index':{'type':'integer','const':target['scene_index']},
            'prompt':{'type':'string'}},'required':['scene_id','scene_index','prompt'],'additionalProperties':False}
        fields = prompt_fields(user)
        if fields:
            schema['properties']['prompt'] = {'type':'object','properties':{key:{'type':'string','minLength':1} for key in fields},
                                             'required':list(fields),'additionalProperties':False}
        if packet.get('reconcile_scene_context'):
            schema['properties'].update(description={'type':'string'}, control_card={'type':'object',
                'properties':{key:{'type':'string'} for key in ('entry_anchor','exit_anchor','viewpoint','visible','state_before','state_after','path','voice','audio_authority','location_id')},
                'required':['entry_anchor','exit_anchor']})
            schema['required'] += ['description','control_card']
    elif type(packet.get('scene_count')) is int and 1<=packet['scene_count']<=24:
        scene={'type':'object','properties':{'title':{'type':'string'},'description':{'type':'string'},
            'continuity':{'type':'string','enum':['none','guide','extender','masked_av']},
            'control_card':{'type':'object','properties':{key:{'type':'string'} for key in ('entry_anchor','exit_anchor','viewpoint','visible','state_before','cause','state_after','path','voice','audio_authority','location_id')},'required':['location_id','viewpoint','visible','state_before','cause','state_after','entry_anchor','exit_anchor']}},
            'required':['title','description','continuity','control_card'],'additionalProperties':False}
        schema={'type':'object','properties':{'title':{'type':'string'},'story_bible':{'type':'string'},
            'scenes':{'type':'array','minItems':packet['scene_count'],'maxItems':packet['scene_count'],'items':scene}},
            'required':['title','story_bible','scenes'],'additionalProperties':False}
    else:return {'type':'json_object'}
    if packet.get('draft_h3_prompt') and packet.get('user_feedback_for_target'):
        schema['properties']['feedback_assessment'] = {'type':'string','enum':['applied','not_applied','uncertain']}
        schema['required'].append('feedback_assessment')
    if packet.get('draft_screenplay') or packet.get('draft_h3_prompt'):
        schema['properties'] = {'review_findings': {'type':'array','items':{'type':'string'}}, **schema['properties']}
        schema['required'] = ['review_findings', *schema['required']]
    if prompt_fields(user) or type(packet.get('scene_count')) is int:
        schema['properties'] = {'user_requirements': {'type':'array','items':{'type':'string'}}, **schema['properties']}
        schema['required'] = ['user_requirements', *schema['required']]
    return {'type':'json_schema','json_schema':{'name':'studio_writer_reply','strict':True,'schema':schema}}
