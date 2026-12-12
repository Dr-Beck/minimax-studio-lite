"""Local, explicitly configured resources for the Exo2Ego worker."""
import os
import sys
from pathlib import Path

ENGINE=Path(__file__).resolve().parent
STUDIO=ENGINE.parent

def resource(name):
    value=os.environ.get(name)
    if not value:
        raise RuntimeError(f'Не указан путь компонента {name}')
    return Path(value).expanduser().resolve()

def work():
    return resource('EXO_PIPELINE_WORK')

def setup():
    # This inference-only worker does not use assisted text decoding or ROC
    # metrics. Portable builds can have sklearn metadata without its native
    # runtime. Don't let Transformers auto-discover that optional package.
    sys.modules.setdefault('sklearn', None)
    for key,value in {'USE_TF':'0','USE_FLAX':'0','USE_TORCH':'1','HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','HF_HUB_DISABLE_TELEMETRY':'1','YOLO_OFFLINE':'true','YOLO_AUTOINSTALL':'false','XFORMERS_DISABLED':'1','TORCH_COMPILE_DISABLE':'1','TORCHDYNAMO_DISABLE':'1'}.items():
        os.environ.setdefault(key,value)
    dirs=[]
    if os.environ.get('EXO_DEPS'): dirs.append(resource('EXO_DEPS'))
    if os.environ.get('EXO_UPSTREAM'):
        up=resource('EXO_UPSTREAM')
        dirs.extend((up/'third_party/engine',up/'third_party/h3/src',up/'src'))
    sys.path[:0]=[str(p) for p in dirs]

setup()
