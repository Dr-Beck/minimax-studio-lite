"""Local acknowledgement for this isolated Lite/source distribution."""
from pathlib import Path
from .storage import StudioError

VERSION = 'h3-2026-08-02-v1'
LICENSE_URL = '/h3-terms/license'
ISSUES_URL = 'https://github.com/Dr-Beck/minimax-studio-lite/issues/new'

def accepted(root):
    try:
        return (Path(root) / 'data/private/h3-terms-v1.accepted').read_text(encoding='utf-8-sig').strip() == VERSION
    except (OSError, UnicodeError):
        return False

def status(root):
    return {'accepted': accepted(root), 'version': VERSION, 'license_url': LICENSE_URL, 'issues_url': ISSUES_URL}

def require(root):
    if not accepted(root):
        raise StudioError('Для загрузки и использования MiniMax H3 сначала подтвердите условия. Откройте «Условия H3» в Studio.', 403, code='h3_terms_required', terms_url='/h3-terms.html')

def accept(root, payload):
    if payload.get('accept') is not True or payload.get('version') != VERSION:
        raise StudioError('Для согласия подтвердите текущую версию условий H3.', 400)
    path = Path(root) / 'data/private/h3-terms-v1.accepted'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(VERSION + '\n', encoding='utf-8')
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
