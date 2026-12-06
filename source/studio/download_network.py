"""Per-transfer Windows route selection. Never edit routes or global sockets."""
import ctypes as c
import http.client
import os
import socket
import threading
import urllib.request

_local = threading.local()


class Address(c.Structure):
    _fields_ = [('alignment', c.c_uint64), ('next', c.c_void_p),
                ('address', c.c_void_p), ('length', c.c_int)]


class Adapter(c.Structure):
    # IP_ADAPTER_ADDRESSES_LH up to FirstGatewayAddress, Windows x64.
    _fields_ = [('length', c.c_uint32), ('index', c.c_uint32),
                *[(k, c.c_void_p) for k in ('next', 'name', 'unicast', 'anycast',
                  'multicast', 'dns', 'suffix', 'description', 'friendly')],
                ('mac', c.c_byte * 8), ('mac_len', c.c_uint32), ('flags', c.c_uint32),
                ('mtu', c.c_uint32), ('kind', c.c_uint32), ('up', c.c_uint32),
                ('v6index', c.c_uint32), ('zones', c.c_uint32 * 16), ('prefix', c.c_void_p),
                ('tx', c.c_uint64), ('rx', c.c_uint64), ('wins', c.c_void_p), ('gateway', c.c_void_p)]


def _ips(ptr):
    while ptr:
        item = Address.from_address(ptr)
        if item.address and item.length >= 8 and c.c_ushort.from_address(item.address).value == socket.AF_INET:
            ip = socket.inet_ntoa(c.string_at(item.address + 4, 4))
            if ip != '0.0.0.0' and not ip.startswith('169.254.'):
                yield ip
        ptr = item.next


def interfaces():
    if os.name != 'nt':
        return ()
    size = c.c_ulong(16384)
    for _ in range(3):
        buf = c.create_string_buffer(size.value)
        result = c.windll.iphlpapi.GetAdaptersAddresses(socket.AF_INET, 0x80, None, buf, c.byref(size))
        if result != 111:
            break
    if result == 232:
        return ()
    if result:
        raise OSError(result, 'GetAdaptersAddresses')
    ptr, rows = c.addressof(buf), []
    while ptr:
        nic = Adapter.from_address(ptr)
        if nic.up == 1 and nic.kind != 24 and nic.length >= c.sizeof(Adapter):
            gateways = tuple(sorted(_ips(nic.gateway)))
            for ip in _ips(nic.unicast):
                rows.append((nic.index, nic.kind, ip, gateways))
        ptr = nic.next
    return tuple(sorted(rows))


class Route:
    """Try wired when both links are present. Roll back a losing trial."""
    def __init__(self):
        self.links = None
        self.choice = (None, ())
        self.rate = self.last = self.total = 0
        self.trial = None

    def poll(self, now, total):
        if self.links is not None and now - self.last < 1.2:
            return False
        try:
            links = interfaces()
        except OSError:
            return False
        delta = max(0, total - self.total)
        rate = delta / max(.01, now - self.last)
        self.last, self.total = now, total
        changed = self.links is not None and self.links != links
        if links != self.links:
            self.links = links
            wifi = next((ip for _, k, ip, gw in links if k == 71 and gw), None)
            cable = next((ip for _, k, ip, gw in links if k == 6 and gw), None)
            physical = tuple(ip for _, k, ip, gw in links if k in (6, 71) and gw)
            self.choice = (cable if wifi else None, physical)
            self.trial = (now, total, self.rate, wifi) if cable and wifi else None
        elif self.trial and now - self.trial[0] >= 10:
            start, initial, baseline, wifi = self.trial
            self.trial = None
            speed = (total - initial) / (now - start)
            if speed <= 0 or speed < baseline * .65:
                self.choice = (wifi, self.choice[1])
                changed = True
        self.rate = .7 * self.rate + .3 * rate if self.rate else rate
        return changed


def use_route(route):
    _local.route = route


def _connect(address, timeout, source_address=None, **kwargs):
    route = getattr(_local, 'route', None)
    preferred, physical = route.choice if route else (None, ())
    if preferred and not source_address:
        try:
            # Check the actual destination, including each redirect. A VPN or
            # nonphysical route retains the OS choice. UDP connect sends no data.
            remote = socket.getaddrinfo(*address, type=socket.SOCK_STREAM)[0]
            if remote[0] == socket.AF_INET:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                    probe.connect(remote[4])
                    if probe.getsockname()[0] in physical:
                        return socket.create_connection(remote[4], min(timeout, 4), (preferred, 0), **kwargs)
        except OSError:
            pass
    return socket.create_connection(address, timeout, source_address, **kwargs)


class _HTTPS(http.client.HTTPSConnection):
    def connect(self):
        if not self._tunnel_host:
            self._create_connection = _connect
        super().connect()
        self.sock.settimeout(self.timeout)


class DownloadHTTPS(urllib.request.HTTPSHandler):
    def https_open(self, req):
        if req.has_proxy() or getattr(req, '_tunnel_host', None):
            return super().https_open(req)
        return self.do_open(_HTTPS, req, context=self._context)

