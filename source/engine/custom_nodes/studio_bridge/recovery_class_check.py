"""Inspect registered classes in the live renderer; unknown mappings are unverified."""
import inspect
import sys
from pathlib import Path

def verified_classes(names):
    import nodes
    import comfy.samplers
    from . import NODE_CLASS_MAPPINGS as studio_nodes
    from .raw_recovery import node_classes
    comfy_root=Path(comfy.samplers.__file__).resolve().parent.parent
    extras=comfy_root/'comfy_extras'
    sla_root=Path(__file__).resolve().parents[1]/'H3SLA'
    dynamic=node_classes()
    result=[]
    for name in names:
        if not isinstance(name,str):continue
        cls=nodes.NODE_CLASS_MAPPINGS.get(name)
        if cls is None:continue
        if name in dynamic:
            if cls is dynamic[name]:result.append(name)
            continue
        if name in studio_nodes:
            if cls is studio_nodes[name]:result.append(name)
            continue
        if getattr(nodes,name,None) is cls:
            result.append(name);continue
        try:
            path=Path(inspect.getfile(cls)).resolve()
            module=sys.modules.get(cls.__module__)
            if (cls.__name__==name and module is not None and getattr(module,name,None) is cls
                    and (path.is_relative_to(extras) or path.is_relative_to(sla_root))):
                result.append(name)
        except (OSError,TypeError,AttributeError):pass
    return result
