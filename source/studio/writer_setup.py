"""One-click setup using Studio's verified writer downloads."""
import copy
import threading

from .storage import StudioError, read_json
from .writer_catalog import PRESETS
from .writer_downloads import RUNTIME
from .writer_runtime import installed
from .gguf_catalog import model_id


# Keep the size preview and reconnection available offline. The regular
# download manager verifies each file against the same pinned revision.
WRITER_BUNDLE = {
    'repo': 'unsloth/Qwen3.5-9B-GGUF',
    'revision': '3885219b6810b007914f3a7950a8d1b469d598a5',
    'files': [
        {'name': 'Qwen3.5-9B-Q4_K_M.gguf', 'bytes': 5680522464,
         'sha256': '03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8'},
        {'name': 'mmproj-BF16.gguf', 'bytes': 921705024,
         'sha256': '853698ce7aa6c7ba732478bad280240969ddf7b0fcbf93900046f63903a83383'},
    ],
}


def selection_snapshot(settings):
    value = settings.get()
    keys = ('provider', 'builtin_model', 'model', 'base_url', 'api_style', 'codex_model')
    result = {key: value.get(key) for key in keys}
    result['has_credentials'] = bool(read_json(settings.secret_path, {}))
    return result


def factory_selection(snapshot):
    return (snapshot['provider'] == 'openai' and snapshot['base_url'] == 'https://api.openai.com/v1'
            and snapshot['api_style'] == 'chat' and not snapshot['builtin_model']
            and not snapshot['model'] and not snapshot['codex_model'] and not snapshot['has_credentials'])


class WriterSetup:
    def __init__(self, writer, service):
        self.writer, self.service = writer, service
        self.lock = threading.Lock()
        self.downloader = writer.downloads
        self.thread = None
        self.state = {'status': 'idle', 'message': 'Настройка ещё не запускалась.'}
        self.offered = None

    def plan(self, choice):
        if choice != '9b':
            raise StudioError('Выберите доступную модель сценариста.')
        meta = WRITER_BUNDLE
        preset = next(p for p in PRESETS if p['repo'] == meta['repo'])
        files = [next((f for f in meta['files'] if f['name'] == name), None)
                 for name in (preset['file'], preset['projector'])]
        if any(f is None for f in files):
            raise StudioError('Источник не вернул модель и её vision-компонент. Повторите проверку позже.')
        from .gpu_telemetry import snapshot
        configured = self.writer.settings.get().get('builtin_devices', 'auto')
        available = any(g.get('uuid') and (g.get('memory_total_mb') or 0) - (g.get('memory_used_mb') or 0) > 2048 for g in snapshot()['gpus'])
        kind = 'cpu' if configured == 'cpu' or configured == 'auto' and not available else 'cuda'
        target = self.writer.root / 'models/writer' / preset['repo'].replace('/', '--')
        remaining = sum(f['bytes'] for f in files if not (target / f['name']).is_file()
                        or (target / f['name']).stat().st_size != f['bytes'])
        runtime_bytes = 0 if installed(self.writer.root, kind) else sum(size for _, size, _ in RUNTIME[kind])
        cfg = self.writer.settings.get()
        connected = (not remaining and not runtime_bytes and cfg.get('provider') == 'builtin' and
                     cfg.get('builtin_model') == model_id(target / files[0]['name'], self.writer.root))
        result = {'choice': choice, 'name': preset['name'], 'download_bytes': remaining + runtime_bytes, 'connected': connected,
                  'files': [{'name': f['name'], 'bytes': f['bytes']} for f in files],
                  'runtime_kind': kind, 'runtime_bytes': runtime_bytes}
        with self.lock:
            self.offered = {'choice': choice, 'meta': meta, 'files': files, 'kind': kind, 'result': result}
        return copy.deepcopy(result)

    def status(self):
        with self.lock:
            result = dict(self.state)
            pending = getattr(self, 'pending_sizes', {})
            runtime = getattr(self, 'runtime_stage', False)
        if result['status'] in ('downloading', 'cancelling'):
            progress = self.downloader.status()
            result.update({k: v for k, v in progress.items() if k != 'status'})
            # The downloader reports bytes for the current file only.
            if runtime:
                result['setup_bytes'] = sum(pending.values()) + progress.get('bytes', 0)
            else:
                done = 0
                for name, size in pending.items():
                    if name == progress.get('filename'):
                        result['setup_bytes'] = done + min(size, progress.get('bytes', 0))
                        break
                    done += size
        return result

    def start(self, choice):
        with self.lock:
            if self.thread and self.thread.is_alive():
                raise StudioError('Настройка сценариста уже идёт.', 409)
            if not self.offered or self.offered['choice'] != choice:
                raise StudioError('Сначала проверьте размер загрузки.')
            offered = self.offered
            with self.service.store.lock:
                baseline = selection_snapshot(self.writer.settings)
            with self.downloader.lock:
                if self.downloader.thread and self.downloader.thread.is_alive():
                    raise StudioError('Другая загрузка сценариста уже идёт.', 409)
                self.downloader.cancel.clear()
                self.downloader.state = {'status': 'downloading', 'message': 'Подготавливаем сценариста…', 'bytes': 0,
                                         'total_bytes': offered['result']['download_bytes']}
                target = self.writer.root / 'models/writer' / offered['meta']['repo'].replace('/', '--')
                self.pending_sizes = {f['name']: f['bytes'] for f in offered['files']
                                      if not (target/f['name']).is_file() or (target/f['name']).stat().st_size != f['bytes']}
                self.runtime_stage = False
                self.state = dict(self.downloader.state)
                self.thread = threading.Thread(target=self.run, args=(offered, baseline), daemon=True, name='writer-setup')
                self.downloader.thread = self.thread
                self.thread.start()
        return self.status()

    def stop(self):
        with self.lock:
            with self.downloader.lock:
                if self.thread and self.thread.is_alive() and self.downloader.thread is self.thread:
                    self.downloader.cancel.set()
                    self.state['status'] = 'cancelling'
        return self.status()

    def run(self, offered, baseline):
        try:
            meta = offered['meta']
            self.downloader.run({**meta, 'files': offered['files']})
            state = self.downloader.status()
            if state.get('status') != 'completed':
                raise StudioError(state.get('message', 'Скачивание не завершено.'))
            if self.downloader.cancel.is_set(): raise StudioError('Настройка остановлена.')
            if not installed(self.writer.root, offered['kind']):
                with self.lock:
                    self.downloader.update(bytes=0, stage='downloading')
                    self.runtime_stage = True
                self.downloader.run({'runtime': offered['kind'], 'variant': 'standard'})
                state = self.downloader.status()
                if state.get('status') != 'completed': raise StudioError(state.get('message', 'Установка движка не завершена.'))
            if self.downloader.cancel.is_set(): raise StudioError('Настройка остановлена.')
            target = self.writer.root / 'models/writer' / meta['repo'].replace('/', '--') / offered['files'][0]['name']
            selected = model_id(target, self.writer.root)
            connected = False
            with self.service.store.lock:
                if self.downloader.cancel.is_set(): raise StudioError('Настройка остановлена.')
                current = selection_snapshot(self.writer.settings)
                if current['provider'] == 'builtin' and current['builtin_model'] == selected:
                    connected = True
                elif current == baseline and factory_selection(baseline):
                    self.writer.settings.update({'provider': 'builtin', 'builtin_model': selected})
                    connected = True
            message = 'Сценарист готов и подключён.' if connected else 'Модель готова. Текущие настройки сохранены; выбрать её можно в настройках сценариста.'
            with self.lock: self.state = {'status': 'completed', 'message': message, 'connected': connected, 'model_id': selected}
        except Exception as exc:
            with self.lock:
                self.state = {'status': 'cancelled' if self.downloader.cancel.is_set() else 'error', 'message': str(exc) if isinstance(exc, StudioError) else 'Настройка не завершена. Можно повторить.'}
