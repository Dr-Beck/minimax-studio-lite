from __future__ import annotations

import json
import mimetypes
import os
import re
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit, parse_qs

from .storage import StudioError, contained
from .media_inputs import MAX_UPLOAD_BYTES, upload_asset


class StudioHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows SO_REUSEADDR permits a second live listener to hijack this
    # port. POSIX reuse-address permits ordinary restart after TIME_WAIT while
    # still refusing a second live listener; reuse-port is never enabled.
    allow_reuse_address = os.name != 'nt'
    allow_reuse_port = False

    def server_bind(self):
        if os.name == 'nt':
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 0)
            if hasattr(socket, 'SO_REUSEPORT'):
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 0)
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def __init__(self, address, service):
        super().__init__(address, Handler)
        self.service = service
        service.studio_http_port = self.server_port
        from .setup_runtime_packages import RuntimePackages
        self.runtime_packages = RuntimePackages(service.store.root, on_changed=lambda: service.prepare_engine_cache(refresh=True))
        self.maxine_packages = RuntimePackages(service.store.root, optional=True)
        from .setup_automatic import AutomaticSetup
        self.automatic_setup = AutomaticSetup(service, self.runtime_packages, self.maxine_packages)
        self.setup_admission_lock = threading.RLock()
        from .agent_console import AgentConsole, publish_connection
        self.agent_console = AgentConsole(service)
        def request_shutdown():
            import threading
            # Allow the authenticated response to flush before closing the job.
            timer = threading.Timer(0.25, self.shutdown)
            timer.daemon = True
            timer.start()
        self.agent_console.shutdown_callback = request_shutdown
        publish_connection(self)

    def server_close(self):
        from .agent_console import remove_connection
        remove_connection(self)
        # TCPServer.__init__ calls server_close itself if bind/listen fails,
        # before our service is assigned. Do not close the shared service when
        # the caller will try the next port.
        if hasattr(self, 'service'):
            from .writer_servers import search
            search(self.service).close()
        if hasattr(self, 'automatic_setup'):
            self.automatic_setup.shutdown()
        if hasattr(self, 'service'):
            getattr(self.service, 'stop_engine_cache', lambda: None)()
            from .motion_workspace import shutdown as shutdown_motion
            shutdown_motion(self.service)
            self.service.settings.local_writer.close()
        super().server_close()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    @property
    def service(self):
        return self.server.service

    def log_message(self, format, *args):
        # Never log URL query strings, request bodies or credential fields.
        pass

    def guard(self):
        allowed = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
        if self.headers.get("Host") not in allowed:
            raise StudioError("Недопустимый адрес приложения.", 403)
        if self.headers.get("Sec-Fetch-Site") == "cross-site":
            raise StudioError("Запрос с другого сайта отклонён.", 403)
        origin = self.headers.get("Origin")
        if origin and origin not in {"http://" + host for host in allowed}:
            raise StudioError("Запрос с другого сайта отклонён.", 403)

    def json_body(self):
        if self.headers.get_content_type() != "application/json":
            raise StudioError("Ожидается JSON.", 415)
        length = self.body_length(8 * 1024 * 1024)
        try:
            value = json.loads(self.rfile.read(length))
            if not isinstance(value, dict):
                raise ValueError()
            return value
        except (ValueError, UnicodeDecodeError):
            raise StudioError("Некорректный JSON.") from None

    def body_length(self, limit):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise StudioError("Некорректная длина запроса.")
        if length < 0 or (limit is not None and length > limit) or self.headers.get("Transfer-Encoding"):
            self.close_connection = True
            raise StudioError("Файл или запрос слишком большой.", 413)
        return length

    def send_json(self, body, status=200):
        data = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.handle_request()

    def do_POST(self):
        self.handle_request()

    def do_PUT(self):
        self.handle_request()

    def handle_request(self):
        try:
            try:
                self.guard()
            except StudioError:
                # A rejected small POST can still have unread body bytes. On
                # Windows closing that socket may reset it before the client
                # receives the 403. Drain only a bounded body, never route it.
                self.close_connection = True
                try:
                    length = int(self.headers.get('Content-Length', '0'))
                    if 0 < length <= 2 * 1024 * 1024 and not self.headers.get('Transfer-Encoding'):
                        self.connection.settimeout(.5)
                        self.rfile.read(length)
                except (ValueError, OSError):
                    pass
                raise
            path = unquote(urlsplit(self.path).path)
            setup_actions = {'/api/setup/video', '/api/setup/writer', '/api/setup/prepare', '/api/setup/automatic', '/api/setup/runtime-packages',
                '/api/setup/runtime-packages/cancel', '/api/setup/runtime-packages/maxine',
                '/api/setup/runtime-packages/maxine/cancel', '/api/setup/download',
                '/api/setup/download-cancel', '/api/loras/download', '/api/loras/download-cancel'}
            if self.command == 'POST' and path in setup_actions:
                with self.server.setup_admission_lock:
                    automatic = self.server.automatic_setup
                    if path in ('/api/setup/download','/api/setup/download-cancel') and automatic.lanes['video']['status'] in ('running','cancelling'):
                        raise StudioError('Дождитесь загрузки видео или приостановите её в мастере.', 409)
                    if (path not in ('/api/setup/automatic','/api/setup/prepare','/api/setup/video','/api/setup/writer',
                                    '/api/setup/download','/api/setup/download-cancel')
                            and automatic.thread and automatic.thread.is_alive()):
                        raise StudioError('Идёт автоматическая установка. Дождитесь окончания или остановите её.', 409)
                    self.route()
            else:
                self.route()
        except StudioError as exc:
            self.send_json({"error": str(exc), 'status': exc.status, **exc.details}, exc.status)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except (IndexError, KeyError, TypeError, ValueError):
            self.send_json({"error": "Некорректный запрос. Изменения не применены."}, 400)
        except OSError as exc:
            reason = exc.strerror or str(exc)
            self.send_json({"error": "Не удалось прочитать или записать файл. Проверьте свободное место, права доступа и занятость файла. Причина: " + reason}, 507)
        except Exception:
            import traceback
            folder = self.service.store.root / "runtime" / "logs"
            folder.mkdir(parents=True, exist_ok=True)
            with (folder / "server.log").open("a", encoding="utf-8") as log:
                log.write(traceback.format_exc())
            self.send_json({"error": "Внутренняя ошибка. Подробности в runtime/logs/server.log."}, 500)

    def route(self):
        path = unquote(urlsplit(self.path).path)
        method = self.command
        service = self.service
        if path == '/api/h3-terms' and method == 'GET':
            from .h3_terms import status
            return self.send_json(status(service.store.root))
        if path == '/api/h3-terms/accept' and method == 'POST':
            from .h3_terms import accept
            return self.send_json(accept(service.store.root, self.json_body()))
        if path == '/h3-terms/license' and method == 'GET':
            return self.file(service.store.root / 'integrations/release/licenses/MiniMax-H3-Community-LICENSE.txt')
        if path in ('/h3-terms.html', '/h3-terms.js') and method == 'GET':
            return self.file(service.store.root / 'frontend' / path.lstrip('/'))
        if path == '/api/setup/prepare' and method == 'POST':
            self.json_body()
            return self.send_json(self.server.automatic_setup.prepare_on_open())
        if path in ('/api/setup/video','/api/setup/writer') and method == 'POST':
            return self.send_json(self.server.automatic_setup.choose(path.rsplit('/',1)[1], self.json_body()), 202)
        if path == '/api/ui/progress' and method in ('GET','POST'):
            from .storage import read_json, atomic_json
            target=service.store.root/'data/private/progress-view.json'
            if method=='POST':
                compact=self.json_body().get('compact')
                if type(compact) is not bool:raise StudioError('Укажите вид панели прогресса.')
                atomic_json(target,dict(compact=compact))
            return self.send_json(read_json(target,dict(compact=True)))
        if path == '/api/setup/automatic/engine' and method == 'POST':
            if self.json_body().get('action') != 'retry':
                raise StudioError('Неизвестное действие.')
            return self.send_json(self.server.automatic_setup.retry_engine(), 202)
        if path == '/api/setup/automatic':
            if method == 'GET':
                return self.send_json(self.server.automatic_setup.status())
            if method == 'POST':
                payload = self.json_body()
                if payload.get('pack') != 'rtx':
                    from .h3_terms import require
                    require(service.store.root)
                return self.send_json(self.server.automatic_setup.start(payload), 202)
        if path == '/api/setup/automatic/cancel' and method == 'POST':
            self.json_body()
            return self.send_json(self.server.automatic_setup.stop())
        if path == '/api/setup/runtime-packages/maxine':
            if method == 'GET':
                return self.send_json(self.server.maxine_packages.status())
            if method == 'POST':
                return self.send_json(self.server.maxine_packages.start(self.json_body()))
        if path == '/api/setup/runtime-packages/maxine/cancel' and method == 'POST':
            self.json_body()
            return self.send_json(self.server.maxine_packages.stop())
        if path == '/api/setup/runtime-packages':
            if method == 'GET':
                return self.send_json(self.server.runtime_packages.status())
            if method == 'POST':
                return self.send_json(self.server.runtime_packages.start(self.json_body()))
        if path == '/api/setup/runtime-packages/cancel' and method == 'POST':
            self.json_body()
            return self.send_json(self.server.runtime_packages.stop())
        if method == 'GET' and path == '/api/auto-director/readiness':
            from .auto_director import readiness
            return self.send_json(readiness(service))
        if method == 'GET' and path == '/api/results/videos':
            from .results_gallery import list_videos
            return self.send_json(list_videos(service.store))
        legacy = re.fullmatch(r'/api/results/legacy/([A-Za-z0-9_-]+)', path)
        if method == 'GET' and legacy:
            from .results_gallery import legacy_path
            return self.file(legacy_path(service.store, legacy[1]), media=True)
        if path == '/api/recovery-candidates' and method == 'GET':
            from .raw_job_recovery import candidates
            return self.send_json(candidates(service))
        if path=='/api/direct-recovery':
            from .raw_job_recovery import direct_get,direct_submit,direct_status
            query=parse_qs(urlsplit(self.path).query,keep_blank_values=True)
            if method=='GET':
                if len(query.get('prompt_id',[]))!=1:raise StudioError('Укажите исходный prompt_id.',400)
                prompt_id=query['prompt_id'][0]
                if 'request_id' in query:
                    if len(query['request_id'])!=1:raise StudioError('Укажите один request_id.',400)
                    return self.send_json(direct_status(service,prompt_id,query['request_id'][0]))
                return self.send_json(direct_get(service,prompt_id))
            if method=='POST':
                payload=self.json_body()
                return self.send_json(direct_submit(service,payload.get('prompt_id'),payload.get('prompt'),
                    payload.get('request_id'),payload.get('acknowledge_unknown',False),payload.get('acknowledge_side_effects',False)),202)
        if path == '/api/notifications':
            names=('on_complete_url','on_error_url','notify_windows','notify_sound')
            if method == 'GET':
                return self.send_json({k:service.settings.get()[k] for k in names})
            if method == 'POST':
                data=self.json_body()
                if set(data)-set(names):raise StudioError('Неизвестная настройка уведомлений.')
                saved=service.settings.update(data)
                return self.send_json({k:saved[k] for k in names})
        recipe = re.fullmatch(r'/api/projects/([\w-]+)/takes/([\w-]+)/(recipe|restore)', path)
        if recipe:
            from .take_recipe import read, restore
            if method == 'GET' and recipe[3] == 'recipe':
                return self.send_json(read(service, recipe[1], recipe[2]))
            if method == 'POST' and recipe[3] == 'restore':
                return self.send_json(restore(service, recipe[1], recipe[2], self.json_body()))
        if path == '/api/openrouter/models' and method == 'POST':
            from .openrouter import BASE_URL, models
            payload=self.json_body()
            if not isinstance(payload,dict) or set(payload)-{'api_key'}:
                raise StudioError('Укажите ключ OpenRouter.')
            key=payload.get('api_key','')
            if not isinstance(key,str):raise StudioError('Укажите ключ OpenRouter.')
            if not key.strip():
                key=service.settings.key_for({'provider':'openrouter','base_url':BASE_URL})
            return self.send_json(models(key))
        if path.startswith('/api/lora-sweeps'):
            from .lora_sweep import route
            if route(self, path, method):
                return
        if path.startswith('/api/input'):
            from .input_library import route
            if route(self, path, method):
                return
        if method == 'GET' and path in ('/api/events', '/api/agent/events'):
            from .event_stream import serve
            return serve(self, agent=path == '/api/agent/events')
        if path.startswith('/api/loras') or path == '/lora-library.js':
            from .lora_library import route
            if route(self,path,method):return
        if path == '/api/agent/setup' and method == 'GET':
            from .agent_console import setup
            return self.send_json(setup(service.store.root, service.settings.get().get('agent_control_enabled', False)))
        if path == '/api/agent/access' and method == 'POST':
            if not self.headers.get('Origin'):
                raise StudioError('Доступ агентам включается в интерфейсе Studio.', 403)
            payload = self.json_body()
            if set(payload) != {'enabled'} or type(payload['enabled']) is not bool:
                raise StudioError('Укажите enabled: true или false.')
            # Revocation stays available during rendering; existing jobs remain visible/cancellable in the UI.
            with service.store.lock:
                from .storage import atomic_json
                settings = service.settings.get()
                settings['agent_control_enabled'] = payload['enabled']
                atomic_json(service.settings.path, settings)
            return self.send_json({'enabled': payload['enabled']})
        if path == '/api/agent/call' and method == 'POST':
            import secrets
            payload = self.json_body()
            if not secrets.compare_digest(self.headers.get('Authorization', ''), 'Bearer ' + self.server.agent_secret):
                raise StudioError('Недопустимый локальный клиент Studio.', 403)
            if set(payload) != {'name', 'arguments'}:
                raise StudioError('Нужны name и arguments.')
            return self.send_json(self.server.agent_console.call(payload['name'], payload['arguments']))
        if getattr(service, 'cleanup_pending', False) and method != 'GET' and path not in ('/api/storage/cleanup', '/api/engine/stop'):
            raise StudioError('Назначена очистка данных. Закройте Studio и запустите её снова.', 409)
        if getattr(service, 'closing', None) and service.closing.is_set() and method != 'GET':
            raise StudioError('Studio завершает работу.', 409)
        from .motion_workspace import route as motion_route
        if motion_route(self, path, method):
            return
        from .local_writer import route as writer_route
        if writer_route(self, path, method):
            return
        from .refmods_http import route as refmod_route
        if refmod_route(self, path, method):
            return
        if path == '/api/setup/model-sources' and method == 'GET':
            from .model_sources import status
            return self.send_json(status(service))
        if path == '/api/setup/welcome' and method == 'GET':
            from .setup_welcome import should_show
            return self.send_json({'show': should_show(service)})
        if path == '/api/setup/update-patch' and method == 'GET':
            return self.send_json(service.patch_portable.status())
        if path in ('/api/setup/model-free-package', '/api/setup/model-free-package-plan') and method == 'GET':
            return self.send_json(service.model_free_portable.plan() if path.endswith('-plan') else service.model_free_portable.status())
        direct_attempt=re.fullmatch(r'/api/raw-recovery/([^/]+)/([\w-]+)',path)
        if direct_attempt and method=='GET':
            from .raw_job_recovery import direct_status
            return self.send_json(direct_status(service,direct_attempt[1],direct_attempt[2]))
        direct_recovery=re.fullmatch(r'/api/raw-recovery/([^/]+)',path)
        if direct_recovery:
            from .raw_job_recovery import direct_get,direct_submit
            if method=='GET':return self.send_json(direct_get(service,direct_recovery[1]))
            if method=='POST':
                payload=self.json_body()
                return self.send_json(direct_submit(service,direct_recovery[1],payload.get('prompt'),payload.get('request_id'),payload.get('acknowledge_unknown',False),payload.get('acknowledge_side_effects',False)),202)
        raw_attempt = re.fullmatch(r"/api/jobs/([\w-]+)/raw-recovery/([\w-]+)", path)
        if raw_attempt and method=='GET':
            from .raw_job_recovery import attempt_status
            return self.send_json(attempt_status(service,raw_attempt[1],raw_attempt[2]))
        preview_edit = re.fullmatch(r'/api/jobs/([\w-]+)/preview/edit', path)
        if preview_edit and method == 'GET':
            from .render_preview import edit_context
            return self.send_json(edit_context(service, preview_edit[1]))
        preview = re.fullmatch(r'/api/jobs/([\w-]+)/preview', path)
        if preview and method == 'GET':
            from .render_preview import video
            return self.file(video(service, preview[1]), media=True)
        discard_recovery = re.fullmatch(r"/api/jobs/([\w-]+)/discard-recovery", path)
        if discard_recovery and method == 'POST':
            from .project_recovery_cleanup import discard_recovery as discard
            return self.send_json(discard(service, discard_recovery[1]))
        raw_recovery = re.fullmatch(r"/api/jobs/([\w-]+)/raw-recovery", path)
        if raw_recovery:
            from .raw_job_recovery import get, submit
            if method == 'GET':
                return self.send_json(get(service, raw_recovery[1]))
            if method == 'POST':
                payload = self.json_body()
                return self.send_json(submit(service, raw_recovery[1], payload.get('prompt'), payload.get('request_id'), payload.get('acknowledge_unknown',False),payload.get('acknowledge_side_effects',False)), 202)
        if method == "GET":
            if path == '/rtx-licenses/NVIDIA_RTX_Video_SDK_License.pdf':
                installed = service.store.root / 'runtime/bin/rtx-video/NVIDIA_RTX_Video_SDK_License.pdf'
                fallback = Path(__file__).resolve().parents[2] / 'licenses/NVIDIA_RTX_Video_SDK_License.pdf'
                return self.file(installed if installed.is_file() else fallback)
            if path in {f'/maxine-licenses/{name}' for name in (
                'NVIDIA-Software-License-Agreement-2025.05.05.pdf',
                'NVIDIA-Open-Model-License-Agreements-24-10-2025.pdf',
                'product-specific-terms-for-nvidia-ai-products-2025.05.05.pdf',
                'THIRD_PARTY.md', 'ThirdPartyLicenses_VFX_SDK.txt')}:
                return self.file(service.store.root / 'frontend' / path.lstrip('/'))
            if path in ('/api/demo/kimodo-motion.mp4', '/api/demo/kimodo-result.mp4'):
                return self.file(service.store.root / 'frontend' / 'demo' / path.rsplit('/', 1)[-1], media=True)
            if path in ('/input-library.js', '/input-library.css', '/lora-sweep.js', '/lora-sweep.css',
                        '/clip-editor-compact.css', '/clip-editor-layout.css', '/clip-editor-layout.js', '/screen-editor.js',
                        '/motion.html', '/motion.js', '/motion-materials.js', '/motion-library.js', '/motion-ik.js', '/motion-free.js', '/motion-import.js', '/motion-story.js', '/motion-story-timeline.js', '/motion-compare.js', '/motion-demo.js', '/motion.css', '/motion-entry.js'):
                return self.file(service.store.root / 'frontend' / path[1:])
            reference_pick = re.fullmatch(r'/api/reference-picks/([a-f0-9]{24})', path)
            if reference_pick:
                return self.file(service.reference_picker.selected(reference_pick[1]), media=False)
            if path == '/api/storage/cleanup':
                from .data_cleanup import plan
                return self.send_json(plan(service.store.root))
            if path == '/api/clip-edits':
                return self.send_json({'projects':[p for p in service.store.list(trashed=urlsplit(self.path).query=='trashed=1') if p.get('workspace')=='clip_edit']})
            exo_match = re.fullmatch(r'/api/clip-edits/([\w-]+)/exo2ego/(install|results|jobs/([\w-]+)(?:/(result|preview))?)', path)
            if exo_match:
                from .exo2ego import manager
                exo = manager(service)
                if exo_match[2] == 'install': return self.send_json(exo.install_status(exo_match[1]))
                if exo_match[2] == 'results': return self.send_json(exo.results(exo_match[1]))
                if exo_match[4]: return self.file(exo.media(exo_match[1], exo_match[3], exo_match[4]), media=True)
                return self.send_json(exo.job(exo_match[1], exo_match[3]))
            storage_match = re.fullmatch(r'/api/clip-edits/([\w-]+)/storage', path)
            if storage_match:
                return self.send_json(service.clip_editor.storage_info(storage_match[1]))
            clip_match = re.fullmatch(r'/api/clip-edits/([\w-]+)', path)
            if clip_match:
                return self.send_json(service.clip_editor.view(clip_match[1]))
            if path == '/api/setup/downloads':
                return self.send_json(service.model_downloads.status())
            if path == '/api/setup/package':
                return self.send_json(service.portable.status())
            if path == '/api/setup/package/download':
                if service.portable.status()['status'] != 'ready' or not service.portable.path:
                    raise StudioError('Копия ещё не готова.', 409)
                raise StudioError('Комплект подготовлен как папка. Используйте «Открыть папку» и передавайте её целиком.',409)
            if path == '/api/setup/computer':
                return self.send_json(service.computer_check.status())
            if path == '/api/setup/package-plan':
                return self.send_json(service.portable.plan())
            if path == '/api/setup/discover':
                return self.send_json(service.discovery.scan())
            if path == '/api/setup/servers':
                from .writer_servers import catalog
                return self.send_json(catalog(service))
            if path == "/api/generation/options":
                from .generation_options import inventory
                return self.send_json(inventory(service.store.root, service.settings.get()))
            if path == '/api/models/h3':
                from .h3_models import inventory
                from .model_downloads import selectable_models
                result = inventory(service.store.root, service.settings.get())
                result['downloads'] = selectable_models()
                return self.send_json(result)
            if path == '/api/models/encoders':
                from .discovery import encoders
                root = service.store.root
                return self.send_json({'encoders': encoders(root / service.settings.get()['comfy_path'], studio_root=root)})
            if path == "/api/gpu":
                from .gpu_telemetry import snapshot
                from .gpu_policy import resolve
                output=dict(snapshot())
                try:output['selection']=resolve(service.settings.get(),output['gpus'])
                except StudioError as exc:output['selection_error']=str(exc)
                output['requested']=service.settings.get().get('gpu_execution')
                return self.send_json(output)
            if path == "/api/desktop-health":
                # Reaching this handler means the desktop backend is serving.
                # Do not wait for GPU discovery, generation or model downloads.
                import hashlib
                from .build_metadata import metadata
                root = service.store.root
                version, _ = metadata(root)
                return self.send_json(dict(online=True, version=version, process_id=os.getpid(),
                    root_hash=hashlib.sha256(str(root).lower().encode()).hexdigest(),
                    desktop_mode=getattr(service, 'desktop_mode', False),
                    agent_mode=getattr(service, 'agent_mode', False)))
            if path == "/api/status":
                view = parse_qs(urlsplit(self.path).query).get("view") == ["1"]
                return self.send_json(service.status(fresh_renderer=not view))
            if path == "/api/interface-language":
                from .interface_language import preference
                return self.send_json(preference(service.store.root))
            if path == "/api/settings":
                output = service.settings.public()
                output["renderer_url"] = output["comfy_url"]
                return self.send_json(output)
            if path == '/api/update/status':
                return self.send_json(service.auto_update.status())
            if path == "/api/projects":
                return self.send_json({"projects": [p for p in service.store.list(public=True) if p.get('workspace') not in ('clip_edit', 'audio', 'refmod')]})
            if path == '/api/audio':
                return self.send_json({'projects': [p for p in service.store.list() if p.get('workspace') == 'audio']})
            if path == '/api/audio/library':
                return self.send_json(service.audio.library())
            if path == '/api/trash':
                from .deferred_deletion import listing
                return self.send_json({'projects': service.store.list(trashed=True, public=True), 'deferred':listing(service)})
            match = re.fullmatch(r'/api/projects/([\w-]+)/generation-review', path)
            if match:
                from .agent_generation_review import review
                project = service.store.get(match[1])
                return self.send_json({'revision':project['revision'], **review(service, project)})
            match = re.fullmatch(r"/api/projects/([\w-]+)", path)
            if match:
                return self.send_json(service.project(match[1]))
            source_match = re.fullmatch(r'/api/clip-edits/([\w-]+)/source', path)
            if source_match:
                from .clip_edit import source_path
                service.clip_editor.view(source_match[1])
                return self.file(source_path(service.store, service.store.get(source_match[1])), media=True)
            if path.startswith("/media/"):
                return self.media(path[len("/media/"):])
            if path == '/results-gallery.js':
                return self.file(service.store.root / 'frontend' / 'results-gallery.js')
            if path in ('/setup-guided.css', '/setup-cat.png'):
                return self.file(service.store.root / 'frontend' / path[1:])
            if path == '/clip-extension.js':
                return self.file(service.store.root / 'frontend' / 'clip-extension.js')
            if path in ("/exo-editor.js", "/exo-editor.css", "/clip-region.js", "/clip-characters.js", "/clip-video-references.js", "/video-crop.js", "/scene-memory.js", "/", "/index.html", "/favicon.ico", "/studio-icon.png", "/styles.css", "/app.js", "/image-crop.js", "/workspace-controls.js", "/workspace-controls.css", '/clip-editor.html', '/clip-editor.js', '/clip-editor.css', '/audio.html', '/audio.js', '/audio.css', '/audio-references.js', '/studio-nav.js', '/studio-nav.css', '/studio-shell.js', '/model-sources.js', '/setup-wizard.js', '/studio-shell.css', '/studio-progress.js', '/h3-models.js', '/film-extension.js', '/face-reference.js', '/loras.html', '/generation-lora.js', '/number-stepper.js', '/take-upscale.js', '/studio-themes.js', '/theme-init.js', '/compact-ui.css', '/bookends.js', '/theme-flowers.png','/local-writer.js','/local-writer.css', '/idea-first.js', '/auto-director.js', '/scene-output-contract.js', '/seed-control.js', '/seed-panel.js', '/idea-first.css', '/flowers-design.js', '/flowers-design.css', '/blossom-design.js', '/blossom-design.css', '/blossom-reference.css', '/blossom-dark.css', '/theme-unified.css', '/shared-theme-layout.css', '/chrome-state.js', '/fonts/nunito-latin.woff2', '/fonts/nunito-cyrillic.woff2', '/fonts/comfortaa-latin.woff2', '/fonts/comfortaa-cyrillic.woff2', '/theme-flower-corner.png'):
                name = "index.html" if path == "/" else path[1:]
                return self.file(service.store.root / "frontend" / name)
            if path in {f'/blossom-icon-{name}.svg' for name in ('movie','video','user','users','palette','help-circle','flower','settings','music','sparkles','search','film','trash','lightbulb','scroll','check','pencil','wand')}:
                return self.file(service.store.root / 'frontend' / path.lstrip('/'))
            if path in {f'/flower-icon-{name}.svg' for name in ('movie', 'user', 'palette', 'help-circle', 'flower', 'settings', 'video', 'music', 'sparkles', 'search')}:
                return self.file(service.store.root / 'frontend' / path[1:])
            raise StudioError("Не найдено.", 404)
        if path == "/api/uploads" and method == "POST":
            return self.upload()
        if path == '/api/models/lora' and method == 'POST':
            from .user_loras import install, MAX_BYTES
            if not self.headers.get('Origin') or self.headers.get_content_type() != 'application/octet-stream':
                raise StudioError('Добавьте LoRA через настройки моделей.', 403)
            try:
                return self.send_json(install(service.store.root, self.rfile, self.body_length(MAX_BYTES), unquote(self.headers.get('X-File-Name', ''))), 201)
            except Exception:
                self.close_connection = True
                raise
        if path == '/api/clip-edits/import' and method == 'POST':
            from .clip_edit import MAX_BYTES
            if not self.headers.get('Origin') or self.headers.get_content_type() != 'application/octet-stream':
                raise StudioError('Загрузите видео из интерфейса правки участка.',403)
            try:
                return self.send_json(service.clip_editor.import_stream(self.rfile,self.body_length(MAX_BYTES),unquote(self.headers.get('X-File-Name',''))),201)
            except Exception:
                self.close_connection = True
                raise
        payload = self.json_body()
        if method == 'POST' and path in ('/api/setup/servers/search', '/api/setup/servers/cancel', '/api/setup/servers/check'):
            from .writer_servers import search
            if path.endswith('/search') and set(payload) == {'scope'}:
                return self.send_json(search(service).start(payload['scope']), 202)
            if path.endswith('/cancel') and set(payload) == {'id'}:
                return self.send_json(search(service).cancel(payload['id']))
            if path.endswith('/check') and not payload:
                return self.send_json(search(service).check())
            raise StudioError('Некорректные параметры поиска серверов.')
        extension_match = re.fullmatch(r'/api/clip-edits/([\w-]+)/extend', path)
        if extension_match and method == 'POST':
            from .clip_extension import start
            return self.send_json(start(service, extension_match[1], payload), 202)
        seam_match = re.fullmatch(r'/api/projects/([\w-]+)/seam-smooth', path)
        if seam_match and method == 'POST':
            from .seam_smoothing import start
            return self.send_json(start(service,seam_match[1],payload),202)
        seam_finalize = re.fullmatch(r'/api/jobs/([\w-]+)/seam-finalize', path)
        if seam_finalize and method == 'POST':
            from .seam_smoothing import finalize
            return self.send_json(finalize(service,seam_finalize[1]))
        extension_action = re.fullmatch(r'/api/clip-edits/([\w-]+)/(extension-retry|extension-continue|extension-check-copy)', path)
        if extension_action and method == 'POST':
            from .clip_extension import retry, continue_from, check_copy
            result = {'extension-retry': retry, 'extension-continue': continue_from, 'extension-check-copy': check_copy}[extension_action[2]](service, extension_action[1], payload)
            return self.send_json(result, {'extension-retry': 202, 'extension-continue': 201, 'extension-check-copy': 200}[extension_action[2]])
        if path == '/api/references/pick' and method == 'POST':
            if not self.headers.get('Origin'):
                raise StudioError('Выбирайте референсы через интерфейс Studio.', 403)
            return self.send_json(service.reference_picker.choose())
        if path == '/api/storage/cleanup' and method == 'POST':
            from .data_cleanup import schedule
            from .storage import atomic_json
            result = schedule(service, payload)
            self.send_json(result)
            # The launcher sees this only after the HTTP response was written.
            atomic_json(service.store.root / 'runtime/data-cleanup-now.json', {'confirmed': True})
            return
        if path in ('/api/clip-edits/open-local', '/api/clip-edits/open-path') and method == 'POST':
            if not self.headers.get('Origin'):
                raise StudioError('Откройте файл через интерфейс Studio.',403)
            if path.endswith('open-local'):
                from .file_picker import choose_video
                filename = choose_video()
                if filename is None:
                    return self.send_json({'cancelled':True})
            else:
                filename = payload.get('path')
            return self.send_json(service.clip_editor.import_path(filename),201)
        if path == '/api/audio' and method == 'POST':
            return self.send_json(service.audio.create(payload), 201)
        audio_match = re.fullmatch(r'/api/audio/([\w-]+)/(save|prepare|role|trim|reuse)', path)
        if audio_match and method == 'POST':
            result = getattr(service.audio, audio_match[2])(audio_match[1], payload)
            return self.send_json(result, 202 if 'job_id' in result else 200)
        if path == '/api/video-references/autoframe' and method == 'POST':
            from .video_reference import autoframe
            return self.send_json(autoframe(service.store.root,payload))
        reference_match = re.fullmatch(r'/api/projects/([\w-]+)/references/video-edit', path)
        if reference_match and method == 'POST':
            from .video_reference import reframe
            return self.send_json(reframe(service.store, reference_match[1], payload))
        post_match = re.fullmatch(r'/api/projects/([\w-]+)/(reassemble|analyze)',path)
        if post_match and method == 'POST':
            from .take_postprocess import start
            return self.send_json(start(service,post_match[1],payload,post_match[2]),202)
        if path == '/api/screen-composite-inspect' and method == 'POST':
            from .screen_composite import inspect_program
            return self.send_json(inspect_program(payload))
        if path in ('/api/screen-composite-choose', '/api/music-mix-choose') and method == 'POST':
            if not self.headers.get('Origin'):
                raise StudioError('Выберите файл через интерфейс Studio.', 403)
            from .file_picker import choose_video, choose_audio
            selected = (choose_video if path == '/api/screen-composite-choose' else choose_audio)()
            return self.send_json({'path': selected} if selected else {'cancelled': True})
        music_match = re.fullmatch(r'/api/projects/([\w-]+)/(music-mix-save|music-mix-start)', path)
        if music_match and method == 'POST':
            from .music_mix import save, start
            return self.send_json((save if music_match[2] == 'music-mix-save' else start)(service, music_match[1], payload), 200 if music_match[2] == 'music-mix-save' else 202)
        screen_match = re.fullmatch(r'/api/projects/([\w-]+)/(screen-composite-save|screen-composite-start)', path)
        if screen_match and method == 'POST':
            from .screen_composite import save, start
            return self.send_json((save if screen_match[2] == 'screen-composite-save' else start)(service, screen_match[1], payload), 200 if screen_match[2] == 'screen-composite-save' else 202)
        exo_match = re.fullmatch(r'/api/clip-edits/([\w-]+)/exo2ego/(prepare|create|install|jobs/([\w-]+)/cancel)', path)
        if exo_match and method == 'POST':
            from .exo2ego import manager
            exo = manager(service)
            if exo_match[2] == 'prepare': return self.send_json(exo.prepare(exo_match[1],payload))
            if exo_match[2] == 'create': return self.send_json(exo.create(exo_match[1],payload),202)
            if exo_match[2] == 'install': return self.send_json(exo.install(exo_match[1],payload),202)
            return self.send_json(exo.cancel(exo_match[1],exo_match[3]))
        clip_match = re.fullmatch(r'/api/clip-edits/([\w-]+)/(range|chat|apply|audio|discussion|branch|delete|reference-role|lora|characters|region|manual-prompt)',path)
        if clip_match and method == 'POST':
            method = {'range':service.clip_editor.select,'chat':service.clip_editor.chat,'apply':lambda project_id,data:service.clip_editor.apply(project_id,data,external_author=data.get('external_author') is True),'audio':service.clip_editor.set_audio,'discussion':service.clip_editor.new_discussion,'branch':service.clip_editor.branch,'delete':service.clip_editor.delete,'reference-role':service.clip_editor.reference_role,'lora':service.clip_editor.set_lora,'characters':service.clip_editor.set_characters,'region':service.clip_editor.set_region,'manual-prompt':service.clip_editor.prepare_external}[clip_match[2]]
            return self.send_json(method(clip_match[1],payload),202 if clip_match[2] in ('range','chat','apply','branch') else 200)
        if path == '/api/setup/download-plan' and method == 'POST':
            return self.send_json(service.model_downloads.plan(payload.get('path', ''),payload.get('pack','base')))
        if path == '/api/setup/model-sources' and method == 'POST':
            from .model_sources import update
            result = update(service, payload)
            with self.server.automatic_setup.lock:
                self.server.automatic_setup.plans = None
            return self.send_json(result)
        if path == '/api/setup/model-sources/inspect' and method == 'POST':
            from .model_sources import inspect
            return self.send_json(inspect(service, payload))
        if path == '/api/setup/welcome' and method == 'POST':
            from .setup_welcome import mark_shown
            mark_shown(service)
            return self.send_json({'shown': True})
        if path == '/api/setup/model-free-package' and method == 'POST':
            return self.send_json(service.model_free_portable.start(), 202)
        if path == '/api/setup/update-patch' and method == 'POST':
            return self.send_json(service.patch_portable.start(), 202)
        if path == '/api/setup/update-patch/open' and method == 'POST':
            return self.send_json(service.patch_portable.open_folder())
        if path == '/api/setup/model-free-package/open' and method == 'POST':
            return self.send_json(service.model_free_portable.open_folder())
        if path == '/api/setup/model-free-package/cancel' and method == 'POST':
            return self.send_json(service.model_free_portable.cancel())
        if path == '/api/setup/download' and method == 'POST':
            if payload.get('confirmed') is not True:
                raise StudioError('Сначала проверьте список и размер скачивания.')
            return self.send_json(service.model_downloads.start(payload.get('path', ''), payload.get('threads', 16),payload.get('pack','base')), 202)
        if path == '/api/setup/download-cancel' and method == 'POST':
            return self.send_json(service.model_downloads.stop(payload.get('transfer_id')))
        if path == '/api/setup/package/open' and method == 'POST':
            return self.send_json(service.portable.open_folder())
        if path == '/api/results/open' and method == 'POST':
            from .results_gallery import open_gallery
            return self.send_json(open_gallery(service.store))
        if path == '/api/results/reveal' and method == 'POST':
            from .results import reveal_take
            if not all(isinstance(payload.get(key), str) and re.fullmatch(r'[\w-]+', payload[key]) for key in ('project_id', 'take_id')):
                raise StudioError('Выберите проект и готовое видео.')
            return self.send_json(reveal_take(service.store, payload['project_id'], payload['take_id']))
        if path == '/api/results/reveal-export' and method == 'POST':
            from .results import reveal_export
            if not all(isinstance(payload.get(key), str) and re.fullmatch(r'[\w-]+', payload[key]) for key in ('project_id', 'export_id')):
                raise StudioError('Выберите проект и собранный фильм.')
            return self.send_json(reveal_export(service.store, payload['project_id'], payload['export_id']))
        if path == '/api/setup/package/cancel' and method == 'POST':
            return self.send_json(service.portable.cancel())
        if path == '/api/setup/package' and method == 'POST':
            return self.send_json(service.portable.start(), 202)
        if path == '/api/setup/computer' and method == 'POST':
            return self.send_json(service.computer_check.start(), 202)
        if path == '/api/setup/auto' and method == 'POST':
            return self.send_json(service.discovery.auto())
        if path == '/api/setup/discover' and method == 'POST':
            if not isinstance(payload.get('path', ''), str):
                raise StudioError('Выберите папку MiniMax.')
            return self.send_json(service.discovery.scan(payload.get('path', '')))
        if path == '/api/setup/inspect' and method == 'POST':
            if not isinstance(payload.get('path', ''), str):
                raise StudioError('Выберите папку MiniMax.')
            return self.send_json(service.discovery.scan(payload.get('path', '')))
        if path == '/api/setup/connect' and method == 'POST':
            from .discovery import probe
            from .settings import validate_url
            try:
                base = validate_url(payload.get('base_url', ''), local_only=True, allow_lan=True)
            except StudioError as exc:
                if str(exc) == 'Движок Studio должен быть локальным.':
                    raise StudioError('Для удалённого API откройте «Облачные сервисы → Совместимый API». Здесь доступен локальный сервер или сервер в локальной сети.') from None
                raise
            model = payload.get('model')
            if not isinstance(model, str) or not model.strip() or len(model) > 200:
                raise StudioError('Укажите точное имя модели на сервере.')
            if payload.get('manual') is not True:
                if getattr(service, 'disable_writer_discovery', False):
                    raise StudioError('Поиск серверов отключён.', 409)
                result = probe(base)
                if not result or model not in [m['id'] for m in result['models']]:
                    raise StudioError('Сервер или модель больше не доступны. Повторите поиск.')
            patch = {'provider': 'local', 'base_url': base, 'model': model, 'api_style': 'chat'}
            if 'api_key' in payload:
                patch['api_key'] = payload['api_key']
            with service.store.lock:
                output = service.settings.local_writer.apply_options(patch,service)
            return self.send_json(output)
        if path == '/api/setup/browse' and method == 'POST':
            from .native_picker import choose_folder
            selected = choose_folder(purpose=payload.get('purpose', 'models'), initial_path=payload.get('initial_path'), root=service.store.root)
            return self.send_json({'path': selected, 'cancelled': not bool(selected)})
        if path.startswith("/api/chatgpt/") and method == "POST":
            action = path.rsplit("/", 1)[-1]
            bridge = service.settings.codex
            if action == "status":
                return self.send_json(bridge.account(refresh=True) if payload.get("refresh") is True else bridge.account())
            if action == "models":
                if payload.get("refresh") is True:
                    bridge.invalidate_models()
                return self.send_json(bridge.models())
            if action == "login":
                result = bridge.begin_login(payload.get("kind", "browser"))
                if result["kind"] == "browser":
                    try:
                        bridge.open_login_browser()
                        result["browser_requested"] = True
                    except StudioError as exc:
                        result["browser_error"] = str(exc)
                return self.send_json(result)
            if action == "open-browser":
                return self.send_json(bridge.open_login_browser())
            if action == "cancel-login":
                return self.send_json(bridge.cancel_login())
            if action == "logout":
                return self.send_json(bridge.logout())
            raise StudioError("Не найдено.", 404)
        if path == '/api/update/settings' and method == 'PUT':
            try: return self.send_json(service.auto_update.settings(payload))
            except ValueError as exc: raise StudioError(str(exc)) from exc
        if path == '/api/update/restart' and method == 'POST':
            if not self.headers.get('Origin'):
                raise StudioError('Запросите перезапуск из окна Studio.', 403)
            from .update_restart import request_restart
            return self.send_json(request_restart(self.server, payload.get('version')))
        if path == '/api/update/check' and method == 'POST':
            return self.send_json(service.auto_update.begin())
        if path == "/api/interface-language" and method == "PUT":
            from .interface_language import save_preference
            with service.store.lock:
                return self.send_json(save_preference(service.store.root, payload.get("language")))
        if path == "/api/settings" and method == "PUT":
            if 'renderer_url' in payload:
                payload['comfy_url'] = payload.pop('renderer_url')
            if any(k in payload for k in ('gpu_execution','h3_memory_mode','h3_encoder_device')):
                return self.send_json(service.engine.apply_gpu_settings(payload, service.jobs))
            with service.store.lock:
                output = service.settings.local_writer.apply_options(payload,service)
            output["renderer_url"] = output["comfy_url"]
            return self.send_json(output)
        if path == '/api/engine/unload' and method == 'POST':
            from .engine_command import start
            if payload.get('scope')=='configured':
                settings=service.settings.get()
                payload['scope']=('all' if settings['unload_writers'] else 'video') if settings['unload_video'] else ('writer' if settings['unload_writers'] else 'none')
            if payload.get('scope','all') not in ('all','video','writer','none'):
                raise StudioError('Выберите all, video или writer.')
            return self.send_json(start(service,payload,action='engine_unload'),202)
        if path == "/api/engine/stop" and method == "POST":
            from .engine_command import start
            return self.send_json(start(service,action='engine_stop'),202)
        if path == "/api/engine/start" and method == "POST":
            return self.send_json(service.engine.start(), 202)
        if path == "/api/projects" and method == "POST":
            pipeline=payload.pop('generation_pipeline',service.settings.get()['default_generation_pipeline'])
            if pipeline != 'standard':raise StudioError('Для новых видео доступен стандартный метод генерации.')
            if "duration" in payload:
                payload["scene_duration"] = payload.pop("duration")
            project = service.store.create(payload)
            return self.send_json(service.project(project["id"]), 201)
        match = re.fullmatch(r"/api/projects/([\w-]+)", path)
        if match and method == "PUT":
            payload.pop("generation_pipeline",None)
            if "duration" in payload:
                payload["scene_duration"] = payload.pop("duration")
            service.store.update(match[1], payload)
            return self.send_json(service.project(match[1]))
        if path == '/api/trash/empty' and method == 'POST':
            from .trash import empty
            return self.send_json(empty(service, payload))
        if path == '/api/trash/cancel-deferred' and method == 'POST':
            from .deferred_deletion import cancel
            return self.send_json(cancel(service, payload.get('id')))
        match = re.fullmatch(r'/api/projects/([\w-]+)/clone', path)
        if match and method == 'POST':
            from .project_clone import clone
            data = dict(payload)
            request_id = data.pop('request_id', None)
            if 'authorize' in data:
                raise StudioError('Разрешение на автономный фильм доступно через пульт.', 403)
            return self.send_json(clone(service, match[1], data, console=self.server.agent_console, request_id=request_id), 201)
        match = re.fullmatch(r'/api/projects/([\w-]+)/(trash|restore)', path)
        if match and method == 'POST':
            from .project_recovery_cleanup import set_trashed
            return self.send_json(set_trashed(service, match[1], payload.get('revision'), match[2] == 'trash'))
        match = re.fullmatch(r'/api/projects/([\w-]+)/continuous-video/branch', path)
        if match and method == 'POST':
            from .continuous_video import branch
            from .render_preview import validate
            validate(payload)
            if payload.get('preview') is True:
                raise StudioError('Превью непрерывного фильма пока недоступно. Можно запустить обычную генерацию.', 409)
            return self.send_json(branch(service, match[1], payload))
        match = re.fullmatch(r'/api/projects/([\w-]+)/continuous-video', path)
        if match and method == 'POST':
            from .continuous_video import start
            from .render_preview import validate
            validate(payload)
            if payload.get('preview') is True:
                raise StudioError('Превью непрерывного фильма пока недоступно. Можно запустить обычную генерацию.', 409)
            return self.send_json(start(service, match[1], payload), 202)
        match = re.fullmatch(r'/api/projects/([\w-]+)/auto-director', path)
        if match and method == 'POST':
            from .auto_director import start
            from .render_preview import validate
            validate(payload)
            if payload.get('preview') is True:
                raise StudioError('Превью автоматического фильма пока недоступно. Можно запустить обычную генерацию.', 409)
            return self.send_json(start(service, match[1], payload), 202)
        match = re.fullmatch(r"/api/projects/([\w-]+)/(plan|fresh-plan|approve-plan|export|extend)", path)
        if match and method == "POST":
            if match[2] == "extend":
                from .film_extension import extend
                from .render_preview import validate
                validate(payload)
                if payload.get('preview') is True:
                    raise StudioError('Превью продолжения фильма пока недоступно. Можно запустить обычную генерацию.', 409)
                return self.send_json(extend(service, match[1], payload), 202)
            if match[2] == "fresh-plan":
                return self.send_json(service.fresh_plan(match[1], payload), 202)
            if match[2] == "plan":
                return self.send_json(service.plan(match[1], payload), 202)
            if match[2] == "approve-plan":
                return self.send_json(service.approve(match[1], payload))
            return self.send_json(service.export(match[1], payload), 202)
        face_film = re.fullmatch(r'/api/projects/([\w-]+)/exports/([\w-]+)/refine-face', path)
        if face_film and method == 'POST':
            from .face_film import start
            return self.send_json(start(service, face_film[1], dict(payload, export_id=face_film[2])), 202)
        bookend = re.fullmatch(r'/api/projects/([\w-]+)/bookend-next',path)
        if bookend and method=='POST':
            from .bookends import next_project
            return self.send_json(next_project(service,bookend[1],payload))
        match = re.fullmatch(r"/api/projects/([\w-]+)/scenes/(\d+)/media", path)
        if match and method == "POST":
            service.store.remove_media(match[1], payload.get("revision"),
                                       scene_index=int(match[2]), slot=payload.get("slot"))
            return self.send_json(service.project(match[1]))
        match = re.fullmatch(r"/api/projects/([\w-]+)/(?:refs|references)/remove", path)
        if match and method == "POST":
            service.store.remove_media(match[1], payload.get("revision"), asset_id=payload.get("asset_id"))
            return self.send_json(service.project(match[1]))
        long_motion = re.fullmatch(r'/api/projects/([\w-]+)/long-motion', path)
        if long_motion and method == 'POST':
            from .long_motion_worker import start
            from .render_preview import validate
            validate(payload)
            if payload.get('preview') is True:
                raise StudioError('Превью длинного движения пока недоступно. Можно запустить обычную генерацию.', 409)
            return self.send_json(start(service, long_motion[1], payload), 202)
        quick = re.fullmatch(r'/api/projects/([\w-]+)/scenes/(\d+)/(rerender|reroll|confirm-prompt)', path)
        if quick and method == 'POST':
            from .quick_render import dispatch
            from .render_preview import validate
            validate(payload)
            return self.send_json(dispatch(self.server.agent_console,
                {'rerender': 'render', 'reroll': 'reroll', 'confirm-prompt': 'confirm_prompt'}[quick[3]],
                quick[1], dict(payload, scene_index=int(quick[2]), **({'retake': True} if quick[3] in ('rerender', 'reroll') else {}))), 200 if quick[3] == 'confirm-prompt' else 202)
        match = re.fullmatch(r"/api/projects/([\w-]+)/scenes/(\d+)/(render|accept|rewrite|edit-take|refine-face|upscale|review|prepare-prompt)", path)
        if match and method == "POST":
            if match[3] == "render":
                return self.send_json(service.render(match[1], int(match[2]), payload), 202)
            if match[3] == "prepare-prompt":
                options = {'auto_render':True} if payload.get('auto_render') is True else {}
                return self.send_json(service.prepare_prompt(match[1], int(match[2]), payload, **options), 202)
            if match[3] == "rewrite":
                return self.send_json(service.rewrite(match[1], int(match[2]), payload), 202)
            if match[3] == 'refine-face':
                return self.send_json(service.refine_face(match[1], int(match[2]), payload), 202)
            if match[3] == 'upscale':
                from .take_upscale import start
                return self.send_json(start(service, match[1], int(match[2]), payload), 202)
            if match[3] == 'edit-take':
                return self.send_json(service.edit_take(match[1], int(match[2]), payload), 202)
            if match[3] == "review":
                return self.send_json(service.review(match[1], int(match[2]), payload), 202)
            return self.send_json(service.accept(match[1], int(match[2]), payload))
        match = re.fullmatch(r"/api/jobs/([\w-]+)/cancel", path)
        preview = re.fullmatch(r'/api/jobs/([\w-]+)/preview', path)
        if preview and method == 'POST':
            from .render_preview import decide, revise
            if payload.get('action') == 'keepalive':
                from .preview_presence import keepalive
                return self.send_json(keepalive(service, preview[1]))
            if payload.get('action') == 'revise':
                return self.send_json(revise(service, preview[1], payload), 202)
            return self.send_json(decide(service, preview[1], payload.get('action'), confirm_stale=payload.get('confirm_stale') is True))
        if match and method == "POST":
            return self.send_json(service.cancel(match[1]))
        match = re.fullmatch(r"/api/jobs/([\w-]+)/reconnect", path)
        if match and method == "POST":
            return self.send_json(service.reconnect(match[1]), 202)
        match = re.fullmatch(r"/api/jobs/([\w-]+)/force-stop", path)
        if match and method == "POST":
            return self.send_json(service.force_stop(match[1],payload))
        match = re.fullmatch(r"/api/jobs/([\w-]+)/save-output", path)
        if match and method == "POST":
            from .output_jobs import retry
            return self.send_json(retry(service, match[1]), 202)
        raise StudioError("Не найдено.", 404)

    def upload(self):
        if self.headers.get_content_type() != "multipart/form-data":
            raise StudioError("Ожидается файл.", 415)
        if not self.headers.get("Origin"):
            raise StudioError("Для загрузки нужен запрос из приложения.", 403)
        import tempfile
        from .multipart_upload import parse
        folder = self.service.store.root / 'runtime/tmp'
        folder.mkdir(parents=True, exist_ok=True)
        self.close_connection = True
        with tempfile.TemporaryDirectory(prefix='multipart-', dir=folder) as staging:
            parts = parse(self.rfile, self.body_length(None), self.headers['Content-Type'], staging)
            asset = self.upload_parts(parts)
        return self.send_json(asset, 201)

    def upload_parts(self, parts):
        fields = {k: v.decode('utf-8') for k, (_, v) in parts.items() if k not in ('file', 'original_file')}
        filename, file_data = parts.get('file', ('reference', None))
        original_name, original_data = parts.get('original_file', (None, None))
        if fields.get('input_id'):
            from .input_library import InputAsset
            file_data = InputAsset(self.service.store, fields['input_id'])
            filename = file_data.row['name']
        if fields.get('original_input_id'):
            from .input_library import InputAsset
            original = InputAsset(self.service.store, fields['original_input_id'])
            original_name, original_data = original.row['name'], original
        # Only videos with an explicit selection take the disk-backed path.
        # Image transforms still consume bounded image buffers.
        if isinstance(file_data, Path) and 'video_edit' not in fields:
            if fields.get('purpose') == 'source_video':
                # The source for intro/outro is copied from the staged file and
                # is not limited to the 256 MiB reference/image budget.
                pass
            elif file_data.stat().st_size > MAX_UPLOAD_BYTES:
                raise StudioError('Для большого видео сначала выберите участок в окне видеореференса.', 413)
            else:
                file_data = file_data.read_bytes()
        if isinstance(original_data, Path):
            if original_data.stat().st_size > MAX_UPLOAD_BYTES:
                raise StudioError('Исходник изображения слишком большой.', 413)
            original_data = original_data.read_bytes()
        if not re.fullmatch(r"[0-9]+", fields.get("revision", "")):
            raise StudioError("Для загрузки нужна актуальная revision проекта.", 409)
        scene_index = fields.get("scene_index")
        if scene_index is not None:
            if not re.fullmatch(r"[0-9]+", scene_index):
                raise StudioError("Некорректный индекс сцены.")
            scene_index = int(scene_index)
        extra = {}
        if 'frame_fit' in fields:
            extra['frame_fit'] = fields['frame_fit']
        if 'crop' in fields or original_data is not None or 'replace_asset_id' in fields:
            if self.service.store.get(fields.get('project_id', '')).get('workspace') == 'clip_edit':
                raise StudioError('Фотографии для правки загружаются без обрезки и замены кадра.', 415)
            try:
                crop = json.loads(fields['crop'])
            except (KeyError, ValueError) as exc:
                raise StudioError('Некорректная рамка обрезки.') from exc
            extra = dict(original_content=original_data, original_name=original_name,
                         crop=crop, replace_asset_id=fields.get('replace_asset_id'))
        if 'video_edit' in fields:
            try: extra['video_edit'] = json.loads(fields['video_edit'])
            except ValueError: raise StudioError('Некорректные параметры видео.')
        scoped_scene_id = fields.get('reference_scene_id') or None
        if scoped_scene_id is not None and fields.get('purpose') != 'reference':
            raise StudioError('Область сцены доступна только для референса.')
        asset = upload_asset(self.service.store, fields.get("project_id", ""), int(fields["revision"]),
                             file_data, filename, fields.get("purpose"), scene_index, upload_id=fields.get("upload_id"), description=fields.get("description"), reference_scene_id=scoped_scene_id, **extra)
        return asset

    def media(self, relative):
        if not re.fullmatch(r"[\w-]+/(?:takes/[\w-]+/(?:video\.mp4|full-video\.mp4|composite\.mp4|review\.mp4|audio\.wav)|exports/[\w-]+\.mp4|analyses/[\w-]+\.json|assets/[\w-]+\.(?:png|jpg|jpeg|webp|mp4|mov|mkv|webm|avi|m4v|wav|mp3|flac|m4a|ogg))", relative):
            raise StudioError("Медиа не найдено.", 404)
        pid,relative=relative.split('/',1)
        if relative.startswith('assets/') and not Path(relative).stem.endswith('-preview'):
            from .storage import read_json
            from .media_inputs import asset_path
            meta = read_json(self.service.store.project_dir(pid) / 'assets' / (Path(relative).stem + '.json'))
            if meta and meta.get('filename') == Path(relative).name:
                return self.file(asset_path(self.service.store, pid, meta), media=True)
        return self.file(contained(self.service.store.project_dir(pid), relative), media=True)

    def file(self, path, media=False):
        if not path.is_file():
            raise StudioError("Файл ещё не готов или отсутствует.", 404)
        metadata = path.stat()
        payload = None
        if not media and path.suffix == '.html':
            from .frontend_page import render_page
            payload = render_page(path)
        size = len(payload) if payload is not None else metadata.st_size
        # Only build-versioned first-party JS/CSS can be reused without a request.
        # Unversioned, outdated URLs and non-frontend/user files keep revalidation.
        asset = not media and path.suffix in {'.js', '.css', '.woff2', '.svg', '.png', '.ico'}
        query = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
        frontend = (self.service.store.root / 'frontend').resolve()
        versioned = (asset and path.suffix in {'.js', '.css'} and
                     path.resolve().is_relative_to(frontend) and query == {'v': [str(metadata.st_mtime_ns)]})
        cache_control = 'private, max-age=31536000, immutable' if versioned else 'private, max-age=0, must-revalidate'
        etag = f'"{metadata.st_mtime_ns:x}-{metadata.st_size:x}"' if asset else None
        if etag and self.headers.get('If-None-Match') == etag:
            self.send_response(304)
            self.send_header('ETag', etag)
            self.send_header('Cache-Control', cache_control)
            self.end_headers()
            return
        start, end, status = 0, size - 1, 200
        range_header = self.headers.get("Range") if media else None
        if range_header:
            match = re.fullmatch(r"bytes=(\d*)-(\d*)", range_header)
            if not match or not any(match.groups()):
                return self.range_error(size)
            if match[1]:
                start = int(match[1])
                end = min(int(match[2]), size - 1) if match[2] else size - 1
            else:
                length = int(match[2])
                if length <= 0:
                    return self.range_error(size)
                start = max(0, size - length)
            if start > end or start >= size:
                return self.range_error(size)
            status = 206
        self.send_response(status)
        self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(max(0, end - start + 1)))
        self.send_header("X-Content-Type-Options", "nosniff")
        mutable_review = media and path.name == "review.mp4"
        self.send_header("Cache-Control", cache_control if asset else ("no-store" if not media or mutable_review else "private, max-age=3600"))
        if etag:
            self.send_header('ETag', etag)
        if media:
            self.send_header("Accept-Ranges", "bytes")
        else:
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        if payload is not None:
            self.wfile.write(payload)
            return
        with path.open("rb") as handle:
            handle.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = handle.read(min(256 * 1024, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    def range_error(self, size):
        self.send_response(416)
        self.send_header("Content-Range", f"bytes */{size}")
        self.send_header("Content-Length", "0")
        self.end_headers()
