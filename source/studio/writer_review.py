"""Apply localized editorial corrections without regenerating a good timeline."""
from .storage import StudioError


def apply_prompt_edits(prompt, edits):
    if not isinstance(edits, list):
        raise StudioError('Редактор должен вернуть список edits с точными old/new фрагментами.', 502)
    ranges = []
    for edit in edits:
        if (not isinstance(edit, dict) or not isinstance(edit.get('old'), str) or not edit['old']
                or not isinstance(edit.get('new'), str)):
            raise StudioError('Каждая редакторская правка должна содержать непустой old и строку new.', 502)
        old = edit['old']
        start = prompt.find(old)
        if start < 0 or prompt.find(old, start + 1) >= 0:
            raise StudioError('Фрагмент old должен точно встречаться в исходном draft_h3_prompt один раз. Уточните контекст правки.', 502)
        ranges.append((start, start + len(old), edit['new']))
    ranges.sort()
    if any(left[1] > right[0] for left, right in zip(ranges, ranges[1:])):
        raise StudioError('Редакторские правки пересекаются. Верните непересекающиеся old/new фрагменты исходного промпта.', 502)
    for start, end, replacement in reversed(ranges):
        prompt = prompt[:start] + replacement + prompt[end:]
    return prompt
