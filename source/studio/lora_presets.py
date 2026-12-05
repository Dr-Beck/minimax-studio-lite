"""Persistent LoRA form drafts and named presets; references stay in their projects."""
import copy
from .storage import StudioError, atomic_json, read_json, uid, now


def read(service):
    return read_json(service.store.data/'lora-presets.json', {'draft':None,'presets':[]})


def save(service, payload):
    with service.store.lock:
        state = read(service)
        if payload.get('preset_id'):
            preset=next((p for p in state['presets'] if p['id']==payload['preset_id']),None)
            if not preset:raise StudioError('Пресет не найден.',404)
            draft=copy.deepcopy(preset['draft'])
            state['draft']=draft
            atomic_json(service.store.data/'lora-presets.json',state)
            return state
        draft = payload.get('draft')
        state['draft'] = copy.deepcopy(draft)
        if payload.get('name'):
            name = str(payload['name']).strip()
            preset = next((p for p in state['presets'] if p['name'] == name), None)
            if preset is None:
                preset = {'id':uid(),'name':name}
                state['presets'].append(preset)
            preset.update(draft=copy.deepcopy(draft),updated_at=now())
        atomic_json(service.store.data/'lora-presets.json',state)
        return state
