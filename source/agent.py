"""Portable local agent entry point. MCP stdout contains JSON-RPC only."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from studio.agent_console import INSTRUCTIONS, TOOLS, setup
from studio.storage import StudioError, read_json

OPEN_TOOL = {'name': 'studio_open', 'description': 'Start Studio for a user generation/editing request, without a desktop or browser. Reuse an existing instance. Requires agent control enabled. Waits for API readiness. Does not resume interrupted jobs; never restart automatically after losing a running job.',
             'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False}}
ALL_TOOLS = [*TOOLS, OPEN_TOOL]
LIMIT = 8 * 1024 * 1024


def connection(root=ROOT):
    value = read_json(root / 'runtime/agent-connection.json')
    if not value or value.get('root') != str(root.resolve()):
        raise StudioError('Studio закрыта. Откройте её обычным запускателем или явной командой studio_open.', 503)
    url = urlsplit(value.get('url', ''))
    if url.scheme != 'http' or url.hostname != '127.0.0.1' or not url.port or url.path or url.query or url.fragment or url.username or url.password:
        raise StudioError('Некорректное локальное подключение Studio.', 403)
    if not isinstance(value.get('secret'), str) or len(value['secret']) != 64:
        raise StudioError('Локальное подключение Studio устарело.', 403)
    return value


def call(name, arguments, root=ROOT):
    if name == 'studio_open':
        if arguments != {}:
            raise StudioError('studio_open не принимает параметров.')
        return open_studio(root)
    if name == 'studio_close':
        if arguments != {}:
            raise StudioError('studio_close не принимает параметров.')
        from studio.agent_lifetime import process_exit_waiter
        row = connection(root)
        with process_exit_waiter(row['pid']) as wait:
            result = remote_call(name, arguments, root)
            if not wait(30):
                raise StudioError('Остановка запрошена, но завершение процесса ещё не подтверждено. Проверьте status.', 503)
        return {**result, 'state': 'closed', 'process_exited': True}
    return remote_call(name, arguments, root)


def remote_call(name, arguments, root=ROOT, *, timeout=300):
    row = connection(root)
    data = json.dumps({'name': name, 'arguments': arguments}, ensure_ascii=False, allow_nan=False).encode('utf-8')
    if len(data) > LIMIT:
        raise StudioError('Запрос больше 2 МиБ.')
    request = urllib.request.Request(row['url'] + '/api/agent/call', data=data,
                                    headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + row['secret']})
    # Do not forward the local credential through system proxies or redirects.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        try:
            details = json.load(exc)
            message = details.pop('error', 'Ошибка Studio')
            details.pop('status', None)
        except ValueError:
            message = 'Ошибка локального сервера Studio.'
            details = {}
        raise StudioError(message, exc.code, **details) from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise StudioError('Studio недоступна или ответ задержался. Не создавайте новый request_id: проверьте состояние и повторите тот же запрос. Автоматический перезапуск отключён.', 503) from None


def open_studio(root):
    if read_json(root / 'data/settings.json', {}).get('agent_control_enabled') is not True:
        raise StudioError('Сначала включите Настройки → Агенты в Studio.', 403)
    try:
        status=_readiness(root)
        return {'state':'already_open','mode':status.get('launch_mode','desktop'),'process_id':status.get('process_id')}
    except StudioError as exc:
        if exc.status!=503:raise
    from studio.agent_lifetime import spawn_host, start_lock
    with start_lock(root):
        try:
            status = _readiness(root)
            return {'state': 'already_open', 'mode': status.get('launch_mode', 'desktop'), 'process_id': status.get('process_id')}
        except StudioError as exc:
            if exc.status != 503:
                raise
        # A live owner with an unresponsive endpoint may still be rendering.
        # Never launch a competing host merely because a read timed out.
        from studio.agent_lifetime import connection_owner_alive, agent_host_locked
        try:
            row = connection(root)
        except StudioError as exc:
            if exc.status != 503:
                raise
            row = None
        if row and connection_owner_alive(root, row):
            raise StudioError(f"Studio отвечает с задержкой (PID {row['pid']}). Проверьте status и повторите studio_open; новый сервер не запущен.", 503)
        if agent_host_locked(root):
            raise StudioError('Фоновая Studio уже работает, но пока не отвечает. Проверьте status и повторите studio_open; новый сервер не запущен.', 503)
        pid = spawn_host(root)
        deadline = time.monotonic() + 50
        while time.monotonic() < deadline:
            try:
                status = _readiness(root)
                return {'state': 'ready', 'mode': status.get('launch_mode'), 'process_id': status.get('process_id'),
                        'next': 'Read studio_catalog, prepare and run the requested task. After completion use studio_close if mode=agent.'}
            except StudioError as exc:
                if exc.status != 503:
                    raise
            time.sleep(0.25)
        raise StudioError(f'Studio ещё не готова (PID {pid}). Проверьте runtime/logs/agent-host.log и status; не запускайте повторную генерацию.', 503)


def _readiness(root):
    try:
        return remote_call('studio_ping', {}, root, timeout=3)
    except StudioError as exc:
        if exc.status != 400 or str(exc) != 'Неизвестный инструмент или его параметры.':
            raise
    # Compatibility with a previously running Studio that predates ping.
    return remote_call('studio_read', {'kind':'status'}, root, timeout=10)


def error(code, message):
    return {'error': {'code': code, 'message': message}}


def dispatch_rpc(request):
    if not isinstance(request, dict) or request.get('jsonrpc') != '2.0' or not isinstance(request.get('method'), str):
        return {'jsonrpc': '2.0', 'id': None, **error(-32600, 'Invalid Request')}
    if 'id' not in request:
        return None
    ident = request['id']
    if not (ident is None or type(ident) in (str, int)):
        return {'jsonrpc': '2.0', 'id': None, **error(-32600, 'Invalid request id')}
    method, params = request['method'], request.get('params', {})
    result = None
    if not isinstance(params, dict):
        result = error(-32602, 'params must be an object')
    elif method == 'initialize':
        requested = params.get('protocolVersion')
        version = requested if requested in ('2024-11-05', '2025-03-26', '2025-06-18', '2025-11-25') else '2025-11-25'
        result = {'result': {'protocolVersion': version, 'capabilities': {'tools': {}, 'logging': {}},
                            'serverInfo': {'name': 'minimax-studio', 'version': (ROOT / 'VERSION').read_text(encoding='utf-8').strip()},
                            'instructions': INSTRUCTIONS}}
    elif method == 'ping':
        result = {'result': {}}
    elif method == 'logging/setLevel':
        result = ({'result': {}} if params.get('level') in ('debug', 'info', 'notice', 'warning', 'error', 'critical', 'alert', 'emergency')
                  else error(-32602, 'Invalid logging level'))
    elif method == 'tools/list':
        result = {'result': {'tools': ALL_TOOLS}}
    elif method == 'tools/call':
        name, args = params.get('name'), params.get('arguments', {})
        if name not in [t['name'] for t in ALL_TOOLS] or not isinstance(args, dict):
            result = error(-32602, 'Unknown tool or invalid arguments')
        else:
            try:
                value = call(name, args)
                result = {'result': {'content': [{'type': 'text', 'text': json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2)}], 'structuredContent': value, 'isError': False}}
            except Exception as exc:
                value = {'error': str(exc), 'status': getattr(exc, 'status', 400), **getattr(exc, 'details', {})}
                result = {'result': {'content': [{'type': 'text', 'text': json.dumps(value, ensure_ascii=False, indent=2)}], 'structuredContent': value, 'isError': True}}
    else:
        result = error(-32601, 'Method not found')
    return {'jsonrpc': '2.0', 'id': ident, **result}


def serve(stdin=None, stdout=None):
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    import threading
    from studio.agent_notifications import Notifications
    output_lock = threading.Lock()
    def send(value):
        with output_lock:
            stdout.write(json.dumps(value, ensure_ascii=False, allow_nan=False) + '\n')
            stdout.flush()
    notifications = Notifications(ROOT, send)
    while True:
        line = stdin.readline(LIMIT + 1)
        if not line:
            notifications.stopped.set()
            break
        if len(line) > LIMIT:
            # Discard the entire oversized record, not a suffix interpreted as another RPC.
            while line and not line.endswith('\n'):
                line = stdin.readline(LIMIT + 1)
            response = {'jsonrpc': '2.0', 'id': None, **error(-32700, 'Request too large')}
        else:
            try:
                request = json.loads(line, parse_constant=lambda v: (_ for _ in ()).throw(ValueError(v)))
                response = dispatch_rpc(request)
                if isinstance(request, dict) and request.get('method') == 'logging/setLevel':
                    level = request.get('params', {}).get('level')
                    if level in ('debug', 'info', 'notice', 'warning', 'error', 'critical', 'alert', 'emergency'):
                        notifications.level = level
            except (ValueError, UnicodeError):
                response = {'jsonrpc': '2.0', 'id': None, **error(-32700, 'Parse error')}
        if response is not None:
            send(response)
            if 'result' in response and not response['result'].get('isError'):
                notifications.watch(response['result'].get('structuredContent'))


def main():
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description='Локальный пульт MiniMax Studio: MCP или один JSON-запрос.')
    parser.add_argument('--mcp', action='store_true')
    parser.add_argument('--config', action='store_true')
    parser.add_argument('--watch', action='store_true', help='После запуска получать события до завершения задания без опроса.')
    parser.add_argument('tool', nargs='?', choices=[t['name'] for t in ALL_TOOLS])
    parser.add_argument('--input', help='Путь к UTF-8 JSON; - означает stdin. Без параметра используется {}.')
    args = parser.parse_args()
    if args.mcp:
        serve()
        return
    if args.config:
        print(json.dumps(setup(ROOT, read_json(ROOT / 'data/settings.json', {}).get('agent_control_enabled', False)), ensure_ascii=False, indent=2))
        return
    if not args.tool:
        parser.print_help()
        return
    try:
        data = (json.loads(sys.stdin.read(LIMIT + 1)) if args.input == '-' else json.loads(Path(args.input).read_text(encoding='utf-8-sig'))) if args.input else {}
        value = call(args.tool, data)
        print(json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2), flush=True)
        if args.watch and value.get('job_id'):
            import threading
            from studio.agent_notifications import stream
            for job in stream(ROOT, value['job_id'], threading.Event()):
                print(json.dumps(job, ensure_ascii=False, allow_nan=False, indent=2), flush=True)
    except Exception as exc:
        print(json.dumps({'error': str(exc), 'status': getattr(exc, 'status', 400), **getattr(exc, 'details', {})}, ensure_ascii=False, indent=2))
        raise SystemExit(1)


if __name__ == '__main__':
    main()
