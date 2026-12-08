"""Owned disposable workspaces for checks; never sweep application data."""
import atexit
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import time
import uuid

_IMPLICIT = {}


def _contained(base, path):
    base, path = Path(base).absolute(), Path(path).absolute()
    if path == base or not path.resolve().is_relative_to(base.resolve()):
        raise ValueError('QA path outside its workspace: ' + str(path))
    for part in (path, *path.parents):
        if part.is_symlink() or getattr(part, 'is_junction', lambda: False)():
            raise ValueError('QA workspace must not be a link: ' + str(part))
        if part == base:
            break
    return path


def remove_work(root, directory):
    """Only a direct, UUID-named child of this installation's qa-work is removable."""
    base = Path(root).resolve()/'runtime/qa-work'
    directory = _contained(Path(root), directory)
    if directory.parent != base or len(directory.name) != 32:
        raise ValueError('Not a managed QA directory')
    int(directory.name, 16)
    if not directory.exists():
        return
    def retry(function, filename, error):
        if not isinstance(error, PermissionError) or function not in (os.unlink, os.rmdir):
            raise error
        path = _contained(base, filename)
        mode = path.stat().st_mode
        if mode & stat.S_IWRITE:
            raise error
        path.chmod(mode | stat.S_IWRITE)
        function(path)
    deadline = time.monotonic()+3
    while directory.exists():
        try:
            # Python's rmtree unlinks symlinks/junctions; it never walks their targets.
            shutil.rmtree(directory, onexc=retry)
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(.1)


def _alive(pid):
    if not isinstance(pid, int) or pid <= 0:
        return False
    if os.name == 'nt':
        from studio.data_cleanup import process_alive
        return process_alive(pid)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def recover(root):
    """Retry abandoned owned runs only; unknown or active directories are untouched."""
    root = Path(root).resolve()
    base = root/'runtime/qa-work'
    _contained(root, base)
    removed = []
    for directory in base.iterdir() if base.exists() else ():
        try:
            _contained(base, directory)
        except ValueError:
            continue
        marker = directory/'owner.json'
        if not marker.is_file() or marker.is_symlink():
            continue
        try:
            data = json.loads(marker.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if (data.get('schema') != 1 or data.get('root') != str(root)
                or data.get('id') != directory.name):
            continue
        if _alive(data.get('pid')) or _alive(data.get('worker_pid')):
            continue
        remove_work(root, directory)
        removed.append(directory.name)
    return removed


class Run:
    def __init__(self, root, label='check'):
        self.root = Path(root).resolve()
        self.id = uuid.uuid4().hex
        self.directory = _contained(self.root, self.root/'runtime/qa-work'/self.id)
        self.work = self.directory/'work'
        self.label = label
        self.previous = {}

    def __enter__(self):
        recover(self.root)
        self.work.mkdir(parents=True)
        self.owner = {'schema':1, 'root':str(self.root), 'id':self.id,
                      'pid':os.getpid(), 'label':self.label}
        self.save_owner()
        values = {'MINIMAX_QA_ROOT':str(self.root), 'MINIMAX_QA_WORK':str(self.work),
                  'MINIMAX_QA_OUTPUT':str(self.work/'qa'),
                  'PYTHONDONTWRITEBYTECODE':'1', 'PYTHONIOENCODING':'utf-8', 'TEMP':str(self.work/'tmp'), 'TMP':str(self.work/'tmp')}
        (self.work/'tmp').mkdir()
        (self.work/'qa').mkdir()
        for key,value in values.items():
            self.previous[key] = os.environ.get(key)
            os.environ[key] = value
        return self

    def save_owner(self):
        (self.directory/'owner.json').write_text(json.dumps(self.owner), encoding='utf-8')

    def __exit__(self, kind, error, traceback):
        try:
            remove_work(self.root, self.directory)
        finally:
            for key,value in self.previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


def _work(root):
    root = Path(root).resolve()
    value = os.environ.get('MINIMAX_QA_WORK')
    if value and os.environ.get('MINIMAX_QA_ROOT') == str(root):
        work = _contained(root, Path(value))
        directory = work.parent
        if directory.parent != root/'runtime/qa-work' or work.name != 'work':
            raise ValueError('Invalid QA workspace')
        data = json.loads((directory/'owner.json').read_text(encoding='utf-8'))
        if data.get('root') != str(root) or data.get('id') != directory.name or not _alive(data.get('pid')):
            raise ValueError('QA workspace has no active owner')
        return work
    # Direct unittest invocation still has a finalizer; managed CLI also survives worker failure.
    if root not in _IMPLICIT:
        run = Run(root, 'direct-tests')
        run.__enter__()
        _IMPLICIT[root] = run
        atexit.register(run.__exit__, None, None, None)
    return _IMPLICIT[root].work


def test_root(root):
    path = _work(root)/'tests'
    path.mkdir(exist_ok=True)
    return path


def qa_root(root):
    path = _work(root)/'qa'
    path.mkdir(exist_ok=True)
    return path


def report_root(root):
    path = _contained(Path(root), Path(root)/'runtime/qa-reports')
    path.mkdir(parents=True, exist_ok=True)
    return path


def bootstrap(root):
    """Standalone Python checks re-enter under the cleanup supervisor."""
    root = Path(root).resolve()
    if os.environ.get('MINIMAX_QA_WORK') and os.environ.get('MINIMAX_QA_ROOT') == str(root):
        _work(root)
        return
    command = [sys.executable, '-B', str(root/'scripts/run_qa.py'), '--project-cwd', '--',
               sys.executable, '-B', str(Path(sys.argv[0]).resolve()), *sys.argv[1:]]
    result = subprocess.run(command, cwd=root, stdout=sys.stdout, stderr=sys.stderr, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    raise SystemExit(result.returncode)
