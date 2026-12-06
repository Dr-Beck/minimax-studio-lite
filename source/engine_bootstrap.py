"""Run existing Comfy code with Studio paths, never edit the source installation."""
import os
from pathlib import Path
import runpy
import sys

root = Path(__file__).resolve().parent
comfy = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(root))
from studio.engine import local_environment
os.environ.update(local_environment(root))
if Path(sys.prefix).name.startswith('cu128-'):
    from studio.cuda_runtime import configure_process
    configure_process()
else:
    import triton
    # Explicit Python knob also supports volumes where 8.3 aliases are unavailable.
    triton.knobs.cache.dir = os.environ["TRITON_CACHE_DIR"]
sys.path.insert(0, str(comfy))
sys.argv = [str(comfy / "main.py")] + sys.argv[2:]
os.chdir(root / "engine")
from studio.cuda_check import watch_torch
watch_torch(sys.argv[1:])
runpy.run_path(str(comfy / "main.py"), run_name="__main__")
