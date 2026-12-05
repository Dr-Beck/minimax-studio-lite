"""Owned modern Windows Common Item dialogs. No legacy folder tree."""
import json
import os
from pathlib import Path
import subprocess
from .storage import StudioError



def _choose(title, initial_path=None, *, folder=True, root=None, filters=None, multiple=False):
    if os.name != 'nt':
        raise StudioError('Вставьте путь к папке в поле.')
    root = Path(root or Path(__file__).resolve().parents[1]).resolve()
    config = {'title': title, 'initial_path': str(initial_path or ''), 'folder': folder,
              'root': str(root), 'filters': filters, 'multiple': multiple}
    env = dict(os.environ, MINIMAX_NATIVE_DIALOG=json.dumps(config, ensure_ascii=True))
    temporary = root / 'runtime' / 'tmp'
    temporary.mkdir(parents=True, exist_ok=True)
    env.update(TEMP=str(temporary), TMP=str(temporary))
    try:
        result = subprocess.run(['powershell.exe', '-NoProfile', '-STA', '-ExecutionPolicy', 'Bypass',
                                 '-File', str(Path(__file__).with_name('native_dialog.ps1'))],
                                env=env, capture_output=True,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except OSError:
        raise StudioError('Не удалось открыть окно Windows. Вставьте путь вручную.') from None
    if result.returncode:
        raise StudioError('Не удалось открыть окно Windows. Вставьте путь вручную.')
    selected = result.stdout.decode('utf-8-sig').strip()
    return json.loads(selected) if filters else selected


def choose_folder(*, purpose='models', initial_path=None, root=None):
    title = {'loras': 'Выберите папку с LoRA', 'kimodo': 'Выберите папку с Kimodo'}.get(purpose, 'Выберите папку моделей или ComfyUI')
    try:
        return _choose(title, initial_path, root=root)
    except StudioError:
        if purpose == 'kimodo':
            raise StudioError('Не удалось открыть окно выбора папки Kimodo. Повторите попытку.') from None
        raise


def choose_model():
    return _choose('Выберите модель GGUF', folder=False, root=Path(__file__).resolve().parents[1])
