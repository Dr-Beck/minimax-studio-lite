"""Current lite/full kits and cumulative releases starting at 1.0."""
from pathlib import Path


def destination(root, edition):
    if edition not in ('lite', 'full'):
        raise ValueError('Unknown distribution edition')
    from .folder_distribution import checked_path
    return checked_path(Path(root), f'Сборки/{edition}/MiniMax Studio')


def release_version(root):
    import re
    path = Path(root)/'DISTRIBUTION_VERSION'
    value = path.read_text(encoding='utf-8').strip() if path.is_file() else '1.0'
    if not re.fullmatch(r'[1-9]\d*\.\d+(?:\.\d+)?', value):
        raise ValueError('Use a numeric distribution version, for example 1.1 or 3.0')
    return value


def annotate(root, edition):
    from .storage import atomic_json, read_json
    folder = destination(root, edition)
    build = read_json(folder/'BUILD.json')
    build.update(distribution_version=release_version(root), edition=edition)
    atomic_json(folder/'BUILD.json', build)
