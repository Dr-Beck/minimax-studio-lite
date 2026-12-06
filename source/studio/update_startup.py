"""Select the latest signed cumulative update before opening the desktop."""
from pathlib import Path
import sys
import threading
from types import SimpleNamespace

from .auto_update import AutoUpdate
from .storage import atomic_json


def check(root, progress=None):
    root = Path(root).resolve()
    state = root / 'runtime/auto-update'
    if (state / 'transaction.json').exists():
        return
    closing = threading.Event()
    client = AutoUpdate(SimpleNamespace(store=SimpleNamespace(root=root), closing=closing, agent_mode=False))
    if not client.enabled or not client.eligible():
        return
    # Even when an older archive is ready, check for its replacement. The
    # background client only swaps the receipt after signature and ZIP checks.
    client.begin(automatic=True)
    while client.worker and client.worker.is_alive():
        client.worker.join(.25)
        if progress is not None:
            status = client.status()
            atomic_json(progress, {k: status.get(k) for k in
                                  ('state', 'version', 'bytes_downloaded', 'bytes_total', 'bytes_per_second')})
            if progress.with_suffix('.cancel').exists():
                closing.set()
                client.worker.join(.6)
                break
    return client.status()


if __name__ == '__main__':
    check(sys.argv[1], Path(sys.argv[2]) if len(sys.argv) > 2 else None)
