"""Versioned H3 acknowledgement for this Windows user and installation."""
import os
from pathlib import Path
from .storage import StudioError, atomic_json, read_json

VERSION = 'h3-2026-08-02-v1'
LICENSE_URL = '/h3-terms/license'
ISSUES_URL = 'https://github.com/Dr-Beck/minimax-studio-lite/issues/new'

def acceptance_path(root):
    return Path(root) / 'data/private/h3-terms-v1.accepted'

def shared_acceptance_path():
    if os.name != 'nt' or os.environ.get('MINIMAX_QA_WORK'):
        return None
    appdata = os.environ.get('LOCALAPPDATA')
    if not appdata or not Path(appdata).is_absolute():
        return None
    return Path(appdata) / 'MiniMax Studio' / 'H3 terms' / (VERSION + '.json')


def _local_accepted(root):
    try:
        return acceptance_path(root).read_text(encoding='utf-8-sig').strip() == VERSION
    except (OSError, UnicodeError):
        return False


def _shared_accepted(path):
    try:
        return path is not None and read_json(path) == {'version': VERSION}
    except (OSError, ValueError):
        return False


def _remember_shared(path):
    if path is None:
        return False
    try:
        atomic_json(path, {'version': VERSION})
    except OSError:
        return False
    return True


def accepted(root):
    return _local_accepted(root) or _shared_accepted(shared_acceptance_path())


def status(root):
    shared = shared_acceptance_path()
    confirmed = _shared_accepted(shared)
    if not confirmed and _local_accepted(root):
        confirmed = True
        # Existing installations already carry an explicit, versioned record.
        _remember_shared(shared)
    return {'accepted': confirmed, 'version': VERSION, 'license_url': LICENSE_URL, 'issues_url': ISSUES_URL}

def require(root):
    if not accepted(root):
        raise StudioError('Для загрузки и использования MiniMax H3 сначала подтвердите условия. Откройте «Условия H3» в Studio.', 403, code='h3_terms_required', terms_url='/h3-terms.html')

def accept(root, payload):
    if payload.get('accept') is not True or payload.get('version') != VERSION:
        raise StudioError('Для согласия подтвердите текущую версию условий H3.', 400)
    shared = _remember_shared(shared_acceptance_path())
    path = acceptance_path(root)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(VERSION + '\n', encoding='utf-8')
    except OSError:
        if not shared:
            raise StudioError('Не удалось сохранить подтверждение условий H3. Проверьте доступ к настройкам Studio.') from None
    return status(root)

def is_h3_graph(body):
    # Inspect class names and model inputs, not prompts or user-authored text.
    graph = body.get('prompt', {}) if isinstance(body, dict) else {}
    if not isinstance(graph, dict):
        return False
    for node in graph.values():
        if not isinstance(node, dict):
            continue
        cls = str(node.get('class_type', '')).lower()
        if 'minimax' in cls or 'h3' in cls:
            return True
        inputs = node.get('inputs', {})
        if isinstance(inputs, dict):
            for key, value in inputs.items():
                if key.lower() in ('unet_name', 'ckpt_name', 'clip_name', 'vae_name', 'model_name') and isinstance(value, str) and ('minimax' in value.lower() or 'h3_' in value.lower()):
                    return True
    return False
