"""Cross-process leases for deleting one project while raw prompts may arrive."""
from contextlib import contextmanager
import os
from pathlib import Path
from .storage import atomic_json, read_json, identifier, StudioError

def lease_dir(root):return Path(root)/'runtime'/'project-delete-leases'

def graph_uses(graph,pid,folder,root=None):
    folder=Path(folder).resolve()
    # Comfy accepts relative file names as well as absolute paths. Resolve
    # against its application and input/output directories, not Studio's
    # arbitrary current working directory. This is evidence of a dependency,
    # not proof that an opaque custom node has no other dependencies.
    bases=[]
    if root is not None:
        root=Path(root).resolve()
        bases=[root,root/'engine',root/'engine'/'input',root/'engine'/'output',root/'engine'/'temp']
    def visit(value,key=''):
        if isinstance(value,dict):return any(visit(v,k) for k,v in value.items())
        if isinstance(value,list):return any(visit(v,key) for v in value)
        if not isinstance(value,str):return False
        if key=='project_id' and value==pid:return True
        try:
            path=Path(value)
            if path.is_absolute():return path.resolve().is_relative_to(folder)
            return any((base/path).resolve().is_relative_to(folder) for base in bases)
        except (OSError,ValueError):return False
    return visit(graph)

def owner_alive(pid):
    if type(pid) is not int or pid<=0:return False
    if os.name=='nt':
        from .data_cleanup import process_alive
        return process_alive(pid)
    try:os.kill(pid,0);return True
    except ProcessLookupError:return False
    except PermissionError:return True

def queue_rejection(root,graph):
    directory=lease_dir(root)
    if directory.is_dir():
        for path in directory.glob('*.json'):
            lease=read_json(path,{})
            if not owner_alive(lease.get('owner_pid')):
                path.unlink(missing_ok=True);continue
            # Unknown custom nodes can calculate any path at runtime. The lease
            # only lasts for the physical removal, never while a request waits.
            return 'Project deletion is finishing; retry this prompt shortly.'
    # Specific Studio project inputs must not silently point to removed data.
    from .storage import Store
    store=Store(root)
    for node in graph.values():
        if not isinstance(node,dict):continue
        inputs=node.get('inputs',{});kind=str(node.get('class_type',''))
        pid=inputs.get('project_id') if isinstance(inputs,dict) else None
        if kind in {'LoadVideo','LoadImage','LoadAudio','VHS_LoadVideo','VHS_LoadAudio'} and isinstance(inputs,dict):
            for name in ('path','file','video','image','audio','filename'):
                value=inputs.get(name)
                if isinstance(value,str):
                    try:
                        candidate=Path(value)
                        if candidate.is_absolute() and not candidate.is_file():
                            return 'Referenced input file is missing; prompt was not queued.'
                    except (OSError,ValueError):return 'Referenced input path is invalid; prompt was not queued.'
        if kind.startswith('Studio') and isinstance(pid,str):
            try:
                identifier(pid)
                if not (store.project_dir(pid)/'project.json').is_file():return 'Referenced Studio project does not exist; prompt was not queued.'
            except (StudioError,OSError,ValueError):return 'Referenced Studio project is invalid; prompt was not queued.'
    return None

@contextmanager
def project_deletion_lease(service,pid,folder):
    pid=identifier(pid);path=lease_dir(service.store.root)/(pid+'.json')
    atomic_json(path,{'owner_pid':os.getpid(),'project_id':pid,'folder':str(folder.resolve())})
    try:
        from .deferred_deletion import busy, DeletionBusy
        if busy(service,pid):raise DeletionBusy()
        yield
    finally:
        path.unlink(missing_ok=True)
