"""Portable empty directory layout; never enumerate user-created folders."""


def allowed_directories():
    from .patch_installer import MODEL_CATEGORIES
    directories = {
        'Input', 'MiniMaxRuntime/ComfyUI/input',
        'runtime/bin/local-writer/cpu', 'runtime/bin/local-writer/cuda',
        'runtime/cache', 'runtime/cuda', 'runtime/huggingface', 'runtime/inductor',
        'runtime/pip', 'runtime/pycache', 'runtime/tests', 'runtime/torch',
        'runtime/update-backups', 'runtime/writer',
    }
    for prefix in ('engine/models', 'MiniMaxRuntime/ComfyUI/models'):
        directories.add(prefix)
        directories.update(prefix + '/' + category for category in MODEL_CATEGORIES)
    return directories


def manifest_directories(root):
    from .folder_distribution import checked_path
    return sorted(name for name in allowed_directories() if checked_path(root, name).is_dir())
