"""Retire only this completed prompt's tensor payloads after durable output."""
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import subprocess
import threading

_PAYLOAD = re.compile(r'(?:[0-9a-f]{64}|sampler-[0-9a-f]{64}(?:-[0-9a-f]{32})?)\.safetensors\Z')
_MEDIA = {'.mp4', '.mkv', '.webm', '.wav', '.flac', '.mp3', '.opus', '.ogg'}


def _safe_path(base, *parts):
    base = Path(base).absolute()
    path = base.joinpath(*parts)
    # Reject both symlinks and Windows junctions/reparse points, including ancestors.
    for item in (base, *[base.joinpath(*parts[:i]) for i in range(1, len(parts)+1)]):
        st = item.lstat()
        if item.is_symlink() or getattr(st, 'st_file_attributes', 0) & 0x400:
            raise ValueError('reparse point')
    if not path.resolve().is_relative_to(base.resolve()):
        raise ValueError('path escapes root')
    return path


def _probe(root, path):
    if path.suffix.lower() not in _MEDIA or not path.is_file() or path.stat().st_size == 0:
        return False
    exe = Path(root)/'runtime'/'bin'/('ffprobe.exe' if os.name == 'nt' else 'ffprobe')
    if not exe.is_file():
        return False
    result = subprocess.run([str(exe), '-v', 'error', '-show_entries', 'stream=codec_type',
                             '-of', 'json', str(path)], capture_output=True, timeout=10,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        return False
    streams = json.loads(result.stdout).get('streams', [])
    wanted = 'video' if path.suffix.lower() in {'.mp4', '.mkv', '.webm'} else 'audio'
    return any(row.get('codec_type') == wanted for row in streams if isinstance(row, dict))


def _durable(root, graph, outputs):
    """Inspect only recognized writers and their own UI metadata, never arbitrary text."""
    import folder_paths
    from studio.storage import Store, identifier
    if not isinstance(graph, dict) or not isinstance(outputs, dict):
        return None
    ordered = sorted(graph.items(), key=lambda pair: 0 if isinstance(pair[1], dict) and pair[1].get('class_type') in ('StudioSaveTake', 'StudioSaveAudio') else 1)
    for node, row in ordered:
        if not isinstance(row, dict) or str(node) not in outputs:
            continue
        kind, inputs = row.get('class_type'), row.get('inputs', {})
        if kind in ('StudioSaveTake', 'StudioSaveAudio') and isinstance(inputs, dict):
            try:
                project, take = identifier(inputs.get('project_id')), identifier(inputs.get('take_id'))
                folder = Store(root).project_dir(project)/'takes'/take
                relative = folder.absolute().relative_to(Path(root).absolute())
                folder = _safe_path(root, *relative.parts)
                complete = _safe_path(folder, 'complete.json')
                if complete.stat().st_size > 1024*1024:
                    continue
                meta = json.loads(complete.read_text(encoding='utf8'))
                key = 'audio' if kind == 'StudioSaveAudio' else 'video'
                name = 'audio.wav' if key == 'audio' else 'video.mp4'
                if meta.get(key) == name and _probe(root, _safe_path(folder, name)):
                    return (folder, project, take)
            except (OSError, ValueError, TypeError, KeyError):
                continue
        elif kind in ('SaveVideo', 'SaveAudio', 'SaveAudioMP3', 'SaveAudioOpus', 'SaveAudioAdvanced'):
            ui = outputs[str(node)]
            if not isinstance(ui, dict):
                continue
            for item in ui.get('images' if kind == 'SaveVideo' else 'audio', []):
                try:
                    if not isinstance(item, dict) or item.get('type') != 'output':
                        continue
                    name, sub = item['filename'], item.get('subfolder', '')
                    if not isinstance(name, str) or Path(name).name != name or not isinstance(sub, str):
                        continue
                    parts = Path(sub).parts
                    if any(p in ('..', '.') for p in parts) or Path(sub).is_absolute():
                        continue
                    if _probe(root, _safe_path(folder_paths.get_output_directory(), *parts, name)):
                        return ()
                except (OSError, ValueError, TypeError, KeyError):
                    continue
    return None


def _referenced(queue, prompt_id, take):
    # Called under queue.mutex. Fail closed for unknown queue layout.
    for item in list(queue.currently_running.values()) + list(queue.queue):
        if not isinstance(item, (tuple, list)) or len(item) < 3 or not isinstance(item[2], dict):
            return True
        if item[1] == prompt_id:
            return True
        for row in item[2].values():
            if not isinstance(row, dict) or not isinstance(row.get('inputs', {}), dict):
                return True
            inputs = row.get('inputs', {})
            if inputs.get('prompt_id') == prompt_id or inputs.get('source_prompt_id') == prompt_id:
                return True
            if take and inputs.get('project_id') == take[1] and take[2] in (inputs.get('take_id'), inputs.get('previous_take_id')):
                return True
    return False


def cleanup(queue, prompt_id, history, root, base):
    """Best effort, only for this completed prompt; preserve receipts and diagnostics."""
    from studio.recovery_lease import source_lease
    if not isinstance(prompt_id, str) or not prompt_id or len(prompt_id) > 256:
        return
    if not isinstance(history, dict):
        return
    status = history.get('status')
    if not isinstance(status, dict) or status.get('status_str') != 'success' or not status.get('completed'):
        return
    prompt = history.get('prompt')
    if not isinstance(prompt, (tuple, list)) or len(prompt) < 3 or prompt[1] != prompt_id:
        return
    take = _durable(root, prompt[2], history.get('outputs'))
    if take is None:
        return
    with source_lease(root, prompt_id):
        with queue.mutex:
            if _referenced(queue, prompt_id, take):
                return
            key = hashlib.sha256(prompt_id.encode()).hexdigest()
            relative_base = Path(base).absolute().relative_to(Path(root).absolute())
            try:
                folder = _safe_path(root, *relative_base.parts, key)
            except FileNotFoundError:
                folder = None
            if folder is not None:
                for child in folder.iterdir():
                    if _PAYLOAD.fullmatch(child.name):
                        candidate = _safe_path(folder, child.name)
                        if candidate.is_file():
                            candidate.unlink()
            if take:
                try:
                    checkpoint = _safe_path(take[0], 'sample-recovery.safetensors')
                    if checkpoint.is_file():
                        checkpoint.unlink()
                except FileNotFoundError:
                    pass


def install(*, root, base):
    import execution
    old = execution.PromptQueue.task_done
    if getattr(old, '_studio_raw_retention', False):
        return
    def task_done(queue, item_id, history_result, status, process_item=None):
        with queue.mutex:
            item = queue.currently_running.get(item_id)
            prompt_id = item[1] if isinstance(item, (list, tuple)) and len(item) > 1 else None
        result = old(queue, item_id, history_result, status, process_item)
        if prompt_id is not None:
            def run():
                try:
                    with queue.mutex:
                        history = queue.history.get(prompt_id)
                    cleanup(queue, prompt_id, history, root(), base())
                except Exception:
                    logging.exception('Raw recovery retirement skipped for %s', prompt_id)
            try:
                threading.Thread(target=run, name='studio-recovery-retirement', daemon=True).start()
            except Exception:
                logging.exception('Could not start raw recovery retirement')
        return result
    task_done._studio_raw_retention = True
    execution.PromptQueue.task_done = task_done
