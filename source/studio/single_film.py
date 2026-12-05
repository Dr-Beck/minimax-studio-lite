"""Expose completed single-scene videos as films without copying or encoding."""
from pathlib import Path
from .storage import StudioError, contained


def add_single_films(project, folder, new_take_id=None):
    if project.get('workspace') in ('audio', 'clip_edit') or len(project.get('scenes', [])) != 1:
        return
    exports=project.setdefault('exports', [])
    seen={item.get('id') for item in exports}
    historical=[]
    for take in project['scenes'][0].get('takes', []):
        if take.get('status')!='completed':
            continue
        take_id=take['id']; export_id='single-'+take_id
        if export_id in seen:
            continue
        name='composite.mp4' if take.get('composite') else 'video.mp4'
        path=contained(folder, f'takes/{take_id}/{name}')
        if not path.is_file():
            continue
        entry={'id':export_id, 'url':f"/media/{project['id']}/takes/{take_id}/{name}",
                        'source_take_id':take_id, 'source_name':name, 'take_ids':[take_id],
                        'fps':take.get('metadata',{}).get('fps'), 'stale':False}
        if take_id==new_take_id:
            exports.append(entry)
        else:
            historical.append(entry)
    exports[:0]=historical


def source_path(folder, export):
    take=export.get('source_take_id')
    if take:
        name=export.get('source_name')
        if name not in ('video.mp4','composite.mp4'):
            raise ValueError('Unknown take video')
        return contained(folder, f'takes/{take}/{name}')
    return contained(folder, f"exports/{export['id']}.mp4")


def available_single_film(project, folder, take_id=None):
    for entry in project.get('exports', []):
        if not entry.get('source_take_id') or (take_id and entry['source_take_id']!=take_id):
            continue
        try:
            if source_path(folder, entry).is_file():
                return True
        except (StudioError, ValueError, OSError, TypeError):
            continue
    return False
