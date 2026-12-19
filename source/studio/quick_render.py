"""Explicit reuse of the current text, without an internal writer call."""
from .storage import StudioError


def dispatch(console, action, pid, data):
    service, store = console.service, console.store
    with store.lock:
        project = store.get(pid)
        data.setdefault('revision', project['revision'])
        project = service.checked(pid, data)
        index = data.get('scene_index', 0)
        if type(index) is not int or not 0 <= index < len(project['scenes']):
            raise StudioError('Укажите существующую scene_index.')
        from .long_motion_worker import references, start
        if data.get('preview') is True and action in ('render', 'reroll'):
            if project.get('workspace') == 'clip_edit':
                raise StudioError('Превью правки видео пока недоступно; можно запустить обычную правку.', 409)
            if project['scenes'][index].get('generation_mode', 'standard') == 'standard' and references(project, index):
                raise StudioError('Превью длинного движения пока недоступно; можно запустить обычную генерацию.', 409)
        if action == 'render' and (data.get('fallback_take_id') or data.get('fallback_parent_take_id')):
            return service.render(pid, index, {'revision': project['revision'],
                **{key: data[key] for key in ('fallback_take_id', 'fallback_parent_take_id', 'retake', 'reuse_seed', 'preview') if key in data}})
        if project.get('workspace') == 'clip_edit':
            if action == 'confirm_prompt':
                editor = project['clip_editor']
                prompt = data.get('prompt') or editor.get('prepared_prompt', {}).get('prompt')
                return service.clip_editor.prepare_external(pid, {'revision': project['revision'], 'prompt': prompt, 'change': editor.get('agreement', {}).get('change', '')})
            options = {k: data[k] for k in ('steps', 'resolution_mp', 'seed', 'seed_mode') if k in data}
            if any(k in data for k in ('prompt', 'generation', 'duration')):
                raise StudioError('Для правки видео сохраните промпт через edit_prompt, LoRA через edit_lora, интервал через select_range. Затем render/reroll сохранят этот текст.', 409)
            if action == 'reroll':
                options['seed_mode'] = 'random'
            prep = console.prepare(pid, {'revision': project['revision'], 'kind': 'edit', 'options': options})
            return console.dispatch('run', pid, {'prepared_id': prep['prepared_id']})
        if action in ('render', 'reroll') and project['scenes'][index].get('generation_mode', 'standard') == 'standard' and references(project, index):
            options = dict(data, scene_index=index)
            if action == 'reroll':
                options['seed_mode'] = 'random'
            return start(service, pid, options)
        fields = ('prompt', 'steps', 'generation', 'seed', 'seed_mode', 'duration')
        scene = {'index': index, **{key: data[key] for key in fields if key in data}}
        if action == 'reroll':
            scene['seed_mode'] = 'random'
        if data.get('confirm_prompt', True):
            scene['confirm_prompt'] = True
        patch = {'revision': project['revision'], 'scenes': [scene]}
        if 'resolution_mp' in data:
            patch['resolution_mp'] = data['resolution_mp']
        project = store.update(pid, patch)
        if action == 'confirm_prompt':
            return {'project_id': pid, 'revision': project['revision'], 'scene_index': index,
                    'prompt': project['scenes'][index]['prompt'], 'writer_called': False}
        if not project['plan_approved'] and data.get('approve_plan', True):
            service.approve(pid, {'revision': project['revision']})
            project = store.get(pid)
        prep = console.prepare(pid, {'revision': project['revision'], 'scene_index': index,
                                     **({'motion_full_steps': True} if data.get('motion_full_steps') is True else {}),
                                     **({'motion_target_take_id': data['motion_target_take_id']} if data.get('motion_target_take_id') else {}),
                                     **({'scene_duration_override': data['motion_duration']} if 'motion_duration' in data else {})})
        return {**console.dispatch('run', pid, {'prepared_id': prep['prepared_id'], **({'preview': True} if data.get('preview') is True else {}), **({'retake': True} if data.get('retake') is True else {}), **({'reuse_seed': True} if data.get('reuse_seed') is True else {})}),
                'prepared_id': prep['prepared_id'], 'writer_called': False}
