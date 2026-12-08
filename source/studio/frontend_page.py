"""Paint the shared application chrome with the document, before any JS/API work."""
from pathlib import Path
from html import escape
from .interface_language import localize_page
import re

PAGES = (
    ('index.html', '/', 'Видео'),
    ('clip-editor.html', '/clip-editor.html', 'АИ-видеоредактор'),
    ('audio.html', '/audio.html', 'Аудио'),
    ('characters.html', '/characters.html', 'Персонажи'),
    ('loras.html', '/loras.html', 'LoRA'),
    ('motion.html', '/motion.html', 'Kimodo'),
)


def version_button(root: Path) -> str:
    from .build_metadata import version as current_version
    try:
        version = current_version(root)
    except (OSError, UnicodeError, ValueError):
        version = None
    label = 'Studio ' + version if version else 'Версия Studio'
    return '<span id="studio-version-open" class="studio-version" role="status">' + escape(label) + '</span>'


def render_page(path: Path) -> bytes:
    source = path.read_text(encoding='utf-8')
    if path.name == 'loras.html':
        source = source.replace('</body>', '<link rel="stylesheet" href="/lora-sweep.css"><script src="/video-crop.js" defer></script><script src="/lora-sweep.js" defer></script></body>')
    if '<!--studio-chrome-->' not in source:
        return source.encode('utf-8')
    chrome = (path.parent / 'studio-chrome.html').read_text(encoding='utf-8')
    chrome = chrome.replace('<!--studio-version-->', version_button(path.parent.parent))
    links = ''.join(
        f'<a href="{href}"' + (' aria-current="page"' if name == path.name else '') + f'>{title}</a>'
        for name, href, title in PAGES
    )
    source = source.replace('<!--studio-chrome-->', chrome.replace('<!--studio-links-->', links))
    # Relative and root-relative links must share the same versioned browser cache.
    def version(match):
        name = match[2].split('?', 1)[0]
        if '..' in name.split('/'):
            return match[0]
        asset = path.parent / name.lstrip('/')
        return match[1] + name + '?v=' + str(asset.stat().st_mtime_ns) + match[3] if asset.is_file() else match[0]
    source = re.sub(r'((?:src|href)=")(/?[A-Za-z0-9_][A-Za-z0-9_./-]*\.(?:js|css)(?:\?[^\"]*)?)(")', version, source)
    return localize_page(source, path.parent.parent).encode('utf-8')
