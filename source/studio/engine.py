from __future__ import annotations

import os
import copy
import math
import ctypes
import hashlib
import json
import socket
import subprocess
import sys
import time
import threading
from pathlib import Path
from urllib.parse import urlsplit

from .llm import request_json
from .storage import StudioError, atomic_json, legal_frames, read_json
from .render_spec import make_render_spec


def _windows_loopback_port_free(url):
    """Best-effort instantaneous observation, never a reservation."""
    if os.name != 'nt' or not hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
        return False
    try:
        parsed = urlsplit(url)
        if parsed.scheme != 'http' or parsed.hostname != '127.0.0.1':
            return False
        port = parsed.port or 80
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            probe.bind(('127.0.0.1', port))
        return True
    except (OSError, ValueError, TypeError):
        return False


def _engine_python_flags(root, python, environment):
    # Embedded Python may ignore PYTHONPYCACHEPREFIX from the environment.
    # Give it an explicit, disposable local cache. External interpreters keep
    # their existing no-write policy. CPython checks source freshness on import.
    runtime = python.parent
    bundled = runtime == (root / 'MiniMaxRuntime/python_embeded').resolve()
    compatible = (runtime.parent == (root / 'runtime/compat').resolve()
                  and runtime.name.startswith('cu128-'))
    if python.name.lower() != 'python.exe' or not (bundled or compatible):
        return ['-B']
    environment.pop('PYTHONDONTWRITEBYTECODE', None)
    cache = Path(environment['PYTHONPYCACHEPREFIX']) / 'engine'
    return ['-X', 'pycache_prefix=' + str(cache)]


def local_environment(root):
    root = Path(root)
    cache_root = root
    if os.name == "nt":
        # Existing 8.3 alias points into the SAME project directory. This avoids
        # Triton's native getenv treating Windows ANSI path bytes as UTF-8.
        short = ctypes.create_unicode_buffer(32768)
        if ctypes.windll.kernel32.GetShortPathNameW(str(root), short, len(short)) and short.value.isascii():
            cache_root = Path(short.value)
    env = os.environ.copy()
    for name, folder in {"TEMP": "tmp", "TMP": "tmp", "PYTHONPYCACHEPREFIX": "pycache", "TRITON_CACHE_DIR": "triton",
                         "TORCHINDUCTOR_CACHE_DIR": "inductor", "TORCH_HOME": "torch", "HF_HOME": "huggingface",
                         "CUDA_CACHE_PATH": "cuda", "XDG_CACHE_HOME": "cache", "PIP_CACHE_DIR": "pip"}.items():
        target = cache_root / "runtime" / folder
        target.mkdir(parents=True, exist_ok=True)
        env[name] = str(target)
    env.update(HF_HUB_DISABLE_TELEMETRY="1", DO_NOT_TRACK="1", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", PYTHONDONTWRITEBYTECODE="1")
    env["PATH"] = str(root / "runtime" / "bin") + os.pathsep + env.get("PATH", "")
    return env


class Engine:
    def __init__(self, store, settings):
        self.store, self.settings = store, settings
        self.process = None
        self.started_at = 0
        self._status = None
        self._status_at = 0
        self._status_key = None
        self._status_lock = threading.RLock()
        self.startup_error = None
        # A small snapshot lets setup follow the same engine as generation,
        # without opening a second socket on every download progress tick.
        self.launch_state = {'status': 'idle', 'message': ''}
        from .cuda_recovery import Compatibility
        self.compat = Compatibility(self)
        self.switching = False
        self.stopping_pid = None

    def call(self, path, body=None, timeout=10, *, base_url=None):
        if path == '/prompt':
            from .h3_terms import is_h3_graph, require
            if is_h3_graph(body):
                require(self.store.root)
        url = base_url or self.settings.get()["comfy_url"]
        if body is None and path in ("/object_info/StudioSaveTake", "/system_stats"):
            # Windows retries a refused localhost connection for about two seconds.
            # Only the launching thread may probe during startup. Never bind while
            # our child is coming up. Occupied or uncertain ports still need HTTP.
            pending = getattr(self, 'start_pending', None)
            if (self.process is None and not self.stopping_pid
                    and (pending is None or pending[1] is threading.current_thread())
                    and _windows_loopback_port_free(url)):
                raise StudioError("Локальный порт движка свободен.", 502)
        return request_json(url + path, body, timeout=timeout)

    def status(self, fresh=False):
        preparation = self.compat.state
        if preparation is not None:
            return dict(preparation, owned=False, url=self.settings.get()['comfy_url'])
        # Concurrent UI heartbeats share one observation; explicit actions can
        # still request a fresh check after any in-flight request completes.
        with self._status_lock:
            return self._status_query(fresh)

    def _status_query(self, fresh=False):
        settings = self.settings.get()
        process = self.process
        key = (settings.get('comfy_url'), settings.get('comfy_path'), settings.get('h3_memory_mode'),
               json.dumps(settings.get('gpu_execution'), sort_keys=True), bool(self.switching), self.stopping_pid,
               getattr(process, 'pid', None), process.poll() if process else None)
        age = time.monotonic() - self._status_at
        if not fresh and self._status and self._status_key == key and age < 2:
            cached=copy.deepcopy(self._status)
            cached.update(cached=True, cache_age_seconds=round(age, 3))
            if cached.get('actual_engine'):
                actual=cached['actual_engine']
                actual['verified_at_observation']=bool(actual.get('live') and actual.get('verified'))
                actual.update(live=False,verified=False,reason='Кэшированный статус; обновите для подтверждения.')
            return cached
        result = {"status": "offline", "url": self.settings.get()["comfy_url"], "owned": False, "message": "Движок Studio не запущен"}
        try:
            info = self.call("/object_info/StudioSaveTake", timeout=2)
            if "StudioSaveTake" in info:
                identity = self.call('/studio/identity', timeout=2)
                expected = hashlib.sha256(str(self.store.root).lower().encode('utf-8')).hexdigest()
                if identity.get('root_hash') != expected:
                    result.update(status='foreign', message='На этом адресе работает другая Studio. При запуске генерации будет выбран свободный адрес.')
                else:
                    result.update(status="ready", owned=True, message="MiniMax Studio: движок готов")
                    result['execution_profile'] = identity.get('execution_profile')
                    from .engine_identity import actual_engine
                    result['actual_engine'] = actual_engine(identity, result['url'])
                    result['selected_gpu'] = self.settings.get().get('gpu_execution')
                    result['cached'] = False
                    result['memory_mode']=identity.get('memory_mode')
                    result['vram_state']=identity.get('vram_state')
                    result['smart_memory_disabled']=identity.get('smart_memory_disabled')
                    result['dynamic_vram']=identity.get('dynamic_vram', False)
                    if identity.get('memory_mode')=='lowvram':
                        result['message']='MiniMax готов · Low VRAM · экономия памяти'
                    actual = identity.get('models_path')
                    wanted = (self.store.root/self.settings.get()['comfy_path']/'models').resolve()
                    from .h3_models import memory_mode
                    actual_memory = identity.get('memory_mode', 'lowvram')
                    if actual_memory == 'auto':
                        actual_memory = 'lowvram'  # Legacy Studio always used aggressive offload.
                    if actual and Path(actual).resolve() != wanted:
                        result.update(status='configuration_changed', configuration_reason='models_path', message='Выбрана другая папка моделей. Остановите MiniMax этой Studio и запустите его снова.')
                    elif not (identity.get('dynamic_vram') and self.settings.get().get('h3_memory_mode', 'auto') == 'auto') and actual_memory != memory_mode(self.settings.get(), device=next((g for g in (identity.get('execution_profile') or {}).get('devices',[]) if g.get('uuid') == (identity.get('execution_profile') or {}).get('primary_uuid')),None)):
                        result.update(status='configuration_changed', configuration_reason='memory_mode', message='Режим памяти изменён. Примените настройки моделей для перезапуска движка.')
                    elif self.settings.get().get('gpu_execution'):
                        from .gpu_policy import resolve
                        try:planned = resolve(self.settings.get())
                        except StudioError as exc:
                            result.update(status='configuration_changed',configuration_reason='gpu_selection',message=str(exc))
                            planned=None
                        effective = identity.get('execution_profile') or {}
                        if planned and (effective.get('policy_sha256') != planned['policy_sha256'] or effective.get('visible_uuids') != planned['visible_uuids']):
                            result.update(status='configuration_changed',configuration_reason='gpu_selection',message='Выбор GPU изменён или не подтверждён движком. Примените выбор видеокарт заново.')
                    if identity.get('pid') == self.stopping_pid:
                        result.update(status='stopping', message='Дождитесь завершения процесса MiniMax.')
            else:
                result.update(status="error", message="Это обычный ComfyUI без Studio Bridge. Запустите движок студии.")
        except StudioError as exc:
            # Preserve timeout evidence for deletion safety; an unreachable
            # identity endpoint alone does not establish that the process died.
            result['transport_error_status'] = exc.status
            if self.stopping_pid and self.process and self.process.poll() is None:
                result.update(status='stopping', owned=True, message='Дождитесь завершения процесса MiniMax.')
            elif self.stopping_pid:
                if self.process and self.process.pid == self.stopping_pid:
                    self.process = None
                self.stopping_pid = None
            elif self.startup_error:
                result.update(status="error", message=self.startup_error)
            elif self.process and (self.process.poll() is None or getattr(self.process, '_reading_output', False)):
                result.update(status="starting", owned=True, message="Запускается отдельный движок MiniMax…")
            elif self.process:
                diagnostic = getattr(self.process, '_startup_diagnostic', None)
                result.update(status="error", message="Движок завершился. Подробности в runtime/logs/engine.log")
                if diagnostic:
                    result.update(message=diagnostic['message'], diagnostic=diagnostic)
        if self.switching and result['status'] not in ('ready', 'error', 'configuration_changed'):
            result.update(status='starting', owned=True, elapsed_seconds=round(time.time()-getattr(self,'switch_started_at',time.time())),
                          message='Запускается выбранный GPU; заявки сохраняются в очереди.')
        actual=result.get('actual_engine') or {}
        if actual.get('live') and actual.get('verified'):
            result['device_name']=actual['primary']['name']
            if result['status']=='ready':
                from .engine_identity import ready_message
                result['message']=ready_message(result)
        if process is self.process or self.process is None:
            state = result['status']
            if state == 'ready':
                self.launch_state = dict(status='ready', message=result['message'])
            elif state in ('error', 'configuration_changed') and not getattr(self, 'start_pending', None):
                self.launch_state = dict(status='error', message=result['message'], diagnostic=result.get('diagnostic'))
            elif state == 'stopping' or (state == 'offline' and self.launch_state['status'] == 'ready'):
                self.launch_state = dict(status='stopped', message='')
        self._status, self._status_at, self._status_key = result, time.monotonic(), key
        return dict(result)

    def start(self, *, allow_switch=False, switch_serial=None, cancelled=None):
        if not (self.process and self.process.poll() is None):
            deferred = self.compat.begin(dict(allow_switch=allow_switch, switch_serial=switch_serial, cancelled=cancelled))
            if deferred is not None:
                return deferred
        # Reserve a single startup without holding the store lock over I/O.
        requested_serial = getattr(self, 'switch_serial', 0) if switch_serial is None else switch_serial
        with self.store.lock:
            serial = getattr(self, 'switch_serial', 0)
            if cancelled and cancelled():
                return {'status':'cancelled', 'message':'Запуск отменён.'}
            if requested_serial != serial:
                return {'status':'cancelled', 'message':'Переключение отменено.'}
            if self.switching and not allow_switch:
                return {'status':'starting', 'owned':True, 'message':'Запускается выбранный GPU.'}
            previous = getattr(self, 'start_pending', None)
            if previous is not None and previous[0] == serial:
                return {'status':'starting', 'owned':True, 'message':'Запуск движка ещё выполняется.'}
            token = (serial, threading.current_thread())
            self.start_pending = token
        self.launch_state = dict(status='starting', message='Запускается движок Studio…')
        try:
            result = self._start_reserved(serial, allow_switch, cancelled, token)
            if result['status'] == 'cancelled' and self.start_pending is token:
                self.launch_state = dict(status='stopped', message='')
            return result
        except Exception as exc:
            if self.start_pending is token:
                self.launch_state = dict(status='error', message=str(exc))
            raise
        finally:
            with self.store.lock:
                if self.start_pending is token:
                    self.start_pending = None
            service = getattr(self, 'service', None)
            if service:
                service.events.publish({'id':'engine','status':'startup_finished'})

    def _start_reserved(self, serial, allow_switch, cancelled, token):
        self.startup_error = None
        status = self.status(True)
        if status["status"] in ("ready", "starting") and not allow_switch:
            return status
        if status['status'] == 'stopping':
            raise StudioError('Предыдущий процесс MiniMax ещё останавливается.',409)
        settings = self.settings.get()
        writer=getattr(self.settings,'local_writer',None)
        if writer and writer.process is not None:writer.unload_unless_kept()
        if status.get('status') == 'configuration_changed' and not allow_switch:
            raise StudioError(status['message'], 409)
        parsed = urlsplit(settings['comfy_url'])
        if parsed.hostname != '127.0.0.1' or parsed.scheme != 'http':
            raise StudioError('Автозапуск использует локальный адрес 127.0.0.1.')
        port = parsed.port or 8189
        # Never start over another process, even when its node schema differs.
        try:
            self.call("/system_stats", timeout=2)
        except StudioError:
            pass
        else:
            # A separate installation may already own the normal port.
            with socket.socket() as probe:
                probe.bind(('127.0.0.1',0))
                port=probe.getsockname()[1]
            with self.store.lock:
                if self.start_pending is not token or serial != getattr(self, 'switch_serial', 0):
                    return {'status':'cancelled', 'message':'Запуск отменён.'}
                self.settings.update({'comfy_url':f'http://127.0.0.1:{port}'})
                settings = self.settings.get()
        root = self.store.root
        comfy = (root / settings["comfy_path"]).resolve()
        python = (root / settings["python_path"]).resolve()
        if not (comfy / "main.py").is_file() or not python.is_file():
            raise StudioError("MiniMax не найден. Откройте «Мастер настройки» и выберите найденную папку ComfyUI или укажите её кнопкой «Выбрать папку».")
        for path in ("input", "output", "temp", "user"):
            (root / "engine" / path).mkdir(parents=True, exist_ok=True)
        (root / "engine" / "models" / "loras").mkdir(parents=True, exist_ok=True)
        extra_models = root / "engine" / "extra_model_paths.yaml"
        from .model_sources import engine_config
        extra_models.write_text(json.dumps(engine_config(root, comfy), ensure_ascii=False), encoding='utf-8')
        logs = root / "runtime" / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        arguments = [str(python), "-s", str(root / "engine_bootstrap.py"), str(comfy),
                     "--windows-standalone-build", "--disable-pinned-memory", "--enable-triton-backend", "--use-sage-attention",
                     "--listen", "127.0.0.1", "--port", str(port), "--disable-auto-launch", "--disable-api-nodes",
                     "--base-directory", str(root / "engine"), "--models-directory", str(comfy / "models"),
                     "--extra-model-paths-config", str(extra_models),
                     "--input-directory", str(root / "engine" / "input"), "--output-directory", str(root / "engine" / "output"),
                     "--temp-directory", str(root / "engine" / "temp"), "--user-directory", str(root / "engine" / "user"),
                     "--database-url", "sqlite:///" + (root / "engine" / "user" / "comfyui.db").as_posix(),
                     "--disable-all-custom-nodes", "--whitelist-custom-nodes", "studio_bridge", "studio_refmods", "H3SLA", "H3FaceRefine", "H3-Optimizations", "H3-Latent-Upscaler"]
        cli = comfy / 'comfy/cli_args.py'
        # File-backed dynamic weights avoid the legacy CPU copies. Do not
        # blanket-disable this on Windows based on the September IO issue.
        dynamic_vram = cli.is_file() and '--enable-dynamic-vram' in cli.read_text(encoding='utf-8')
        if dynamic_vram:
            arguments.append('--enable-dynamic-vram')
        from .h3_models import memory_mode
        selected_memory = memory_mode(settings)
        if selected_memory == 'lowvram':
            arguments.extend(['--reserve-vram','2'])
            if not dynamic_vram:
                arguments.append('--lowvram')
        from .gpu_policy import resolve, environment as gpu_environment
        plan = resolve(settings)
        environment = gpu_environment(local_environment(root), plan)
        arguments[1:1] = _engine_python_flags(root, python, environment)
        environment['STUDIO_ENGINE_INSTANCE'] = __import__('uuid').uuid4().hex
        environment['PYTHONUTF8'] = '1'
        environment['PYTHONIOENCODING'] = 'utf-8'
        environment['PYTHONUNBUFFERED'] = '1'
        environment['STUDIO_H3_MEMORY_MODE'] = selected_memory
        from .cuda_check import configure_attention
        configure_attention(root, python, arguments, environment)
        with self.store.lock:
            if self.start_pending is not token or serial != getattr(self, 'switch_serial', 0) or cancelled and cancelled():
                return {'status':'cancelled', 'message':'Запуск отменён выгрузкой или новым переключением.'}
        process = subprocess.Popen(arguments, cwd=root / "engine", env=environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        with self.store.lock:
            is_cancelled = self.start_pending is not token or serial != getattr(self, 'switch_serial', 0) or bool(cancelled and cancelled())
            if not is_cancelled:
                process._reading_output = True
                process._studio_launch = dict(allow_switch=allow_switch, switch_serial=serial, cancelled=cancelled)
                self.launch_state = dict(status='starting', message='Запускается движок Studio…')
                self.process = process
                self.started_at = time.time()
                atomic_json(root / "runtime" / "engine-process.json", {"pid": process.pid, "started_at": self.started_at, "url": settings["comfy_url"]})
                self._status = None
            else:
                if not hasattr(self, 'orphan_processes'):self.orphan_processes = []
                self.orphan_processes.append(process)
        if is_cancelled:
            process.terminate()
            try:process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill();process.wait(timeout=5)
            with self.store.lock:
                if process in self.orphan_processes:self.orphan_processes.remove(process)
            return {'status':'cancelled', 'message':'Запуск отменён выгрузкой или новым переключением.'}
        __import__('threading').Thread(target=self.watch_process,args=(process,logs/'engine.log'),daemon=True,name='studio-engine-output').start()
        return {"status": "starting", "owned": True, "message": "Запускается движок Studio. Обычный ComfyUI не затронут."}


    def watch_process(self, process, log_path):
        # Keep only this child's startup markers and a bounded tail. A previous
        # crash in the append-only log must never diagnose a later process.
        markers, tail = {}, bytearray()
        log = None
        try:
            log = log_path.open('ab', buffering=0)
        except OSError:
            pass
        try:
            for line in process.stdout:
                if log:
                    try:
                        log.write(line)
                    except OSError:
                        log.close()
                        log = None
                tail.extend(line[-65536:])
                del tail[:-65536]
                if line.startswith((b'STUDIO_CUDA=', b'STUDIO_CUDA_BEGIN=')):
                    markers[line.partition(b'=')[0]] = line[:16384]
                if b'To see the GUI go to:' in line and self.process is process:
                    self._status = None
                    state = self.status(True)
                    event = {'id':'engine', 'status':state.get('status','starting')}
                    if state.get('status') == 'ready':
                        from .engine_identity import ready_message, recorded_engine
                        event['engine_ready'] = {'actual_engine':recorded_engine(state.get('actual_engine')),
                                                 'selected_gpu':state.get('selected_gpu'), 'message':ready_message(state)}
                    self.service.events.publish(event)
                    process._studio_launch = None
                    markers.clear()
                    tail.clear()
        finally:
            if log:
                log.close()
            code = process.wait()
            diagnostic = None
            try:
                if self.process is process and self.stopping_pid != process.pid and code:
                    from .cuda_check import failure_from_output
                    output = b'\n'.join([*markers.values(), bytes(tail)]).decode('utf-8', 'replace')
                    diagnostic = failure_from_output(output, code)
            except Exception:
                # Diagnostics must never strand the launch in the starting state.
                diagnostic = None
            with self._status_lock:
                process._startup_diagnostic = diagnostic
                process._reading_output = False
                if self.process is process:
                    self._status = None
                    if self.stopping_pid == process.pid:
                        self.launch_state = dict(status='stopped', message='')
                    else:
                        message = (diagnostic or {}).get('message') or 'Движок завершился. Подробности в runtime/logs/engine.log'
                        self.launch_state = dict(status='error', message=message, diagnostic=diagnostic)
            self.compat.after_exit(process, diagnostic)
            self.service.events.publish({'id':'engine','status':'exited'})

    def stop(self, *, allow_switch=False):
        with self.store.lock:
            if self.switching and not allow_switch:
                raise StudioError('Дождитесь переключения видеокарт.',409)
            identity = self.call('/studio/identity', timeout=3)
            expected = hashlib.sha256(str(self.store.root).lower().encode('utf-8')).hexdigest()
            if identity.get('root_hash') != expected:
                raise StudioError('Этот движок принадлежит другой Studio. Он не будет остановлен.', 409)
            queue = self.call('/queue', timeout=3)
            if queue.get('queue_running') or queue.get('queue_pending'):
                raise StudioError('Сначала завершите или отмените задание MiniMax.', 409)
            pid = identity.get('pid')
            if type(pid) is not int or pid <= 0 or pid == os.getpid():
                raise StudioError('Не удалось подтвердить процесс MiniMax.', 409)
            import signal
            os.kill(pid, signal.SIGTERM)
            self.stopping_pid = pid
            self._status = None
            return {'status':'stopping','message':'Остановка запрошена. Дождитесь отключения MiniMax.'}

    def stop_job_process(self, prompt_id):
        """Explicit emergency stop, only our live child and its sole prompt."""
        with self.store.lock:
            process = self.process
            serial = getattr(self, 'switch_serial', 0)
        if not process or process.poll() is not None:
            raise StudioError('Нет работающего дочернего движка этой Studio для аварийной остановки.',409)
        try:
            identity=self.call('/studio/identity',timeout=2)
            expected=hashlib.sha256(str(self.store.root).lower().encode()).hexdigest()
            queue=self.call('/queue',timeout=2) if identity.get('root_hash')==expected and identity.get('pid')==process.pid else {}
        except StudioError:
            identity=queue=None
        if identity is not None:
            expected=hashlib.sha256(str(self.store.root).lower().encode()).hexdigest()
            if identity.get('root_hash')!=expected or identity.get('pid')!=process.pid:
                raise StudioError('Подключён другой движок; его процесс не остановлен.',409)
            prompts=[row[1] for row in queue.get('queue_running',[])+queue.get('queue_pending',[])]
            if not prompts or any(value!=prompt_id for value in prompts):
                raise StudioError('В движке нет этого задания или выполняется чужое. Готовые файлы сохранены.',409)
        with self.store.lock:
            if self.process is not process or serial != getattr(self, 'switch_serial', 0):
                raise StudioError('Движок уже изменился во время остановки.',409)
        if os.name == 'nt':
            subprocess.run(['taskkill','/PID',str(process.pid),'/T','/F'],capture_output=True,
                           timeout=10,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        else:
            process.kill()
        try:process.wait(timeout=5)
        except subprocess.TimeoutExpired as exc:
            raise StudioError('Сигнал завершения отправлен, но выход процесса ещё не подтверждён.',409) from exc
        with self.store.lock:
            if self.process is process:
                self.process = None; self.stopping_pid = None; self._status = None
        return {'pid':process.pid,'exit_code':process.returncode,'stopped':True}

    def idle_identity(self):
        identity = self.call('/studio/identity', timeout=3)
        expected = hashlib.sha256(str(self.store.root).lower().encode('utf-8')).hexdigest()
        if identity.get('root_hash') != expected:
            raise StudioError('Этот движок принадлежит другой Studio. Его память и процессы не изменены.', 409)
        queue = self.call('/queue', timeout=3)
        if queue.get('queue_running') or queue.get('queue_pending'):
            raise StudioError('Движок занят. Дождитесь завершения генерации.', 409)
        return identity

    def restart(self):
        """Restart only the verified idle renderer, leaving the Studio server alive."""
        with self.store.lock:
            identity = self.idle_identity()
            previous_process = self.process
            self.stop(allow_switch=True) if self.switching else self.stop()
            if previous_process and previous_process.pid == int(identity['pid']):
                try:
                    previous_process.wait(timeout=15)
                except subprocess.TimeoutExpired as exc:
                    raise StudioError('Движок ещё останавливается. Новый процесс не запущен.', 409) from exc
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                try:
                    current = self.call('/studio/identity', timeout=1)
                except StudioError:
                    self.stopping_pid = None
                    self._status = None
                    return self.start(allow_switch=True) if self.switching else self.start()
                if current.get('pid') != identity.get('pid'):
                    raise StudioError('На адресе появился другой процесс. Автоматический перезапуск остановлен.', 409)
                time.sleep(.25)
            raise StudioError('Остановка движка пока не подтверждена. Повторите применение настроек.', 409)

    def unload_models(self):
        with self.store.lock:
            if self.switching:
                raise StudioError('Дождитесь переключения видеокарт.',409)
            self.idle_identity()
            # Confirm that this renderer can report completion before requesting any change.
            capability = self.call('/studio/memory', timeout=3)
            if capability.get('cache_release') != 'drop-before-offload-v1':
                raise StudioError('Перезапустите Studio, чтобы включить безопасное освобождение памяти.',409)
            # Drop graph/model references first. unload_all_models would first
            # copy GPU weights into already-full host RAM before resetting the
            # cache, causing paging or a host OOM. Comfy GC releases dead models.
            self.call('/studio/free', {}, timeout=3)
            deadline = time.monotonic() + 12
            while time.monotonic() < deadline:
                time.sleep(.25)
                memory = self.call('/studio/memory', timeout=3)
                if (not memory.get('pending') and memory.get('model_refs') == 0 and memory.get('gpu_loaded_bytes') == 0
                        and memory.get('cpu_loaded_bytes') == 0):
                    return {'status': 'unloaded', 'message': 'Отслеживаемые модели выгружены. Следующая генерация загрузит их снова.'}
            return {'status': 'unloading', 'message': 'Выгрузка запрошена, но освобождение памяти ещё не подтверждено.'}

    def preflight(self):
        if self.switching:
            raise StudioError('Дождитесь переключения видеокарт.',409)
        state = self.status(True)
        if state["status"] != "ready":
            raise StudioError("Движок ещё не готов. Вызовите studio_do(action=engine_start) или render/reroll для автоматического запуска.",
                              409, code='engine_not_ready', renderer=state, next_action={'action': 'engine_start', 'payload': {}})
        queue = self.call("/queue")
        if queue.get("queue_running") or queue.get("queue_pending"):
            raise StudioError("Движок занят. Дождитесь окончания текущего задания.", 409)
        self.preflight_warnings = []
        # Compare physical devices, never CUDA ordinals across processes.
        try:
            other = request_json("http://127.0.0.1:8188/queue", timeout=2)
        except StudioError:
            other = {}
        if other.get("queue_running") or other.get("queue_pending"):
            from .gpu_policy import cards, resolve
            selected = (state.get('execution_profile') or resolve(self.settings.get()) or {}).get('visible_uuids', [])
            try:
                stats = request_json('http://127.0.0.1:8188/system_stats', timeout=2)
            except StudioError:
                stats = {}
            devices = [d for d in stats.get('devices', []) if d.get('type') == 'cuda']
            physical = cards()
            external = set()
            for device in devices:
                if device.get('uuid'):
                    external.add(device['uuid'])
                else:
                    matches = [g['uuid'] for g in physical if g.get('uuid') and g.get('name') in device.get('name', '')]
                    if len(matches) == 1:
                        external.add(matches[0])
            if external.intersection(selected):
                self.preflight_warnings.append('Обычный ComfyUI также использует выбранную GPU. Доступная память проверяется перед загрузкой моделей.')
            if not external or not selected or len(external) < len(devices):
                self.preflight_warnings.append('В ComfyUI идёт другое задание; его GPU не удалось точно определить. Проверьте запас памяти выбранной карты.')
        return self.call("/object_info", timeout=15)

    def apply_gpu_settings(self, patch, jobs):
        from .engine_switch import request
        return request(self, patch, jobs)

    def attest_execution(self, planned, *, instance_id=None, base_url=None):
        """Read actual renderer identity before submitting or reconnecting a GPU stage."""
        identity = self.call('/studio/identity', timeout=3, base_url=base_url) if base_url else self.call('/studio/identity', timeout=3)
        expected = hashlib.sha256(str(self.store.root).lower().encode()).hexdigest()
        effective = identity.get('execution_profile') or {}
        if (identity.get('root_hash') != expected or
                effective.get('policy_sha256') != planned.get('policy_sha256') or
                effective.get('visible_uuids') != planned.get('visible_uuids') or
                not effective.get('instance_id') or
                (instance_id and effective['instance_id'] != instance_id)):
            raise StudioError('Движок не подтвердил GPU и процесс этого задания. Генерация не отправлена повторно.',409)
        return effective | {'renderer_url': base_url or self.settings.get()['comfy_url']}

    def graph(self, project, index, take_id):
        from .strict_motion_analysis import with_legacy_analysis
        project = with_legacy_analysis(self.store, project, index)
        if self.store:
            from .scene_memory import verify as verify_memory
            verify_memory(self.store, project, index)
        writer=getattr(self.settings,'local_writer',None)
        if writer and writer.process is not None:writer.unload_unless_kept()
        scene = project["scenes"][index]
        settings = self.settings.get() if self.settings else {}
        if scene.get('_replay_profile'):
            frozen = scene['_replay_profile']
            settings = dict(settings, h3_ref2va_model=frozen['model'], h3_fl2va_model=frozen['model'],
                            text_encoder=frozen['encoder'], h3_video_vae=frozen['video_vae'])
        paths = {}
        encoder = settings.get('text_encoder')
        if self.store and settings.get('comfy_path'):
            from .discovery import find_model, encoders
            from .render_spec import FILMMAKER_PROFILE, KEYFRAME_PROFILE
            comfy = (self.store.root / settings['comfy_path']).resolve()
            from .generation_options import scene_profile
            profile = scene_profile(scene)
            deno = profile.get('pipeline') == 'deno_7_1'
            if deno:
                from .deno_profile import require_assets
                require_assets(self.store.root, settings)
                profile['encoder'] = encoder or FILMMAKER_PROFILE['encoder']
            from .h3_models import effective_model, selected_vae, VIDEO_VAES
            mode = 'ref2va' if scene.get('generation_mode', 'standard') == 'standard' or scene.get('keyframe_model') == 'ref2va' or scene.get('refmods') else 'fl2va'
            if not deno:
                from .model_paths import resolve_model
                failure = None
                try:
                    model = effective_model(comfy, settings, mode, studio_root=self.store.root)
                except StudioError as exc:
                    model = settings.get('h3_fl2va_model', '')
                    if mode != 'fl2va' or not model or resolve_model(comfy, 'diffusion_models', model, studio_root=self.store.root):
                        raise
                    failure = exc
                if mode == 'fl2va' and scene.get('generation_mode') in ('intro', 'outro') and not resolve_model(comfy, 'diffusion_models', model, studio_root=self.store.root):
                    from .h3_models import automatic_model, selected_model
                    alternative = settings.get('h3_ref2va_model') or automatic_model(comfy, 'ref2va', studio_root=self.store.root)['model']
                    try:
                        selected_model(comfy, alternative, 'ref2va', studio_root=self.store.root)
                    except StudioError:
                        pass
                    else:
                        message = str(failure) if failure else 'Модель FL2VA не найдена: ' + model + '.'
                        raise StudioError(message + ' Для начала или окончания можно выбрать Ref2VA в этой сцене и подготовить промпт по новым входам; исходный текст сохранится.',
                                          failure.status if failure else 400, code='bookend_ref2va_available',
                                          alternative={'kind':'switch_bookend_ref2va', 'keyframe_model':'ref2va', 'model':alternative}) from failure
                if failure:
                    raise failure
                profile = scene_profile(scene, model=model, settings=settings)
                if profile.get('author_preset'):
                    for category, key in (('vae', 'video_vae'), ('text_encoders', 'encoder')):
                        found = find_model(comfy, category, profile[key], studio_root=self.store.root)
                        if not found and not (project.get('_auto_download_vae') and category == 'vae' and profile[key] in VIDEO_VAES):
                            raise StudioError('Для профиля '+profile['author_preset']+' нужен файл '+profile[key]+'. Добавьте его в models/'+category+'.')
                        profile[key] = found or profile[key]
                    profile['video_vae'] = selected_vae(comfy, profile['video_vae'], studio_root=self.store.root, allow_missing=bool(project.get('_auto_download_vae')))
                    encoder = profile['encoder']
                else:
                    profile['video_vae'] = selected_vae(comfy, settings.get('h3_video_vae', ''), studio_root=self.store.root, allow_missing=bool(project.get('_auto_download_vae')))
            for key, category in [('model', 'diffusion_models'), ('video_vae', 'vae'), ('audio_vae', 'vae'), ('lora', 'loras')]:
                if key == 'lora' and profile[key] is None:
                    continue
                paths[key] = find_model(comfy, category, profile[key], studio_root=self.store.root)
                if project.get('_auto_download_vae') and category == 'vae' and not paths[key]:
                    paths[key] = profile[key]
                if deno and not paths[key]:
                    raise StudioError('Для метода «Два прохода 7+1» не найден файл: '+profile[key]+'. Установите комплект этого метода.')
                if key == 'lora' and scene.get('generation', {}).get('lora') and not paths[key]:
                    raise StudioError('Выбранная LoRA не найдена. Откройте настройки генерации и выберите установленный файл.')
            found_encoder = find_model(comfy, 'text_encoders', profile['encoder'] if deno else encoder or profile['encoder'], studio_root=self.store.root)
            encoder = found_encoder if deno else found_encoder or encoder
            if deno:
                from .model_paths import resolve_model
                upscaler = resolve_model(comfy,'latent_upscale_models',profile['latent_upscaler'],studio_root=self.store.root)
                if not encoder or not upscaler:
                    raise StudioError('Не найден энкодер или видеолатентный апскейлер метода «Два прохода 7+1».')
                paths['latent_upscaler'] = upscaler[0]
        from .user_loras import selected_many
        from .lora_activation import scene_settings
        settings = scene_settings(settings, scene)
        extra_loras = selected_many(self.store.root, settings) if self.store else []
        for extra_lora in extra_loras:
            from .generation_options import lora_error
            error = lora_error(scene, extra_lora['name'])
            if error:
                raise StudioError(error)
        from .lora_activation import context as lora_context
        active_lora = lora_context(self.store.root, settings, adapter=extra_loras, verified=True) if self.store else None
        spec = make_render_spec(project, index, encoder=encoder, model_paths=paths,
                                encoder_device=settings.get('h3_encoder_device', 'default'), extra_loras=extra_loras, active_lora=active_lora, model_settings=settings)
        previous, mode = spec["parent_take_id"], spec["continuation_method"]
        context, length = spec["timing"]["context_frames"], spec["timing"]["sampled_frames"]
        width, height = spec["width"], spec["height"]
        profile = spec["generation_profile"]
        # Filmmaker V3 settings: Ref2VA INT8, NVFP4 text encoder, Turbo v4,
        # Effective profile is frozen with the take; size comes from the chosen MP.
        graph = {}
        def add(key, kind, **inputs):
            graph[key] = {"class_type": kind, "inputs": inputs}
        add("1", "UNETLoader", unet_name=profile["model"], weight_dtype="default")
        add("2", "StudioH3CLIPLoader", clip_name=profile["encoder"], device=profile.get('encoder_device', 'default'))
        if profile.get('encoder_device', 'default') != 'cpu':
            add("2", "StudioH3CLIPLoader", clip_name=profile["encoder"])
        add("3", "VAELoader", vae_name=profile["video_vae"])
        add("4", "VAELoader", vae_name=profile["audio_vae"])
        from .gpu_policy import resolve, route_loaders
        execution = resolve(settings) if settings.get('gpu_execution') else None
        route_loaders(graph, execution)
        if profile['lora'] is not None:
            add("5", "LoraLoaderModelOnly", model=["1", 0], lora_name=profile["lora"], strength_model=profile["lora_strength"])
        model_link = ["5" if profile['lora'] is not None else "1", 0]
        for offset, extra_lora in enumerate(extra_loras):
            node_id = '70' if offset == 0 else str(270 + offset)
            add(node_id, "LoraLoaderModelOnly", model=model_link, lora_name=extra_lora['name'].replace('/', os.sep), strength_model=extra_lora['strength'])
            model_link = [node_id, 0]
        add("6", "MiniMaxH3SigmaShift", model=model_link, shift_video=profile["shift_video"], shift_audio=profile["shift_audio"])
        attention = profile.get('attention', scene['attention'])
        add("7", "H3SLAAttention", model=["6", 0], enabled=attention == "sla", sparsity_ratio=0.8, block_size="32",
            min_seq_len=2048, dense_last_steps=0, protect_audio=False, dense_steps="1", dense_backend="sage:auto", disable_fp16_accum=True,
            stabilize_motion=False, reference_protection="Off", tail_correction=False, use_int8_qk=False, engine="triton")
        if attention == 'comfy_kitchen':
            add('7', 'ModelAttentionBackend', model=['6', 0], attention='comfy kitchen attention')
        add("8", "MiniMaxH3ReferenceToVideo", clip=["2", 0], vae=["3", 0], audio_vae=["4", 0], prompt=spec["prompt"],
            width=width, height=height, length=length, ref_image_size="match")
        inputs = spec["input_contract"]
        operation = spec["generation_mode"]
        ref_keyframes = operation == "keyframes" and inputs["h3_mode"] == "ref2va"
        ref_bookend = operation in ('intro','outro') and inputs['h3_mode']=='ref2va'
        refs = inputs["pictures"] if operation == "standard" or ref_keyframes or ref_bookend else []
        if len(refs) > 9:
            raise StudioError("H3 поддерживает не более 9 изображений-референсов.")
        for i, ref in enumerate(refs):
            key = str(30 + i)
            if ref.get('role')=='source_endpoint':
                add(key,'StudioReferenceMedia',project_id=project['id'],asset_id=ref['id'],width=width,height=height,frames=context,side='head' if operation=='intro' else 'tail')
                graph['8']['inputs'][f'ref_images.ref_image_{i}']=[key,2]
            else:
                add(key, "StudioReferenceImage", project_id=project["id"], asset_id=ref["id"])
                graph["8"]["inputs"][f"ref_images.ref_image_{i}"] = [key, 0]
        for i, ref in enumerate(inputs["videos"]):
            key = str(50 + i)
            rw,rh=ref.get('width',width),ref.get('height',height)
            if (ref.get('video_reference') or {}).get('strict_motion') is True:
                from .strict_motion import video_size
                rw,rh=video_size(rw,rh, round(ref['video_reference'].get('strict_motion_mp', .3)*1_000_000))
            else:
                scale=min(1.0,math.sqrt(width*height/(rw*rh)))
                rw,rh=max(32,round(rw*scale/32)*32),max(32,round(rh*scale/32)*32)
            add(key, "StudioReferenceMedia", project_id=project["id"], asset_id=ref["id"], width=rw, height=rh,
                frames=min(362, legal_frames(min(15, float(ref.get('duration') or 15)))),
                side="head", preserve_aspect=True, exact_context=False)
            graph["8"]["inputs"][f"ref_videos.ref_video_{i}"] = [key, 0]
            if ref.get("has_audio"):
                graph["8"]["inputs"][f"ref_video_audios.ref_video_audio_{i}"] = [key, 1]
        from .strict_motion import native_video_size
        strict_slots = []
        for i, ref in enumerate(inputs['videos']):
            row = graph[str(50+i)]['inputs']
            if ((ref.get('video_reference') or {}).get('strict_motion') is True
                    and native_video_size(row['width'], row['height']) != (row['width'], row['height'])):
                strict_slots.append(f'ref_video_{i}')
        if strict_slots:
            graph['8']['class_type'] = 'StudioStrictH3ReferenceToVideo'
            graph['8']['inputs']['strict_video_slots'] = json.dumps(strict_slots)
        for i, ref in enumerate(inputs["audios"]):
            key = str(60 + i)
            add(key, "StudioReferenceMedia", project_id=project["id"], asset_id=ref["id"], width=width, height=height,
                frames=min(360, max(5, math.ceil(ref['duration'] * 24))) if spec.get('output_kind') == 'audio' or ref.get('audio_role') else min(length, 345), side="head")
            graph["8"]["inputs"][f"ref_audios.ref_audio_{i}"] = [key, 1]
        if operation != "standard" and not ref_keyframes and not ref_bookend:
            add("8", "MiniMaxH3ImageToVideo", clip=["2", 0], vae=["3", 0], prompt=spec["prompt"],
                width=width, height=height, length=length)
            if operation == "keyframes":
                for i, ref in enumerate(inputs["pictures"]):
                    key = str(30 + i)
                    add(key, "StudioReferenceImage", project_id=project["id"], asset_id=ref["id"],
                        width=width, height=height, expected_aspect=project['aspect_ratio'])
                    graph["8"]["inputs"][ref["role"]] = [key, 0]
            else:
                ref = inputs["source_video"]
                add("30", "StudioReferenceMedia", project_id=project["id"], asset_id=ref["id"], width=width, height=height,
                    frames=context, side="head" if operation == "intro" else "tail")
                graph["8"]["inputs"]["last_frame" if operation == "intro" else "first_frame"] = ["30", 2]
                outer_slot='first_frame' if operation=='intro' else 'last_frame'
                if scene.get('media',{}).get(outer_slot):
                    add('31','StudioReferenceImage',project_id=project['id'],asset_id=scene['media'][outer_slot]['id'],width=width,height=height,expected_aspect=project['aspect_ratio'])
                    graph['8']['inputs'][outer_slot]=['31',0]
        if inputs.get('refmods'):
            from .refmods import configure_graph
            configure_graph(self.store, graph, spec)
        conditioned = ["8", 0]
        if ref_keyframes:
            for i, ref in enumerate(inputs["pictures"]):
                if ref.get("role") not in ("first_frame", "last_frame"):
                    continue
                guide = str(40 + i)
                add(guide, "MiniMaxH3AddGuide", positive=conditioned, latent=["8", 1], vae=["3", 0], audio_vae=["4", 0],
                    image=[str(30 + i), 0], frame_idx=0 if ref["role"] == "first_frame" else -1)
                conditioned = [guide, 0]
        add("9", "StudioContinuation", conditioning=conditioned, latent=["8", 1], vae=["3", 0], audio_vae=["4", 0],
            project_id=project["id"], previous_take_id=previous or "", mode=mode, context_frames=scene["context_frames"])
        if mode == "extender":
            add("9", "StudioNativeContinuation", conditioning=conditioned, latent=["8", 1], vae=["3", 0],
                project_id=project["id"], take_id=take_id, previous_take_id=previous, context_frames=context)
            if spec.get('continuous_endpoint'):
                graph['9']['inputs']['preserve_endpoint'] = True
            if spec.get('context_method') == 'pin':
                graph['9']['inputs']['pin_context'] = True
        if operation in ("intro", "outro"):
            add("40", "MiniMaxH3AddGuide", positive=["8", 0], latent=["8", 1], vae=["3", 0], audio_vae=["4", 0],
                image=["30", 0], frame_idx=-context if operation == "intro" else 0)
            if inputs["source_video"].get("has_audio"):
                graph["40"]["inputs"]["audio"] = ["30", 1]
            source_conditioned = ["40", 0]
            if ref_bookend:
                for i, ref in enumerate(inputs['pictures']):
                    if ref.get('role') not in ('first_frame', 'last_frame'):
                        continue
                    key = str(140 + i)
                    add(key, 'MiniMaxH3AddGuide', positive=source_conditioned, latent=['8', 1], vae=['3', 0], audio_vae=['4', 0],
                        image=[str(30 + i), 0], frame_idx=0 if ref['role'] == 'first_frame' else -1)
                    source_conditioned = [key, 0]
            add("9", "StudioSourceContext", conditioning=source_conditioned, latent=["8", 1], vae=["3", 0], audio_vae=["4", 0],
                images=["30", 0], audio=["30", 1], side=operation, context_frames=context)
        conditioning_link=["9",0]
        if profile.get('pipeline')!='deno_7_1':
            add('74','StudioUnloadTextEncoder',conditioning=conditioning_link,clip=['2',0],model=['7',0])
            conditioning_link=['74',0]
        add("10", "BasicGuider", model=["7", 0], conditioning=conditioning_link)
        add("11", "RandomNoise", noise_seed=scene["seed"])
        add("12", "KSamplerSelect", sampler_name=profile["sampler"])
        add("13", "BasicScheduler", model=["7", 0], scheduler=profile["scheduler"], steps=profile["steps"], denoise=profile["denoise"])
        add("14", "SamplerCustomAdvanced", noise=["11", 0], guider=["10", 0], sampler=["12", 0], sigmas=["13", 0], latent_image=["9", 1])
        add("15", "VAEDecode", samples=["14", 0], vae=["3", 0])
        add("16", "VAEDecodeAudio", samples=["14", 0], vae=["4", 0])
        add("17", "StudioSaveTake", images=["15", 0], audio=["16", 0], latent=["14", 0], trim_frames=["9", 2], project_id=project["id"], take_id=take_id)
        if mode == "extender":
            del graph["16"]
            add("15", "StudioDecodeContinuation", latent=["14", 0], vae=["3", 0], audio_vae=["4", 0],
                project_id=project["id"], take_id=take_id, previous_take_id=previous, context_frames=context)
            graph["17"]["inputs"].update(images=["15", 0], audio=["15", 1], decode_info=["15", 2])
        if spec.get('output_kind') == 'audio':
            del graph['15']
            add('17', 'StudioSaveAudio', audio=['16', 0], project_id=project['id'], take_id=take_id)
        if profile.get('pipeline') == 'deno_7_1':
            from .deno_profile import configure_graph
            configure_graph(graph, spec)
        else:
            from .dasiwa_profile import configure_graph
            configure_graph(graph, profile)
        # Every decode/save branch must depend on a durable sampler checkpoint.
        sample = (['204', 0] if profile.get('pipeline') == 'deno_7_1' else
                  graph['17']['inputs'].get('latent', graph['16']['inputs']['samples'] if '16' in graph else None))
        add('990', 'StudioCheckpointLatent', latent=sample, trim_frames=['9', 2],
            project_id=project['id'], take_id=take_id)
        if '15' in graph:
            decode_key = 'latent' if graph['15']['class_type'] == 'StudioDecodeContinuation' else 'samples'
            graph['15']['inputs'][decode_key] = ['990', 0]
        if '16' in graph:
            graph['16']['inputs']['samples'] = ['990', 0]
        if 'latent' in graph['17']['inputs']:
            graph['17']['inputs']['latent'] = ['990', 0]
            graph['17']['inputs']['trim_frames'] = ['990', 1]
        # Restoring a recipe retains the original frame. Follow the actual
        # asset so replacing it also clears the dependency.
        boundary = None
        if index and operation == 'keyframes':
            first = (scene.get('media') or {}).get('first_frame') or {}
            origin = first.get('boundary_parent_take_id')
            if origin and any(t.get('id') == origin for t in project['scenes'][index - 1].get('takes', [])):
                boundary = origin
        return graph, {"width": width, "height": height, "frames": length, "context_frames": context, "duration": spec['timing']['delivered_seconds'],
                       **({'boundary_parent_take_id': boundary} if boundary else {}),
                       "previous_take_id": previous, "continuity": mode, "generation_mode": operation,
                       "steps": profile["steps"], "attention": profile.get('attention', scene["attention"]), "render_spec": spec,
                       **({'execution_profile': execution, 'execution_profile_sha256':execution['policy_sha256']} if execution else {})}
