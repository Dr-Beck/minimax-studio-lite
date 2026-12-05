"""Restore an edit's source window and saved prompt without a writer call."""
import copy


def restore_edit(service, project, scene, recipe):
    config = recipe['config']
    replacement = config.get('clip_replacement')
    saved = copy.deepcopy(recipe.get('edit_snapshot'))
    if replacement:
        from .clip_edit import extract_window, reference_fingerprint
        from .render_spec import digest_json
        state = project['clip_editor']
        selection = copy.deepcopy(replacement['selection'])
        state.update(source=copy.deepcopy(replacement['source']), selection=selection,
                     audio_mode=replacement.get('audio_mode', 'original'),
                     auto_color=replacement.get('auto_color', True),
                     resolution_mp=replacement.get('resolution_mp', recipe['resolution_mp']),
                     generation_steps=scene.get('steps', 6), lora=copy.deepcopy(scene.get('generation', {})))
        region=config.get('render_spec', {}).get('edit_region')
        if region:
            state.update(region=copy.deepcopy(region),region_selection=selection['signature'])
        else:
            state.pop('region',None);state.pop('region_selection',None)
        if not saved:
            cached = state.get('selection_cache', {}).get(selection['signature'])
            if cached:
                saved, rect = copy.deepcopy(cached['snapshot']), cached['content_rect']
            else:
                saved, rect = extract_window(service.store, project, selection, megapixels=state['resolution_mp'])
            state['content_rect'] = rect
        else:
            state['content_rect'] = copy.deepcopy(replacement['content_rect'])
        # Internal window/context videos are inputs of the edit, not user refs.
        internal = {config['edit_source'].get('asset_id')}
        guides = config.get('render_spec', {}).get('boundary_guides', {})
        internal.update(guides.get(k) for k in ('head_asset_id', 'tail_asset_id', 'exit_asset_id'))
        project['references'] = [a for a in project.get('references', []) if a['id'] not in internal]
        agreement = copy.deepcopy(replacement['agreement'])
        if not recipe['project_snapshot'].get('clip_editor'):
            state['messages'] = copy.deepcopy((recipe.get('edit_snapshot') or {}).get('_edit_agreement', {}).get('messages')) or [{'role':'user','text':agreement.get('change','Повтор сохранённого дубля')}]
        agreement.update(references=reference_fingerprint(project), conversation=digest_json(state['messages']),
                         selection=selection['signature'])
        state.update(agreement=agreement, prepared_prompt={'prompt':recipe['prompt'], 'agreement':copy.deepcopy(agreement), 'author':'external_agent'})
        for key in ('_replay_profile', 'generation', 'steps', 'seed', 'seed_mode'):
            if key in scene:saved['scenes'][0][key] = copy.deepcopy(scene[key])
        state['snapshot'] = saved
        state.pop('reference_agreement', None)
    else:
        if not saved:
            from .take_edit import prepare_snapshot
            saved = prepare_snapshot(service.store, project, scene['index'], config['edit_source'])
            original_id = config['edit_source'].get('asset_id')
            saved['references'].extend(a for a in project.get('references', []) if a['id'] != original_id)
        scene['_replay_edit'] = {k:copy.deepcopy(v) for k,v in saved.items() if k=='references' or k.startswith(('_take_edit','_edit_'))}
