"""ComfyUI-compatible extra_model_paths.yaml; read only, no user config edits."""
import os
from pathlib import Path
from .storage import StudioError

ALIASES = {'diffusion_models': ('unet', 'diffusion_models'), 'text_encoders': ('text_encoders', 'clip')}


def iter_model_files(base, *, sort=False):
    """Walk a model category only, without following links or junctions."""
    base = Path(base).resolve()
    if not base.is_dir():
        return
    for folder, dirs, files in os.walk(base, followlinks=False):
        parent = Path(folder)
        kept = []
        for name in dirs:
            child = parent / name
            if name.startswith('.') or child.is_symlink() or getattr(child, 'is_junction', lambda: False)():
                continue
            kept.append(name)
        dirs[:] = sorted(kept) if sort else kept
        for name in sorted(files) if sort else files:
            yield parent / name


def safe_model_file(path, base):
    path = Path(path)
    return not path.is_symlink() and path.resolve().is_relative_to(Path(base).resolve())


def model_bases(comfy, category, studio_root=None):
    comfy = Path(comfy).resolve()
    aliases = ALIASES.get(category, (category,))
    paths = [comfy / 'models' / name for name in aliases]
    if studio_root is not None:
        paths.append(Path(studio_root).resolve() / 'engine' / 'models' / category)
    config = comfy / 'extra_model_paths.yaml'
    if config.is_file():
        try:
            import yaml
            if config.stat().st_size > 1024 * 1024:
                raise ValueError('file exceeds 1 MiB')
            groups = yaml.safe_load(config.read_text(encoding='utf-8-sig')) or {}
            if not isinstance(groups, dict):
                raise ValueError('expected mapping')
            for group in groups.values():
                if group is None:
                    continue
                if not isinstance(group, dict):
                    raise ValueError('expected mapping')
                base = group.get('base_path')
                if base is not None:
                    base = Path(os.path.expandvars(os.path.expanduser(str(base))))
                    if not base.is_absolute():
                        base = config.parent / base
                for key in group:
                    if key not in aliases:
                        continue
                    value = group.get(key, '')
                    if not isinstance(value, str):
                        raise ValueError('paths must be text')
                    for line in value.splitlines():
                        if not line.strip():
                            continue
                        path = Path(line.strip())
                        if not path.is_absolute():
                            path = (base or config.parent) / path
                        if group.get('is_default', False):
                            paths.insert(0, path)
                        else:
                            paths.append(path)
        except Exception as exc:
            raise StudioError('Не удалось прочитать дополнительные папки моделей. Проверьте extra_model_paths.yaml в выбранном ComfyUI. ' + type(exc).__name__)
    if studio_root is not None:
        from .model_sources import sources
        for source in sources(studio_root):
            base = Path(studio_root) / source['path']
            if source['kind'] == 'comfy':
                paths.extend(model_bases(base, category))
            else:
                paths.extend(base / name for name in aliases)
    if studio_root is not None and category == 'loras':
        from .lora_filters import model_roots
        for folder in model_roots(studio_root):
            if not any(folder.is_relative_to(p.resolve()) for p in paths):
                paths.append(folder)
    return list(dict.fromkeys(p.resolve() for p in paths))


def resolve_model(comfy, category, filename, studio_root=None):
    bases = model_bases(comfy, category, studio_root=studio_root)
    # A namespaced selection must win over an earlier folder's same basename.
    for base in bases:
        if not base.is_dir():
            continue
        direct = base / filename
        if direct.is_file() and direct.resolve().is_relative_to(base):
            return str(direct.relative_to(base)), direct
    for base in bases:
        if not base.is_dir():
            continue
        for path in iter_model_files(base):
            if path.name.casefold() == Path(filename.replace('\\', '/')).name.casefold() and safe_model_file(path, base):
                return str(path.relative_to(base)), path
    return None
