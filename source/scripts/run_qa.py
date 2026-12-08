"""Run a check with disposable files: python -B scripts/run_qa.py -- COMMAND [ARGS]."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.qa_runtime import Run, report_root


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project-cwd', action='store_true', help='For repository check drivers that use relative source paths')
    parser.add_argument('--worker', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ['--'] else args.command
    if not command:
        parser.error('A check command is required after --')
    if args.worker:
        from studio.desktop_lifetime import DesktopProcessGroup
        group = DesktopProcessGroup()
        if os.name == 'nt':
            group.watch_owner(os.getppid(), Path(os.environ['MINIMAX_QA_WORK']))
        # OS closes the job handle on exit, ending only this check's descendants.
        return subprocess.call(command, cwd=ROOT if args.project_cwd else os.environ['MINIMAX_QA_WORK'], stdout=sys.stdout, stderr=sys.stderr, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if (ROOT/command[0]).is_file():
        command[0] = str((ROOT/command[0]).resolve())
    for i,arg in enumerate(command[1:],1):
        if i > 1 and command[i-1] in ('-c','-e','--eval'):
            break
        if arg.startswith(('scripts/','scripts\\')) and (ROOT/arg).is_file():
            command[i] = str((ROOT/arg).resolve())
    result = {'exit_code':None, 'cleanup_completed':False}
    began = time.monotonic()
    run = Run(ROOT, Path(command[0]).name)
    try:
        with run:
            worker = subprocess.Popen([sys.executable,'-B',__file__,'--worker',*(['--project-cwd'] if args.project_cwd else []),'--',*command],
                                      cwd=ROOT, stdout=sys.stdout, stderr=sys.stderr, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            run.owner['worker_pid'] = worker.pid
            run.save_owner()
            try:
                result['exit_code'] = worker.wait()
            finally:
                if worker.poll() is None:
                    worker.terminate()
                    worker.wait(timeout=10)
        result['cleanup_completed'] = True
        return result['exit_code']
    finally:
        result.update(id=run.id, elapsed_seconds=round(time.monotonic()-began,3))
        (report_root(ROOT)/('run-'+run.id+'.json')).write_text(json.dumps(result,indent=2),encoding='utf-8')
        print('QA cleanup: '+('complete' if result['cleanup_completed'] else 'FAILED; workspace retained'),flush=True)


if __name__ == '__main__':
    sys.exit(main())
