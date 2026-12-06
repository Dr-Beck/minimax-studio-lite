"""Ask the owning desktop launcher for a normal window close and update."""
import os
import time

from .storage import StudioError, atomic_json


def request_restart(server, version):
    service = server.service
    owner = getattr(service, 'desktop_owner', None)
    if not owner or owner != os.getppid() or not service.desktop_mode:
        raise StudioError('Закройте Studio и запустите MiniMax Studio.exe для установки.', 409)
    updater = service.auto_update
    with service.store.lock:
        if any(job.get('status') in ('queued', 'running', 'cancelling')
               for job in service.jobs.values()):
            raise StudioError('Дождитесь завершения текущих заданий. Обновление сохранено.', 409)
    if service.engine.status().get('status') == 'ready':
        queue = service.engine.call('/queue')
        if not isinstance(queue, dict) or not all(isinstance(queue.get(k), list) for k in ('queue_running','queue_pending')):
            raise StudioError('Проверка очереди движка не удалась. Обновление сохранено.', 409)
        if queue.get('queue_running') or queue.get('queue_pending'):
            raise StudioError('В движке ещё выполняются задания. Обновление сохранено.', 409)
    with updater.lock:
        state = updater.status()
        if not state['enabled'] or state['state'] != 'ready' or state['version'] != version:
            raise StudioError('Проверьте текущую версию обновления.', 409)
        folder = service.store.root / 'runtime/auto-update'
        signal = folder / ('restart-%d.json' % owner)
        reply = signal.with_name(signal.name + '.reply')
        reply.unlink(missing_ok=True)
        atomic_json(signal, dict(backend=os.getpid(), version=version, time=time.time()))
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        try:
            result = reply.read_text(encoding='ascii')
        except OSError:
            result = ''
        if result:
            reply.unlink(missing_ok=True)
            if result == 'closing':
                return {'requested': True}
            if result == 'windows':
                raise StudioError('Оставьте открытым одно окно Studio и повторите установку.', 409)
            break
        time.sleep(.08)
    signal.unlink(missing_ok=True)
    raise StudioError('Закройте окна Studio и откройте MiniMax Studio.exe. Патч уже скачан.', 409)
