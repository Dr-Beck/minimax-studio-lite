"""Background update discovery; apply remains outside the running Studio process."""
import base64
import copy
from functools import lru_cache
import os
from pathlib import Path
import threading
import time
import urllib.error

from . import update_download, update_trust
from .storage import atomic_json, read_json

_INSTALL_MESSAGES = {
    'deferred': 'Установка отложена. Завершите текущую работу и перезапустите Studio.',
    'rejected': 'Обновление не установилось. Studio продолжит работу и проверит следующий выпуск.',
    'rollback_failed': 'Не удалось восстановить прежнюю версию. Сохраните проекты и обратитесь за помощью.',
}


@lru_cache(maxsize=4)
def _signed_payload(envelope, current, edition):
    # Status polling can reuse validation of the same signed bytes. The apply
    # helper always verifies the signature and the entire ZIP independently.
    raw = base64.b64decode(envelope, validate=True)
    return update_trust.validate(raw, current_version=current, edition=edition)


class AutoUpdate:
    def __init__(self, service):
        self.service = service
        self.root = service.store.root
        self.lock = threading.RLock()
        self.config_path = self.root/'data/auto-update.json'
        self.state_path = self.root/'runtime/auto-update/ready.json'
        self.config = read_json(self.config_path, {})
        if not isinstance(self.config, dict): self.config = {}
        self.enabled = self.config.get('enabled', True) is not False
        self.state = {'state':'idle', 'message':'', 'version':None, 'bytes_downloaded':0,
                      'bytes_total':None, 'bytes_per_second':0, 'prepare_nonce':None, 'waiting_reason':None}
        self.clients = {}
        self.worker = None
        self.last_attempt = 0
        self.generation = 0
        if self.enabled:
            self._show_ready()

    def _staged(self):
        """Ignore the old receipt while the helper waits for this build's health signal."""
        try:
            if self.state_path.with_name('transaction.json').exists():
                return None
            ready = read_json(self.state_path)
            if not isinstance(ready, dict):
                return None
            build = read_json(self.root/'BUILD.json')
            current = build['version']
            version = ready['version']
            if update_trust._version(version) <= update_trust._version(current):
                return None
            payload = _signed_payload(ready['envelope'], current, build['edition'])
            archive = payload['archive']
            name = version + '-' + archive['sha256'] + '.zip'
            if payload['version'] != version or ready['archive'] != name:
                return None
            path = self.state_path.parent/'archives'/name
            if path.is_file() and path.stat().st_size == archive['bytes']:
                return payload
        except (KeyError, OSError, TypeError, ValueError):
            pass
        return None

    def _report(self, state, message):
        self.state.update(state=state, message=message, version=None, bytes_downloaded=0,
                          bytes_total=None, bytes_per_second=0, waiting_reason=None)

    def _last_result(self):
        try:
            result = read_json(self.state_path.with_name('last-result.json'), {})
            return result if isinstance(result, dict) else {}
        except (OSError, ValueError):
            return {}

    def _install_issue(self, current, staged):
        # Never expose exception text, local paths or filenames from the helper.
        result = self._last_result()
        issue = result.get('status')
        if issue == 'rollback_failed':
            return issue
        if issue not in ('deferred', 'rejected') or (issue == 'deferred' and not staged):
            return None
        version = result.get('version')
        try:
            if update_trust._version(version) <= update_trust._version(current):
                return None
        except ValueError:
            return None
        if staged and (version != staged['version'] or
                       result.get('sha256') not in (None, staged['archive']['sha256'])):
            return None
        return issue

    def _show_ready(self):
        staged = self._staged()
        if not staged:
            return False
        version, size = staged['version'], staged['archive']['bytes']
        self.state.update(state='ready', message='Обновление готово к установке.', version=version,
                          bytes_downloaded=size, bytes_total=size, bytes_per_second=0,
                          waiting_reason='Ожидается безопасный перезапуск.')
        return staged

    def status(self):
        with self.lock:
            build = read_json(self.root/'BUILD.json', {})
            staged = self._show_ready() if self.state['state'] == 'ready' else None
            if self.state['state'] == 'ready' and not staged:
                self._report('idle', '')
            status = {**copy.deepcopy(self.state), 'enabled':self.enabled,
                      'current_version':build.get('version'), 'install_issue':None}
            if self.enabled and status['state'] in ('idle','ready','error'):
                issue = self._install_issue(build.get('version'), staged)
                if issue:
                    status.update(install_issue=issue, message=_INSTALL_MESSAGES[issue])
                    if issue != 'deferred' or not staged:
                        status.update(state='error', version=None, waiting_reason=None)
            return status

    def settings(self, payload):
        enabled = payload.get('enabled') if isinstance(payload, dict) else None
        if type(enabled) is not bool: raise ValueError('Укажите, включена ли проверка обновлений.')
        with self.lock:
            changed = enabled != self.enabled
            self.enabled = enabled
            atomic_json(self.config_path, {'enabled':enabled})
            if changed: self.generation += 1
            if not enabled:
                self._report('idle', 'Автообновление выключено.')
            elif changed and self.worker and self.worker.is_alive():
                self.state.update(state='checking', message='Возобновляем проверку обновлений.', version=None,
                                  bytes_downloaded=0, bytes_total=None, bytes_per_second=0, waiting_reason=None)
                old_worker, generation = self.worker, self.generation
                def restart():
                    old_worker.join()
                    with self.lock:
                        if self.enabled and self.generation == generation and not self.service.closing.is_set():
                            self.begin(automatic=True)
                threading.Thread(target=restart, daemon=True, name='studio-auto-update-resume').start()
            elif changed:
                self.begin(automatic=True)
            return self.status()

    def eligible(self):
        build = read_json(self.root/'BUILD.json', {})
        return (not self.service.agent_mode and (not os.environ.get('MINIMAX_QA_WORK') or
                (os.environ.get('MINIMAX_QA_CHECK_UPDATES') == '1' and self.root.resolve().is_relative_to(Path(os.environ['MINIMAX_QA_WORK']).resolve()))) and not (self.root/'.git').exists()
                and build.get('edition') in ('lite','full') and bool(update_trust.PINNED_KEYS))

    def begin(self, *, automatic=False):
        with self.lock:
            if automatic and (not self.enabled or not self.eligible()): return self.status()
            if self.worker and self.worker.is_alive(): return self.status()
            if self.service.closing.is_set(): return self.status()
            if not self.eligible():
                if self._show_ready(): return self.status()
                self.state.update(state='idle', message='Проверка обновлений пока недоступна для этой установки.')
                return self.status()
            generation = self.generation
            if not self._show_ready():
                self._report('checking', 'Проверяем обновления.')
            self.worker = threading.Thread(target=self._run, args=(automatic,generation), daemon=True, name='studio-auto-update')
            self.worker.start()
            return self.status()

    def _run(self, automatic, generation):
        def cancelled():
            return self.service.closing.is_set() or generation != self.generation or (automatic and not self.enabled)
        with self.lock:
            if cancelled(): return
            self.last_attempt = time.monotonic()
        try:
            # The previous helper removes ready.json *before* transaction.json.
            # Let it finish before checking or staging the next patch.
            deadline = time.monotonic() + 120
            while self.state_path.with_name('transaction.json').exists():
                if cancelled() or self.service.closing.wait(.25): return
                if time.monotonic() >= deadline:
                    raise TimeoutError('Previous installation has not finished')
            build = read_json(self.root/'BUILD.json', {})
            payload, raw = update_download.check(build['version'], build['edition'])
            if cancelled(): return
            with self.lock:
                if cancelled(): return
                staged = self._staged()
                # A stale CDN response must not displace a newer signed patch.
                # Keep the current receipt when the release hasn't changed.
                if (payload is None or staged == payload or
                        (staged and update_trust._version(staged['version']) > update_trust._version(payload['version']))):
                    (self.root/'runtime/auto-update/check-needed.json').unlink(missing_ok=True)
                    if not self._show_ready():
                        self._report('idle', 'Обновлений нет.')
                    return
            prior = self._last_result()
            if (prior.get('status') == 'rollback_failed' or (prior.get('status') == 'rejected' and prior.get('version') == payload['version']
                    and prior.get('sha256') == payload['archive']['sha256'])):
                with self.lock:
                    if cancelled(): return
                    if prior.get('status') == 'rollback_failed' or not self._show_ready():
                        self._report('error', 'Эта версия не установилась. Ожидается исправленный выпуск.')
                return
            with self.lock:
                if cancelled(): return
                self._report('downloading', 'Скачиваем обновление.')
                self.state.update(version=payload['version'], bytes_total=payload['archive']['bytes'])
            started = time.monotonic()
            def progress(done, total):
                with self.lock:
                    if cancelled(): return
                    elapsed = max(time.monotonic()-started, .001)
                    self.state.update(bytes_downloaded=done, bytes_total=total, bytes_per_second=done/elapsed)
            archive = update_download.download(payload, self.root/'runtime/auto-update/archives',
                                               cancelled=cancelled,
                                               progress=progress)
            with self.lock:
                if cancelled(): return
                self.state.update(state='verifying', message='Проверяем обновление.', bytes_per_second=0)
                # The helper re-verifies signature and ZIP immediately before apply.
                atomic_json(self.state_path, {'schema':1, 'envelope':base64.b64encode(raw).decode('ascii'),
                                             'archive':archive.name, 'version':payload['version']})
                # Once committed, keep the verified receipt even if Studio is
                # closing. The next launcher may already be consuming it.
                (self.root/'runtime/auto-update/check-needed.json').unlink(missing_ok=True)
                if not self._show_ready():
                    self._report('error', 'Не удалось подготовить обновление. Повторим позже.')
        except urllib.error.HTTPError as exc:
            with self.lock:
                if cancelled() or self._show_ready(): return
                no_release = exc.code == 404 and self.state.get('state') == 'checking'
                self._report('idle' if no_release else 'error', 'Публичных обновлений пока нет.' if no_release else 'Не удалось получить обновление. Повторим позже.')
        except Exception:
            with self.lock:
                if cancelled() or self._show_ready(): return
                self._report('error', 'Не удалось проверить обновление. Повторим позже.')

    def background(self):
        def loop():
            delay = 0 if (self.root/'runtime/auto-update/check-needed.json').is_file() else 2
            if self.service.closing.wait(delay): return
            while not self.service.closing.is_set():
                self.begin(automatic=True)
                with self.lock:
                    worker = self.worker
                if worker:
                    worker.join()
                status = self.status()
                retry = status['state'] == 'error' and not status['install_issue']
                if self.service.closing.wait(60 if retry else 15*60): return
        threading.Thread(target=loop, daemon=True, name='studio-auto-update-check').start()
