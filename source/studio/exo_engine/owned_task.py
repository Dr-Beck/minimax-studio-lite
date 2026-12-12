"""Set a process-local lifetime for one calculation and all its children."""
from pathlib import Path
import runpy
import os
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent.parent))
import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0,str(_Path(__file__).resolve().parent))
from exo_config import setup
setup()
from studio.desktop_lifetime import DesktopProcessGroup
group=DesktopProcessGroup()
if os.name=="nt": group.watch_owner(os.getppid(), HERE.parent.parent)
if sys.argv[1] not in ('actors.py','pipeline.py'): raise SystemExit(2)
sys.argv=sys.argv[1:]
sys.argv[0]=str(HERE/sys.argv[0])
runpy.run_path(sys.argv[0],run_name='__main__')
