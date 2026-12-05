"""Studio-owned RTX Video VSR worker protocol; no Enhancer process or imports."""
from __future__ import annotations

import ctypes
import hashlib
import json
import struct
import subprocess
import threading
import time
from collections import deque
from pathlib import Path

from .storage import StudioError

MAGIC, FRAME, VERSION = 0x31585452, 0x314D5246, 1
FILES = {
    'rtx-video-worker.exe': '751b6f0bde9899597cdd710321b3da0c152c5f313baaac6e5c5dc1130f6349dc',
    'nvngx_vsr.dll': 'c3d88eea5ff7a548edefa66414cf6e77464d0947277c904f324dd23abf58a1ed',
    'nvngx_truehdr.dll': '9a80575f247190c05fe80eac0c4baa1d0d4d932348f26808310b5ec4bf9eeb4b',
    'NVIDIA_RTX_Video_SDK_License.pdf': '5addfcf7c78891a12f1dcd6b5f86c2512351ab71b3872f446ba10e1b6da54464',
    'Enhancer-MIT-LICENSE.txt': '6d3939094f12aa118f86b6a99c46ea525ff4f203a062c2f377873a3498ffe7ec',
}


def runtime_dir(root):
    return Path(root) / 'runtime/bin/rtx-video'


def worker_paths(folder):
    """Native RTX accepts Unicode paths; no dependency on NTFS 8.3 aliases."""
    return str(folder/'rtx-video-worker.exe'),str(folder)


def verify_runtime(root):
    folder = runtime_dir(root)
    for name, expected in FILES.items():
        path = folder / name
        if not path.is_file():
            raise StudioError('Не хватает файла RTX Video ' + name + '. Откройте мастер настройки и установите RTX Video.', 409)
        digest = hashlib.sha256()
        with path.open('rb') as stream:
            for chunk in iter(lambda: stream.read(8 * 1024 * 1024), b''):
                digest.update(chunk)
        if digest.hexdigest() != expected:
            raise StudioError('Файл RTX Video повреждён: ' + name + '. Переустановите RTX Video через мастер настройки.', 409)
    return folder


def cuda_luid(ordinal=0, *, gpu_uuid=None):
    """Resolve a CUDA device to the D3D adapter required by the worker."""
    cuda = ctypes.WinDLL('nvcuda.dll')
    device, mask = ctypes.c_int(), ctypes.c_uint()
    luid = (ctypes.c_char * 8)()
    if cuda.cuInit(0):
        raise StudioError('Не удалось инициализировать CUDA для RTX Video.',409)
    if gpu_uuid:
        from .gpu_policy import UUID
        if not isinstance(gpu_uuid,str) or not UUID.fullmatch(gpu_uuid):
            raise StudioError('Некорректная GPU для RTX Video.',409)
        wanted=bytes.fromhex(gpu_uuid[4:].replace('-',''))
        count=ctypes.c_int()
        if cuda.cuDeviceGetCount(ctypes.byref(count)):
            raise StudioError('Не удалось получить видеокарты RTX Video.',409)
        matched=False
        for index in range(count.value):
            raw=(ctypes.c_ubyte*16)()
            if not cuda.cuDeviceGet(ctypes.byref(device),index) and not cuda.cuDeviceGetUuid(ctypes.byref(raw),device) and bytes(raw)==wanted:
                matched=True;break
        if not matched:
            raise StudioError('Выбранная видеокарта недоступна для RTX Video.',409)
    elif cuda.cuDeviceGet(ctypes.byref(device), ordinal):
        raise StudioError('Не удалось выбрать NVIDIA для RTX Video.',409)
    if cuda.cuDeviceGetLuid(luid, ctypes.byref(mask), device):
        raise StudioError('Не удалось сопоставить выбранную NVIDIA с DirectX-адаптером.', 409)
    return bytes(luid).hex()


def probe_vsr(root, *, ordinal=0, gpu_uuid=None, cancelled=None, timeout=15):
    folder = verify_runtime(root)
    luid = cuda_luid(ordinal, gpu_uuid=gpu_uuid) if gpu_uuid else cuda_luid(ordinal)
    worker,cwd = worker_paths(folder)
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    process = subprocess.Popen([worker, '--probe', '--gpu-luid', luid],
                               cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               creationflags=flags)
    try:
        deadline = time.monotonic() + timeout
        partial_error = b''
        while True:
            if cancelled and cancelled():
                raise StudioError('Проверка RTX Video остановлена.', 409)
            if time.monotonic() > deadline:
                detail = partial_error.decode('utf8','replace')[-1200:]
                raise StudioError('Проверка RTX Video превысила время ожидания. ' + detail, 409)
            try:
                stdout, stderr = process.communicate(timeout=.2)
                break
            except subprocess.TimeoutExpired as exc:
                partial_error = exc.stderr or partial_error
                continue
        try:
            data = json.loads(stdout)
        except ValueError as exc:
            raise StudioError('RTX Video вернул повреждённый ответ: ' + stderr.decode('utf8','replace')[-500:],409) from exc
        if process.returncode or data.get('error') or data.get('protocol_version') != VERSION:
            raise StudioError('RTX Video недоступен: ' + str(data.get('error') or stderr.decode('utf8','replace')[-500:]),409)
        if not data.get('vsr', {}).get('available'):
            raise StudioError('RTX Video Super Resolution недоступен на выбранной видеокарте.',409)
        return {'luid':luid, 'capabilities':data}
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
        process.stdout.close()
        process.stderr.close()


class RTXSession:
    """One cancellable VSR session for the selected short clip."""
    def __init__(self, root, input_width, input_height, output_width, output_height,
                 luid, *, quality=4, cancelled=None, timeout=15):
        if quality not in (1,2,3,4) or min(input_width,input_height,output_width,output_height) < 2:
            raise StudioError('Неверные параметры RTX-апскейла.',409)
        if max(output_width,output_height) > 16384 or output_width < input_width or output_height < input_height:
            raise StudioError('RTX-апскейл должен увеличить кадр до допустимого размера.',409)
        folder = verify_runtime(root)
        worker,cwd = worker_paths(folder)
        self.cancelled, self.timeout = cancelled, timeout
        self.input_bytes = input_width * input_height * 4
        self.output_bytes = output_width * output_height * 4
        self.logs = deque(maxlen=100)
        self.done = threading.Event()
        self.deadline = time.monotonic() + timeout
        self.timed_out = False
        self.index = 0
        self.closed = False
        self.process = subprocess.Popen([worker, '--serve', '--gpu-luid', luid],
                                        cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, bufsize=0,
                                        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        self.reader = threading.Thread(target=self._drain,daemon=True)
        self.guard = threading.Thread(target=self._watchdog,daemon=True)
        self.reader.start(); self.guard.start()
        try:
            self._write(struct.pack('<15I', MAGIC,VERSION,input_width,input_height,output_width,output_height,
                                    1,1,1,quality,0,100,100,50,1000))
            response = struct.unpack('<5I',self._read(20))
            if response != (MAGIC,0,VERSION,self.input_bytes,self.output_bytes):
                raise StudioError('RTX Video вернул несовместимый протокол.',409)
            self.deadline = float('inf')
        except BaseException:
            self.close(abort=True)
            raise

    def _drain(self):
        for raw in iter(self.process.stderr.readline,b''):
            line = raw.decode('utf8','replace').rstrip()
            if line:self.logs.append(line)

    def _watchdog(self):
        while not self.done.wait(.2):
            if self.cancelled and self.cancelled():
                self.process.kill()
                break
            if time.monotonic() > self.deadline:
                self.timed_out = True
                self.process.kill()
                break

    def _error(self):
        if self.cancelled and self.cancelled():
            raise StudioError('RTX-апскейл остановлен.',409)
        why = 'превысил время ожидания' if self.timed_out else 'неожиданно завершился'
        raise StudioError('RTX Video ' + why + ': ' + '\n'.join(self.logs)[-1000:],409)

    def _write(self, data):
        view = memoryview(data).cast('B')
        while view:
            try: count = self.process.stdin.write(view)
            except (OSError, ValueError): self._error()
            if not count:self._error()
            view = view[count:]

    def _read(self, count):
        data = bytearray(count)
        view = memoryview(data)
        while view:
            try: read = self.process.stdout.readinto(view)
            except (OSError,ValueError): self._error()
            if not read:self._error()
            view = view[read:]
        return data

    def process_frame(self, rgba):
        if self.closed or len(rgba) != self.input_bytes:
            raise StudioError('RTX Video получил неверный кадр.',409)
        if self.cancelled and self.cancelled():
            raise StudioError('RTX-апскейл остановлен.',409)
        self.deadline = time.monotonic() + self.timeout
        try:
            self._write(struct.pack('<3I',FRAME,self.index,self.input_bytes))
            self._write(rgba)
            magic,index,status,size,vsr,hdr = struct.unpack('<6I',self._read(24))
            if (magic,index,status,size) != (FRAME,self.index,0,self.output_bytes):
                raise StudioError(f'RTX Video не обработал кадр: VSR=0x{vsr:08X}, HDR=0x{hdr:08X}',409)
            pixels = self._read(size)
            self.index += 1
            return pixels
        finally:
            self.deadline = float('inf')

    def close(self, *, abort=False):
        if self.closed:return
        self.closed = True
        self.done.set()
        if abort and self.process.poll() is None:
            self.process.terminate()
        try:
            self.process.stdin.close()
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill(); self.process.wait(timeout=5)
        finally:
            self.reader.join(timeout=1)
            self.guard.join(timeout=1)
            self.process.stdout.close()
            self.process.stderr.close()
        if not abort and self.process.returncode:
            raise StudioError('RTX Video завершился с ошибкой: ' + '\n'.join(self.logs)[-1000:],409)

    def __enter__(self):return self
    def __exit__(self,kind,*_):self.close(abort=kind is not None)
