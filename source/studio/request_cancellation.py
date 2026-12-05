"""Cancel only this HTTP request, including a blocked header/body read."""
import http.client
import socket
import threading
import urllib.request

from .storage import StudioError


class RequestCancellation:
    def __init__(self, cancelled):
        self.cancelled = cancelled
        self.done = threading.Event()
        self.lock = threading.Lock()
        self.sockets = []
        owner = self

        class HTTPHandler(urllib.request.HTTPHandler):
            def http_open(self, request):
                return self.do_open(owner.connection(http.client.HTTPConnection), request)

        class HTTPSHandler(urllib.request.HTTPSHandler):
            def https_open(self, request):
                return self.do_open(owner.connection(http.client.HTTPSConnection), request,
                                    context=self._context)

        self.handlers = [HTTPHandler(), HTTPSHandler()]

    def check(self):
        if self.cancelled():
            raise StudioError('Задание отменено. Соединение со сценаристом закрыто.', 409)

    def track(self, sock):
        if sock is not None:
            with self.lock:
                self.sockets.append(sock)
            if self.cancelled():
                self.disconnect()
        self.check()

    def connection(self, kind):
        def create(*args, **kwargs):
            self.check()
            connection = kind(*args, **kwargs)
            connect = connection.connect
            create_socket = connection._create_connection

            def owned_socket(*args, **kwargs):
                sock = create_socket(*args, **kwargs)
                self.track(sock)
                return sock

            def owned_connect():
                timeout = connection.timeout
                connection.timeout = min(timeout, 5)
                try:
                    connect()
                    self.track(connection.sock)
                    connection.sock.settimeout(timeout)
                finally:
                    connection.timeout = timeout

            connection._create_connection = owned_socket
            connection.connect = owned_connect
            return connection
        return create

    def disconnect(self):
        # shutdown interrupts read() even while urllib's makefile owns the FD.
        # Closing another provider's process or issuing a global interrupt is forbidden.
        with self.lock:
            for sock in self.sockets:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def watch(self):
        while not self.done.wait(.05):
            if self.cancelled():
                self.disconnect()

    def __enter__(self):
        self.check()
        self.worker = threading.Thread(target=self.watch, daemon=True, name='studio-http-cancel')
        self.worker.start()
        return self

    def __exit__(self, *args):
        self.done.set()
        self.worker.join()
