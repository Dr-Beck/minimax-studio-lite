"""SSE for the UI and authenticated local agent. No generation polling by clients."""
import json
import secrets
from urllib.parse import parse_qs, urlsplit

from .storage import StudioError


def serve(handler, agent=False):
    service = handler.service
    if agent:
        handler.server.agent_console.enabled()
        if not secrets.compare_digest(handler.headers.get('Authorization', ''), 'Bearer ' + handler.server.agent_secret):
            raise StudioError('Недопустимый локальный клиент Studio.', 403)
    query = parse_qs(urlsplit(handler.path).query)
    selected = query.get('job_id', [None])[0]
    project_id = query.get('project_id', [None])[0]
    handler.send_response(200)
    handler.send_header('Content-Type', 'text/event-stream; charset=utf-8')
    handler.send_header('Cache-Control', 'no-store')
    handler.send_header('Connection', 'close')
    handler.end_headers()
    handler.close_connection = True
    handler.connection.settimeout(20)
    from .job_status import view

    def send(name, value, cursor):
        message = f'id: {service.events.epoch}:{cursor}\nevent: {name}\ndata: ' + json.dumps(value, ensure_ascii=False) + '\n\n'
        handler.wfile.write(message.encode('utf-8'))
        handler.wfile.flush()

    # Always resync on reconnect, including terminal jobs missed during disconnect.
    with service.store.lock:
        cursor = service.events.sequence
        jobs = [view(service, job) for job in service.jobs.values()
                if (not selected or job['id'] == selected) and (not project_id or job.get('project_id') == project_id)]
    send('snapshot', {'schema': 'studio.events.v1', 'jobs': jobs, 'cursor': cursor, 'epoch': service.events.epoch}, cursor)
    while not service.closing.is_set():
        if agent and service.settings.get().get('agent_control_enabled') is not True:
            return
        cursor, rows = service.events.read(cursor, timeout=5)
        ids = list(dict.fromkeys(row['job_id'] for row in rows))
        with service.store.lock:
            if not rows:
                ids = [j['id'] for j in service.jobs.values() if j.get('status') in ('queued', 'running', 'cancelling')]
            values = [view(service, service.jobs[jid]) for jid in ids if jid in service.jobs
                      and (not selected or jid == selected) and (not project_id or service.jobs[jid].get('project_id') == project_id)]
        if values:
            for value in values:
                send('job', value, cursor)
        else:
            handler.wfile.write(b': heartbeat\n\n')
            handler.wfile.flush()
