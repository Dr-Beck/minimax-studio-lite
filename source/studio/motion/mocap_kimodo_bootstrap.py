"""Load only Kimodo's skeleton and skin modules in isolated worker processes."""
from importlib.machinery import ModuleSpec
from pathlib import Path
import sys
import types


def prepare():
    source=Path(sys.executable).resolve().parents[2]/'source'
    package=source/'kimodo'
    if not package.is_dir():
        # A caller may already have supplied Kimodo on PYTHONPATH.
        package=next((Path(p)/'kimodo' for p in sys.path if (Path(p)/'kimodo').is_dir()),package)
    if not package.is_dir(): raise ImportError('Kimodo source was not found beside its environment')
    for name, folder in [('kimodo',package),('kimodo.viz',package/'viz')]:
        if name in sys.modules: continue
        module=types.ModuleType(name)
        module.__path__=[str(folder)]; module.__package__=name
        module.__spec__=ModuleSpec(name,loader=None,is_package=True)
        module.__spec__.submodule_search_locations=module.__path__
        sys.modules[name]=module
