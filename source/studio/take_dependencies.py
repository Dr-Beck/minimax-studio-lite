"""Dependencies of a rendered take, independent of its position in the film."""
def uses_previous(config):
    endpoint = config.get('render_spec', {}).get('continuous_endpoint') is True
    if config.get('generation_mode', 'standard') != 'standard' and not endpoint:
        return False
    return config.get('continuity', 'extender' if config.get('previous_take_id') else 'none') != 'none'


def needs_previous(scene, index):
    return bool(index and (scene.get('generation_mode', 'standard') == 'standard'
                           or scene.get('continuous_endpoint') is True)
                and scene.get('continuity', 'none') != 'none')


def dependencies(take):
    config = take.get('config', {})
    result = {config['previous_take_id']} if uses_previous(config) and config.get('previous_take_id') else set()
    if config.get('boundary_parent_take_id'):
        result.add(config['boundary_parent_take_id'])
    memory = config.get('render_spec', {}).get('scene_memory', {})
    result.update(row['take_id'] for row in memory.get('sources', []) if row.get('take_id'))
    return result


def invalidate_dependents(project, index, replaced_id):
    changed = {replaced_id} if replaced_id else set()
    for scene in project['scenes'][index + 1:]:
        scene.pop('scene_memory', None)
        if scene.get('prompt', '').strip():
            scene['prompt_stale'] = True
        for take in scene.get('takes', []):
            if dependencies(take) & changed:
                take['stale'] = True
                changed.add(take['id'])
        if scene.get('accepted_take_id') in changed:
            scene['accepted_take_id'] = None
            scene['status'] = 'stale' if scene.get('takes') else 'draft'
    for output in project.get('exports', []):
        output['stale'] = True


def with_previous(project, index):
    """Use an available continuation source without marking it user-approved."""
    if not needs_previous(project['scenes'][index], index) or project['scenes'][index-1].get('accepted_take_id'):
        return project
    previous = project['scenes'][index-1]
    take = next((t for t in reversed(previous['takes']) if t.get('status')=='completed' and not t.get('stale')), None)
    if take is None:
        from .storage import StudioError
        raise StudioError('Для продолжения нужен готовый видеодубль предыдущей сцены. Можно выбрать независимую генерацию.',409)
    import copy
    snapshot = copy.deepcopy(project)
    snapshot['scenes'][index-1]['accepted_take_id'] = take['id']
    return snapshot


def with_historical_parent(project, index, take_id):
    """Use the selected take's actual ancestor chain for one render only."""
    import copy
    from .storage import StudioError
    if not take_id:
        return with_previous(project, index)
    selected = next((t for t in project['scenes'][index].get('takes', []) if t.get('id') == take_id), None)
    if not selected:
        raise StudioError('Выбранный вариант этой части не найден.', 409)
    config = selected.get('config') or {}
    if 'previous_take_id' not in config:
        return with_previous(project, index)
    parent = config.get('boundary_parent_take_id') or config['previous_take_id']
    snapshot = copy.deepcopy(project)
    target = snapshot['scenes'][index]
    if config.get('continuity') in ('none', 'guide', 'masked_av', 'extender'):
        target['continuity'] = config['continuity']
    elif parent is None:
        target['continuity'] = 'none'
    if config.get('context_frames') in (5, 22, 39, 56):
        target['context_frames'] = config['context_frames']
    scene_index = index - 1
    while parent:
        if scene_index < 0:
            raise StudioError('Историческая цепочка дублей повреждена.', 409)
        scene = snapshot['scenes'][scene_index]
        take = next((t for t in scene.get('takes', []) if t.get('id') == parent and t.get('status') == 'completed'), None)
        if not take:
            raise StudioError('Родитель выбранного варианта недоступен. Выберите новый родительский дубль.', 409)
        scene['accepted_take_id'] = parent
        # Staleness denotes the current film selection; the immutable saved take
        # remains a valid source for this separate branch if its artifacts pass preflight.
        take['stale'] = False
        ancestor_config = take.get('config', {})
        parent = (ancestor_config.get('boundary_parent_take_id') or
                  (ancestor_config.get('previous_take_id') if uses_previous(ancestor_config) else None))
        scene_index -= 1
    return snapshot
