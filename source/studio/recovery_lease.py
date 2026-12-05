"""Short OS-owned source reservation; persistent receipts outlive a crash."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
from .storage import StudioError

@contextmanager
def source_lease(root,source):
    folder=Path(root)/'runtime'/'raw-recovery-locks'
    folder.mkdir(parents=True,exist_ok=True)
    path=folder/(hashlib.sha256(source.encode('utf8')).hexdigest()+'.lock')
    # File remains as an inert lock anchor. OS releases its lock after crash;
    # never delete it, which could split active locks across distinct files.
    with path.open('a+b') as stream:
        stream.seek(0,os.SEEK_END)
        if stream.tell()==0:
            stream.write(b'0');stream.flush()
        stream.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            raise StudioError('Другой процесс проверяет или отправляет восстановление этого prompt. Повторите проверку позже.',409) from None
        try:yield
        finally:
            stream.seek(0)
            if os.name=='nt':
                msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
            else:
                fcntl.flock(stream.fileno(),fcntl.LOCK_UN)
