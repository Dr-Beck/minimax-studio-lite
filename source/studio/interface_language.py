"""Studio's display language is independent of model settings and project content."""
import json
import re
import sys
from html import escape
from html.parser import HTMLParser
from pathlib import Path

from .storage import StudioError, atomic_json

_CHOICES = ('auto', 'ru', 'en')


def windows_language():
    # Region, keyboard layout and browser preferences can all differ from the UI.
    if sys.platform == 'win32':
        import ctypes
        try:
            lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            if lang_id:
                return 'ru' if lang_id & 0x3ff == 0x19 else 'en'
        except (AttributeError, OSError):
            pass
    return 'ru'


def _path(root):
    return Path(root) / 'data' / 'interface-language.json'


def preference(root):
    try:
        saved = json.loads(_path(root).read_text(encoding='utf-8-sig')).get('language')
    except (OSError, ValueError, AttributeError):
        saved = None
    language = saved if saved in _CHOICES else 'auto'
    system = windows_language()
    return dict(language=language, system=system, effective=system if language == 'auto' else language)


def save_preference(root, language):
    if language not in _CHOICES:
        raise StudioError('Выберите язык / Choose a language (auto, ru, en).')
    atomic_json(_path(root), {'language': language})
    return preference(root)


# Localize only built-in labels before any user data reaches the page.
# Record edits against the original source so HTML serialization cannot change
# script bodies, form values, whitespace, attribute quoting or asset URLs.
_ATTRIBUTE = re.compile(r'(?:^|\s)(aria-label|title|placeholder|alt|example|text|label)="([^"]*)"')


class _TemplateLabels(HTMLParser):
    def __init__(self, source, labels):
        super().__init__(convert_charrefs=False)
        self.labels = labels
        self.lines = [0] + [m.end() for m in re.finditer("\n", source)]
        self.edits = []
        self.verbatim = None

    def source_offset(self):
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def label(self, start, value, quoted=False):
        key = value.strip()
        if key in self.labels:
            start += value.index(key)
            self.edits.append((start, start + len(key), escape(self.labels[key], quote=quoted)))

    def handle_starttag(self, tag, attrs):
        if self.verbatim:
            return
        for match in _ATTRIBUTE.finditer(self.get_starttag_text()):
            self.label(self.source_offset() + match.start(2), match[2], True)
        if tag in ('script', 'style', 'textarea'):
            self.verbatim = tag

    def handle_endtag(self, tag):
        if tag == self.verbatim:
            self.verbatim = None

    def handle_data(self, data):
        if not self.verbatim:
            self.label(self.source_offset(), data)


def english_template(source):
    from .interface_strings import ENGLISH
    parser = _TemplateLabels(source, ENGLISH)
    parser.feed(source)
    parser.close()
    pieces = []
    pos = 0
    for start, end, translated in parser.edits:
        pieces.extend((source[pos:start], translated))
        pos = end
    return ''.join(pieces) + source[pos:]


def localize_page(source, root):
    prefs = preference(root)
    lang = prefs['effective']
    if lang == 'en':
        source = english_template(source)
    return source.replace('<html lang="ru">', f'<html lang="{lang}" '
                          f'data-language="{prefs["language"]}" data-system-language="{prefs["system"]}">', 1)
