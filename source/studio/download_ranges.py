"""Bounded independent range requests, shared by files and sparse ZIP reads."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
import errno
import select
import http.client
import socket
import ssl
import threading
import time
import urllib.error

from .download_network import Route, use_route
from .storage import StudioError

WINDOW = 6.
TIMEOUT = 10
MIN_BLOCK = 128 * 1024
MAX_BLOCK = 64 * 1024**2


# Snapshot for the wizard. Measure actual wire bytes, excluding resumed files.
_meters = {}
_meter_lock = threading.Lock()


def meter(owner):
    with _meter_lock:
        speed, streams = _meters.get(id(getattr(owner, 'cancel', owner)), (0, 0))
    return dict(network_speed=round(speed), network_streams=streams)


class RangeUnsupported(StudioError):
    pass


def transient(exc):
    if isinstance(exc, urllib.error.HTTPError):
        return exc.code in (408, 429, 500, 502, 503, 504)
    if isinstance(exc, urllib.error.URLError):
        return transient(exc.reason)
    if isinstance(exc, ssl.SSLEOFError):
        return True
    if isinstance(exc, ssl.SSLError):
        return False
    if isinstance(exc, (TimeoutError, ConnectionError, socket.gaierror, http.client.IncompleteRead)):
        return True
    if getattr(exc, 'winerror', None) in (10050, 10051, 10052, 10053, 10054, 10060, 10061, 10065, 11001):
        return True
    return isinstance(exc, OSError) and exc.errno in {
        errno.ECONNABORTED, errno.ECONNREFUSED, errno.ECONNRESET, errno.ENETDOWN,
        errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ETIMEDOUT, errno.EPIPE}


def block_size(size):
    block = MIN_BLOCK
    while block < MAX_BLOCK and block * 32 <= size:
        block *= 2
    return block


class _Restart(Exception):
    pass


class _Stream:
    def __init__(self):
        self.response = None
        self.restart = False
        self.samples = deque()
        self.since = time.monotonic()
        self.received = 0

    def interrupt(self):
        self.restart = True
        # Unblock read1 immediately. Only the owning worker closes the response.
        raw = getattr(getattr(self.response, 'fp', None), 'raw', None)
        sock = getattr(raw, '_sock', None)
        if sock:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except (OSError, ValueError):
                pass

    def speed(self, now):
        self.samples.append((now, self.received))
        while len(self.samples) > 1 and self.samples[1][0] <= now - WINDOW:
            self.samples.popleft()
        start, count = self.samples[0]
        return (self.received - count) / max(.1, now - start)


class Transfer:
    """One owner per block. Only the coordinator schedules retries and probes."""
    def __init__(self, size, cancel, progress, *, start=0, length=None, workers=16, status=None):
        self.size, self.start = size, start
        self.length = size if length is None else length
        self.block = block_size(self.length)
        self.lengths = [min(self.block, self.length - p) for p in range(0, self.length, self.block)]
        self.have = [0] * len(self.lengths)
        self.cancel, self.progress, self.status = cancel, progress, status
        self.workers = workers
        self.lock = threading.RLock()
        self.route = Route()
        self.parallel = threading.Event()
        self.single = False
        self.total = self.wire = 0
        self.last_report = 0.

    def _write(self, stream, pos, data):
        with self.lock:
            if self.cancel.is_set() or stream.restart:
                raise _Restart()
            self.write(pos, data)
            stream.received += len(data)
            self.wire += len(data)
            self.total += len(data)
            while data:
                i, offset = divmod(pos, self.block)
                n = min(len(data), self.lengths[i] - offset)
                self.have[i] = offset + n
                pos += n
                data = data[n:]
            now = time.monotonic()
            if now - self.last_report >= .15 or self.total == self.length:
                self.progress(self.total, self.length)
                self.last_report = now

    def _fetch(self, i, stream):
        use_route(self.route)
        pos = i * self.block + self.have[i]
        end = self.start + i * self.block + self.lengths[i] - 1
        headers = {'Accept-Encoding': 'identity'}
        if not self.single:
            headers['Range'] = f'bytes={self.start + pos}-{end}'
        try:
            response = self.open(headers)
        except urllib.error.HTTPError as exc:
            exc.close()
            if exc.code == 416:
                raise RangeUnsupported('Источник не поддерживает запрос части файла.') from exc
            raise
        with response:
            stream.response = response
            if stream.restart:
                raise _Restart()
            status = getattr(response, 'status', 200)
            fields = getattr(response, 'headers', {})
            if fields.get('Content-Encoding', 'identity').lower() != 'identity':
                raise ValueError('Неожиданное сжатие ответа.')
            if status == 200:
                if not self.allow_full or self.parallel.is_set():
                    raise RangeUnsupported('Источник не поддерживает запрос части файла.')
                # Reuse the probe body. Never open 16 full downloads.
                self.single = True
                pos, end = 0, self.size - 1
            elif (self.single or status != 206 or
                  fields.get('Content-Range') != f'bytes {self.start + pos}-{end}/{self.size}'):
                raise ValueError('Неверный ответ Range.')
            left = end - self.start - pos + 1
            if fields.get('Content-Length') is not None and int(fields['Content-Length']) != left:
                raise ValueError('Неверный размер ответа.')
            if self.single:
                with self.lock:
                    self.have[:] = [0] * len(self.have)
                    self.total = 0
                    self.checkpoint()
                    self.progress(0, self.length)
            else:
                self.parallel.set()
            read = getattr(response, 'read1', response.read)
            raw = getattr(getattr(response, 'fp', None), 'raw', None)
            sock = getattr(raw, '_sock', None)
            first_read = True
            while left:
                if stream.restart or self.cancel.is_set():
                    raise _Restart()
                # read1 drains any bytes buffered while parsing the headers first.
                # Poll between reads so a dead Windows socket cannot hold up a
                # route change. TLS may already have plaintext ready to consume.
                if sock and not first_read and not getattr(response, 'chunked', False):
                    deadline = time.monotonic() + TIMEOUT
                    while not getattr(sock, 'pending', lambda: 0)():
                        if stream.restart or self.cancel.is_set():
                            raise _Restart()
                        if select.select([sock], [], [], .2)[0]:
                            break
                        if time.monotonic() >= deadline:
                            raise TimeoutError()
                first_read = False
                data = read(min(256 * 1024, left))
                if not data:
                    raise ConnectionError('Неполный ответ сервера.')
                if len(data) > left or (len(data) == left and response.read(1)):
                    raise ValueError('Лишние данные в ответе.')
                self._write(stream, pos, data)
                pos += len(data)
                left -= len(data)

    def run(self, opener, write, *, checkpoint=lambda: None, allow_full=False, retries=None):
        self.open, self.write, self.checkpoint, self.allow_full = opener, write, checkpoint, allow_full
        self.total = sum(self.have)
        self.progress(self.total, self.length)
        pending = deque(i for i, n in enumerate(self.lengths) if self.have[i] < n)
        active, failures, cooldown, delayed = {}, {}, {}, {}
        best, best_at, saved = 0., 0., time.monotonic()
        self.route.poll(saved, 0)
        owner = id(getattr(self.cancel, 'cancel', self.cancel))
        samples = deque([(saved, 0)])
        waiting = False
        with ThreadPoolExecutor(max_workers=self.workers, thread_name_prefix='studio-range') as pool:
            try:
                while pending or active or delayed:
                    if self.cancel.is_set():
                        raise StudioError('Скачивание остановлено. Можно продолжить позже.')
                    now = time.monotonic()
                    changed = self.route.poll(now, self.wire)
                    if changed:
                        best = 0.
                    if now - best_at > 90 and len(active) > 1:
                        best = 0.
                    for i in list(delayed):
                        if changed or delayed[i] <= now:
                            del delayed[i]
                            pending.appendleft(i)
                    rates = {f: s.speed(now) for f, (_, s) in active.items()}
                    peers = sorted(v for f, v in rates.items() if not f.done() and v > 0)
                    for future, (i, stream) in list(active.items()):
                        speed = rates[future]
                        if stream.received and now - stream.since >= .15:
                            if speed >= best:
                                best, best_at = speed, now
                        if not future.done():
                            if not stream.restart and not self.single:
                                remaining = self.lengths[i] - self.have[i]
                                # A general slowdown should not reconnect every healthy stream.
                                reference = peers[-1] if len(peers) > 1 else best
                                slow = (now - stream.since >= cooldown.get(i, WINDOW)
                                        and reference > 5 * speed and remaining > 3 * speed)
                                if changed or slow:
                                    if slow and not changed:
                                        cooldown[i] = min(60., 2 * cooldown.get(i, WINDOW))
                                    stream.interrupt()
                            continue
                        del active[future]
                        if stream.received:
                            # Keep a recent fast peer as reference after it exits.
                            avg = stream.received / max(.15, now - stream.since)
                            if not stream.restart and avg >= best:
                                best, best_at = avg, now
                        try:
                            future.result()
                        except _Restart:
                            pending.appendleft(i)
                        except RangeUnsupported:
                            if not allow_full or self.parallel.is_set() or self.single:
                                raise
                            self.single = True
                            pending.appendleft(i)
                        except Exception as exc:
                            if stream.restart and (transient(exc) or isinstance(exc, InterruptedError)):
                                pending.appendleft(i)
                                continue
                            if not transient(exc):
                                raise
                            count = failures.get(i, 0) + 1
                            failures[i] = count
                            if retries is not None and count > retries:
                                raise
                            delayed[i] = now + min(30, 2 ** min(5, count - 1))
                        else:
                            if self.single:
                                pending.clear()
                                delayed.clear()
                    limit = self.workers if self.parallel.is_set() else 1
                    # Do not hammer the entire queue while the host is offline
                    # or rate limiting. Let healthy in-flight requests finish.
                    while pending and len(active) < limit and (not delayed or pending[0] in failures):
                        i = pending.popleft()
                        stream = _Stream()
                        stream.samples.append((stream.since, 0))
                        active[pool.submit(self._fetch, i, stream)] = (i, stream)
                    offline = bool(delayed and not active)
                    if offline != waiting and self.status:
                        self.status('waiting_connection' if offline else 'downloading')
                    waiting = offline
                    samples.append((now, self.wire))
                    while len(samples) > 1 and samples[1][0] <= now - 4:
                        samples.popleft()
                    start, initial = samples[0]
                    with _meter_lock:
                        _meters[owner] = ((self.wire - initial) / max(.25, now - start), len(active))
                    if now - saved >= 2:
                        with self.lock:
                            checkpoint()
                        saved = now
                    if active:
                        wait(active, .1, FIRST_COMPLETED)
                    elif delayed:
                        getattr(self.cancel, 'wait', time.sleep)(.1)
            finally:
                for _, stream in active.values():
                    stream.interrupt()
                wait(active)
                with _meter_lock:
                    _meters.pop(owner, None)
                checkpoint()
        if self.have != self.lengths:
            raise StudioError('Не все части файла получены.')

