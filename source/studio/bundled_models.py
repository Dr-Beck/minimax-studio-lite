"""Optional installed Studio models shared by fresh and incremental packaging."""
from pathlib import Path
import hashlib
import os
import json

from .storage import StudioError

TAOMATE_3STEP = 'taomate_h3_3step_MAXQUALITY_bf16.safetensors'
LOCAL_MODELS = (
    ('engine/models/loras/' + TAOMATE_3STEP, 1240519032,
     '1e87ff8a61a794d96ab995949bf0bf1b9914b41eb1b6fdb0700bf8d260c6d00a'),
)
from .deno_profile import ASSETS as DENO_ASSETS
LOCAL_MODELS += tuple(('engine/models/' + category + '/' + name, size, sha)
                      for category, name, size, sha in DENO_ASSETS)


def approved_entries(root, entries):
    """A public kit never inherits the publisher's optional/personal models."""
    policy = Path(root)/'integrations/release/model-allowlist.json'
    if not policy.is_file():
        return [row for row in entries if '/studio-user/' not in row[1]]
    allowed = {row['path'] for row in json.loads(policy.read_text(encoding='utf-8'))['files']}
    return [row for row in entries if row[1] in allowed]


def installed_entries(root):
    """Include known local weights when installed; never download or scan private data."""
    root = Path(root).resolve()
    entries = []
    for name, size, sha in LOCAL_MODELS:
        source = root / name
        if not source.exists():
            continue
        if not source.is_file() or not source.resolve().is_relative_to(root) or source.stat().st_size != size:
            raise StudioError('Неожиданный файл или размер поставляемой модели: ' + name)
        entries.append((source, name, sha))
    return approved_entries(root, entries)


def h3_entries(root, comfy):
    """Package only approved public weights; selectors may expose more locally."""
    from .model_paths import model_bases
    from .h3_models import inspect, VIDEO_VAES
    from .discovery import encoders
    from .generation_options import inventory as lora_inventory
    from .model_paths import resolve_model

    entries = {}
    def add(category, path):
        name = 'MiniMaxRuntime/ComfyUI/models/' + category + '/' + path.name
        if name in entries and entries[name][0].resolve() != path.resolve():
            previous = entries[name][0]
            if previous.samefile(path):
                return
            if previous.stat().st_size == path.stat().st_size:
                with previous.open('rb') as first, path.open('rb') as second:
                    if hashlib.file_digest(first, 'sha256').digest() == hashlib.file_digest(second, 'sha256').digest():
                        return
            raise StudioError('Две модели с одинаковым именем в разных папках: ' + path.name)
        entries[name] = (path, name, None)
    seen = set()
    for base in model_bases(comfy, 'diffusion_models', studio_root=root):
        if not base.is_dir():
            continue
        for folder, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs if not d.startswith('.') and len((Path(folder)/d).relative_to(base).parts) < 6]
            for filename in files:
                if not filename.lower().endswith('.safetensors'):
                    continue
                path = Path(folder)/filename
                if path.is_symlink() or not path.resolve().is_relative_to(base.resolve()) or filename.casefold() in seen:
                    continue
                try:
                    inspect(path)
                except (OSError, ValueError, TypeError):
                    continue
                seen.add(filename.casefold())
                add('diffusion_models', path)
    for row in encoders(comfy, studio_root=root):
        found = resolve_model(comfy, 'text_encoders', row['id'], studio_root=root)
        if found:
            add('text_encoders', found[1])
    for name in VIDEO_VAES:
        found = resolve_model(comfy, 'vae', name, studio_root=root)
        if found:
            add('vae', found[1])
    for name in lora_inventory(root, {'comfy_path': str(comfy)})['loras']:
        found = resolve_model(comfy, 'loras', name, studio_root=root)
        if found and not found[1].resolve().is_relative_to(Path(root).resolve()/'engine/models'):
            add('loras', found[1])
    return approved_entries(root, list(entries.values()))
