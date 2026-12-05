"""Cache installation version metadata until either file actually changes."""
from functools import lru_cache
from pathlib import Path
import json


def _signature(path):
    try:
        stat = path.stat()
        return (stat.st_mtime_ns, stat.st_size, stat.st_ino)
    except FileNotFoundError:
        return None


@lru_cache(maxsize=32)
def _version(path, signature):
    if signature is None:
        return None
    try:
        return Path(path).read_text(encoding='utf-8').strip()
    except FileNotFoundError:
        return None


@lru_cache(maxsize=32)
def _build(path, signature):
    if signature is None:
        return {}
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}


def version(root):
    path = Path(root).resolve()/'VERSION'
    return _version(str(path), _signature(path))


def metadata(root):
    root = Path(root).resolve()
    path = root/'BUILD.json'
    return version(root), _build(str(path), _signature(path))
