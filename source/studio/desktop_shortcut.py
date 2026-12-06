"""Create current-user Studio shortcuts once, or restore them on explicit install."""
import ctypes
import os
from pathlib import Path
import subprocess
import sys
import tempfile

NAME = 'MiniMax Studio'

# The command is constant. Even paths with quotes, spaces or shell metacharacters
# are supplied as data. Save to a temporary link before claiming a free name.
_CREATE = r'''
$ErrorActionPreference = 'Stop'
$folder = $env:STUDIO_SHORTCUT_FOLDER
$exe = $env:STUDIO_SHORTCUT_EXE
$root = [IO.Path]::GetDirectoryName($exe)
$shell = New-Object -ComObject WScript.Shell
$free = $null
foreach ($i in 1..99) {
    $name = if ($i -eq 1) { 'MiniMax Studio.lnk' } else { "MiniMax Studio ($i).lnk" }
    $path = [IO.Path]::Combine($folder, $name)
    if (!(Test-Path -LiteralPath $path)) {
        if (!$free) { $free = $path }
        continue
    }
    $file = Get-Item -LiteralPath $path -Force
    if ($file.PSIsContainer -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) { continue }
    try { $link = $shell.CreateShortcut($path) } catch { continue }
    if ($link.TargetPath -ne $exe -or $link.Arguments) { continue }
    if ($link.WorkingDirectory -ne $root -or ($link.IconLocation -replace ',\s*0$', '') -ne $exe) {
        $link.WorkingDirectory = $root
        $link.IconLocation = "$exe,0"
        $link.Save()
    }
    exit 0
}
if (!$free) { throw 'No free Studio shortcut name.' }
$tmp = [IO.Path]::Combine($folder, [Guid]::NewGuid().ToString('N') + '.lnk')
try {
    $link = $shell.CreateShortcut($tmp)
    $link.TargetPath = $exe
    $link.WorkingDirectory = $root
    $link.IconLocation = "$exe,0"
    $link.Description = 'MiniMax Studio'
    $link.Save()
    [IO.File]::Move($tmp, $free)
} finally {
    if ([IO.File]::Exists($tmp)) { [IO.File]::Delete($tmp) }
}
'''


def _folder(name, qa):
    if qa is not None:
        path = qa / name
        if path.resolve() != path:
            raise ValueError('Test shortcut directory points elsewhere')
        return path
    # Ask Windows for the actual redirected locations, including OneDrive.
    buf = ctypes.create_unicode_buffer(260)
    csidl = {'Desktop': 0x10, 'Programs': 0x02}[name]
    if ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buf) != 0 or not buf.value:
        raise OSError('Windows shortcut directory unavailable')
    return Path(buf.value)


def _create(folder, exe):
    folder.mkdir(parents=True, exist_ok=True)
    powershell = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    subprocess.run(
        [str(powershell), '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', _CREATE],
        cwd=exe.parent, env=dict(os.environ, STUDIO_SHORTCUT_EXE=str(exe), STUDIO_SHORTCUT_FOLDER=str(folder)),
        creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, timeout=15, check=True)


def install(root, *, restore=False):
    if os.name != 'nt':
        return False
    root = Path(root).resolve()
    exe = root / (NAME + '.exe')
    state = root / 'data/private'
    qa = None
    if 'MINIMAX_QA_WORK' in os.environ:
        value = os.environ['MINIMAX_QA_WORK']
        if not value or not Path(value).is_absolute():
            return False
        qa = Path(value).resolve()
        if root == qa or not root.is_relative_to(qa) or not state.resolve().is_relative_to(root):
            return False
    if not exe.is_file() or exe.resolve() != exe:
        return False
    ok = True
    for name in ('Desktop', 'Programs'):
        try:
            folder = _folder(name, qa)
            # Separate receipts let us retry a failed location without restoring
            # a shortcut the user deliberately removed from the other one.
            marker = state / ('shortcut-' + name.lower() + '.txt')
            identity = os.path.normcase(str(exe)) + '\n' + os.path.normcase(str(folder))
            if not restore and marker.is_file() and marker.read_text(encoding='utf8') == identity:
                continue
            _create(folder, exe)
            state.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=state, mode='w', encoding='utf8', delete=False) as file:
                file.write(identity)
            try:
                os.replace(file.name, marker)
            finally:
                Path(file.name).unlink(missing_ok=True)
        except (OSError, ValueError, subprocess.SubprocessError):
            ok = False
    return ok


def ensure_on_launch(root):
    """Best effort only. Never prevent startup if Windows blocks shortcuts."""
    try:
        return install(root)
    except (OSError, ValueError, RuntimeError):
        return False


if __name__ == '__main__':
    if sys.argv[1:] != ['--install']:
        raise SystemExit(2)
    raise SystemExit(0 if install(Path(__file__).resolve().parents[1], restore=True) else 1)
