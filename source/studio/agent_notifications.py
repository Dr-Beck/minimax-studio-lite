"""Stdlib SSE client used by the persistent MCP process and CLI --watch."""
import json
import threading
import time
import urllib.request

from .storage import StudioError


def stream(root, job_id, stopped, deadline=None):
    from agent import connection
    from urllib.parse import urlencode
    while not stopped.is_set() and (deadline is None or time.monotonic() < deadline):
        row = connection(root)
        request = urllib.request.Request(row['url'] + '/api/agent/events?' + urlencode({'job_id': job_id} if job_id else {}),
                                         headers={'Authorization': 'Bearer ' + row['secret'], 'Accept': 'text/event-stream'})
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args, **kwargs):
                return None
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        try:
            remaining = None if deadline is None else max(.05, deadline - time.monotonic())
            with opener.open(request, timeout=25 if remaining is None else min(1, remaining)) as response:
                for raw in response:
                    if stopped.is_set() or (deadline is not None and time.monotonic() >= deadline):
                        return
                    if not raw.startswith(b'data: '):
                        continue
                    value = json.loads(raw[6:])
                    jobs = value.get('jobs', []) if value.get('schema') == 'studio.events.v1' else [value]
                    for job in jobs:
                        if not job_id or job.get('job_id') == job_id:
                            yield job
                            if job_id and job.get('status') in ('completed', 'failed', 'cancelled', 'interrupted'):
                                return
        except (OSError, ValueError) as exc:
            if getattr(exc, 'code', None) in (401, 403):
                raise StudioError('Доступ к событиям агента отключён.', 403) from exc
            # Only reconnect observation. Never restart Studio or submit /prompt.
            delay = 2 if deadline is None else max(0, min(.2, deadline - time.monotonic()))
            if stopped.wait(delay):
                return


class Notifications:
    def __init__(self, root, send):
        self.root, self.send = root, send
        self.stopped = threading.Event()
        self.watched = set()
        self.level = 'info'

    def watch(self, value):
        jid = value.get('job_id') if isinstance(value, dict) else None
        if not jid or jid in self.watched:
            return
        self.watched.add(jid)
        threading.Thread(target=self.worker, args=(jid,), daemon=True, name='studio-notify-' + jid[:8]).start()

    def worker(self, jid):
        try:
            previous = None
            for job in stream(self.root, jid, self.stopped):
                signature = (job.get('status'), job.get('stage'), job.get('step'), job.get('steps'), job.get('progress', {}).get('stalled'))
                if signature == previous:
                    continue
                previous = signature
                level = 'error' if job.get('status') in ('failed', 'interrupted') else 'warning' if job.get('progress', {}).get('stalled') else 'info'
                levels = ['debug', 'info', 'notice', 'warning', 'error', 'critical', 'alert', 'emergency']
                if levels.index(level) >= levels.index(self.level):
                    self.send({'jsonrpc': '2.0', 'method': 'notifications/message',
                               'params': {'level': level, 'logger': 'minimax-studio.jobs', 'data': job}})
        except Exception as exc:
            if not self.stopped.is_set():
                self.send({'jsonrpc': '2.0', 'method': 'notifications/message',
                           'params': {'level': 'warning', 'logger': 'minimax-studio.jobs',
                                      'data': {'job_id': jid, 'error': str(exc), 'next': 'studio_read(kind=job,job_id=...)'}}})
