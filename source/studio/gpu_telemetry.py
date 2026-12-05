"""Read-only NVIDIA telemetry. Cached across browser tabs; never loads models."""
import csv
import shutil
import subprocess
import threading
import time
from datetime import datetime, timezone

_lock=threading.Lock()
_cached=None
_at=0.0

def snapshot(force=False):
    global _cached,_at
    with _lock:
        if not force and _cached is not None and time.monotonic()-_at<2:return _cached
        try:
            binary=shutil.which('nvidia-smi')
            if not binary:raise RuntimeError('unavailable')
            result=subprocess.run([binary,'--query-gpu=index,name,utilization.gpu,memory.used,memory.total,uuid,pci.bus_id','--format=csv,noheader,nounits'],capture_output=True,text=True,timeout=3,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),check=True)
            cards=[]
            for row in csv.reader(result.stdout.splitlines()):
                if len(row) not in (5,7):continue
                def value(text):
                    try:return float(text.strip())
                    except ValueError:return None
                cards.append({'index':row[0].strip(),'name':row[1].strip(),'load':value(row[2]),'memory_used_mb':value(row[3]),'memory_total_mb':value(row[4])})
                if len(row)==7:cards[-1].update(uuid=row[5].strip(),pci_bus_id=row[6].strip())
            _cached={'available':bool(cards),'gpus':cards,'sampled_at':datetime.now(timezone.utc).isoformat(),'message':'' if cards else 'Данные видеокарт недоступны.'}
        except (OSError,subprocess.SubprocessError,RuntimeError):
            _cached={'available':False,'gpus':[],'sampled_at':datetime.now(timezone.utc).isoformat(),'message':'Датчик видеокарты недоступен. Это не означает остановку генерации.'}
        _at=time.monotonic()
        return _cached
