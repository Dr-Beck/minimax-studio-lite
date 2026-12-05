"""Open/reuse the requested Explorer window and bring it above Studio."""
import json
import os
from pathlib import Path
import subprocess

from .storage import StudioError


def open_path(path, *, root, select=False):
    target = Path(path).resolve()
    if not (target.is_file() if select else target.is_dir()):
        raise StudioError(f'Путь больше не существует: {target}', 404)
    if os.name != 'nt':
        raise StudioError(f'Откройте путь: {target}')
    temporary = Path(root) / 'runtime' / 'tmp'
    temporary.mkdir(parents=True, exist_ok=True)
    environment = dict(os.environ, MINIMAX_SHELL_OPEN=json.dumps(
        {'path': str(target), 'select': select, 'root': str(Path(root).resolve())}, ensure_ascii=True),
        TEMP=str(temporary.resolve()), TMP=str(temporary.resolve()))
    try:
        subprocess.run(
            ['powershell.exe', '-NoProfile', '-NonInteractive', '-STA', '-ExecutionPolicy', 'Bypass',
             '-File', str(Path(__file__).with_name('shell_open.ps1'))],
            env=environment, check=True, capture_output=True, timeout=20,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.SubprocessError) as error:
        raise StudioError(f'Не удалось вывести Проводник поверх окна Studio. Повторите открытие. Путь: {target}') from error
    return {'opened': True, 'path': str(target)}
