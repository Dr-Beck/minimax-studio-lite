"""Durable, bounded lifecycle records for direct ComfyUI prompt clients."""
import json
import logging
import os
import re
import threading
import time
import uuid
from pathlib import Path

from aiohttp import web
from studio.storage import atomic_json, now, read_json

_SECRET = re.compile(r'(?i)(api.?key|authorization|bearer|password|secret|token|credential)')


def install(server, root):
    import execution
    from studio.data_cleanup import process_alive

    directory = Path(root) / 'data' / 'prompt-diagnostics'
    lock = threading.RLock()
    directory.mkdir(parents=True, exist_ok=True)

    def path_for(prompt_id):
        if not isinstance(prompt_id, str) or str(uuid.UUID(prompt_id)) != prompt_id:
            raise ValueError('invalid prompt id')
        return directory / (prompt_id + '.json')

    def record(prompt_id, state=None, **fields):
        try:
            path = path_for(prompt_id)
            with lock:
                item = read_json(path, {})
                if not isinstance(item, dict):
                    item = {}
                if state == 'queued':
                    item = {'created_at': now()}
                item.update(schema='studio.prompt-diagnostics.v1', prompt_id=prompt_id,
                            updated_at=now(), engine_pid=os.getpid())
                if state:
                    item['state'] = state
                if 'node_id' in fields and item.get('node_id') != fields['node_id']:
                    item.pop('progress', None)
                item.update(fields)
                atomic_json(path, item)
        except Exception:
            logging.exception('Could not persist prompt diagnostics')

    # A former engine's pending/running work cannot survive its process exit.
    for path in directory.glob('*.json'):
        item = read_json(path, {})
        if isinstance(item, dict) and item.get('state') in ('queued', 'running'):
            pid = item.get('engine_pid')
            if isinstance(pid, int) and pid != os.getpid() and not process_alive(pid):
                record(item.get('prompt_id'), 'interrupted', reason='Engine process exited before completion', previous_engine_pid=pid)

    old_put = execution.PromptQueue.put

    def put(queue, item):
        record(item[1], 'queued')
        try:
            return old_put(queue, item)
        except web.HTTPConflict as exc:
            try:
                reason = json.loads(exc.text).get('error', {}).get('message', 'Prompt rejected')
            except (TypeError, ValueError):
                reason = 'Prompt rejected'
            record(item[1], 'rejected', reason=str(reason)[:1000])
            raise
        except Exception:
            record(item[1], 'failed', reason='Queue insertion failed')
            raise

    execution.PromptQueue.put = put
    old_execute = execution.execute

    async def execute(server_arg, dynprompt, caches, current_item, extra_data, executed,
                      prompt_id, execution_list, pending_subgraph_results, pending_async_nodes,
                      ui_outputs, asset_manager):
        node = dynprompt.get_node(current_item)
        record(prompt_id, 'running', node_id=str(current_item)[:256], node_type=str(node.get('class_type', ''))[:256])
        return await old_execute(server_arg, dynprompt, caches, current_item, extra_data, executed,
                                 prompt_id, execution_list, pending_subgraph_results,
                                 pending_async_nodes, ui_outputs, asset_manager)

    execution.execute = execute
    old_message = execution.PromptExecutor.add_message

    def add_message(executor, event, data, broadcast):
        prompt_id = data.get('prompt_id')
        state = {'execution_start': 'running', 'execution_success': 'completed',
                 'execution_error': 'failed', 'execution_interrupted': 'interrupted'}.get(event)
        if prompt_id and state:
            fields = {}
            if event == 'execution_error':
                # Never retain inputs or prompt values. Omit entire sensitive lines.
                def clean(value):
                    return '[redacted]' if _SECRET.search(value) else value[:1000]
                fields['error'] = {'type': clean(str(data.get('exception_type', ''))),
                                   'message': clean(str(data.get('exception_message', ''))),
                                   'traceback': [clean(str(line)) for line in data.get('traceback', [])[-20:]]}
            record(prompt_id, state, **fields)
        return old_message(executor, event, data, broadcast)

    execution.PromptExecutor.add_message = add_message

    old_send = server.send_sync
    last_progress = {}

    def send_sync(event, data, sid=None):
        if event == 'progress' and isinstance(data, dict) and data.get('prompt_id'):
            progress = {key: data[key] for key in ('value', 'max')
                        if type(data.get(key)) in (int, float)}
            tick = time.monotonic()
            if progress and tick - last_progress.get(data['prompt_id'], 0) >= 1:
                last_progress[data['prompt_id']] = tick
                record(data['prompt_id'], progress=progress)
        return old_send(event, data, sid)

    server.send_sync = send_sync

    @server.routes.get('/studio/prompt-diagnostics/{prompt_id}')
    async def prompt_diagnostics(request):
        try:
            path = path_for(request.match_info['prompt_id'])
        except (ValueError, TypeError):
            return web.json_response({'error': 'Invalid prompt ID'}, status=400)
        item = read_json(path, None)
        if item is None:
            return web.json_response({'error': 'Prompt diagnostics not found'}, status=404)
        return web.json_response(item)

    @server.routes.get('/studio/agent-guide')
    async def agent_guide(request):
        guide = Path(root) / 'integrations/openclaw/minimax-studio/RUNTIME_GUIDE.md'
        version = Path(root) / 'VERSION'
        if not guide.is_file():
            return web.json_response({'error': 'Agent runtime guide is unavailable'}, status=404)
        return web.json_response({'version': version.read_text(encoding='utf-8').strip() if version.is_file() else None,
                                  'guide': guide.read_text(encoding='utf-8'),
                                  'object_info': '/object_info',
                                  'diagnostics': '/studio/prompt-diagnostics/{prompt_id}',
                                  'recovery': '/studio/recovery/{prompt_id}'})
