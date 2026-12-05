"""Resolve the prepared motion reference recorded for one take, never current scene state."""
import re
from pathlib import Path
from .storage import StudioError, contained, identifier, read_json


def take_reference_url(store, pid, scene, take):
    try:
        identifier(pid)
        config = take.get('config') or {}
        contract = config.get('render_spec', {}).get('input_contract')
        if not isinstance(contract, dict) or 'videos' not in contract:
            receipt = read_json(store.project_dir(pid) / 'takes' / identifier(take['id']) / 'request.json', {})
            contract = receipt.get('config', {}).get('render_spec', {}).get('input_contract', {})
        videos = contract.get('videos', [])
        if not isinstance(videos, list):
            return None
        matches = [v for v in videos if isinstance(v, dict) and v.get('motion_scene_id') == scene.get('id')
                   and v.get('motion_scene_id') and v.get('kind') == 'video'
                   and isinstance(v.get('video_reference'), dict)]
        if len(matches) != 1:
            return None
        asset = matches[0]
        aid = identifier(asset.get('id'))
        filename = asset.get('filename')
        if not isinstance(filename, str) or not re.fullmatch(re.escape(aid) + r'\.(?:mp4|mov|mkv|webm|avi|m4v)', filename):
            return None
        folder = store.project_dir(pid) / 'assets'
        meta = read_json(folder / (aid + '.json'))
        if meta is not None:
            if not isinstance(meta, dict) or meta.get('id') != aid or meta.get('filename') != filename:
                return None
            for field in ('input_id', 'sha256', 'upload_id', 'motion_scene_id'):
                if asset.get(field) and meta.get(field) and asset[field] != meta[field]:
                    return None
            # The HTTP media route resolves Input from metadata. It must identify
            # the same immutable object recorded in the take, not a newer asset.
            if meta.get('input_path'):
                if asset.get('input_path') and asset['input_path'] != meta['input_path']:
                    return None
                if asset.get('input_id') and asset['input_id'] != meta.get('input_id'):
                    return None
                target = contained(store.root / 'Input', meta['input_path'])
            else:
                target = contained(folder, filename)
        else:
            target = contained(folder, filename)
        if not target.is_file():
            return None
        return f'/media/{pid}/assets/{filename}'
    except (StudioError, OSError, ValueError, TypeError, KeyError, AttributeError):
        return None
