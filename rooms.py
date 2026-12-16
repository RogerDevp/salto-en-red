"""Descubrimiento automático UDP (broadcast de subred + multicast) en LAN. El juego continúa por TCP."""
import ipaddress
import json
import secrets
import socket
import struct
import threading
import time

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None

from server import Server
from world import DEFAULT_MAX_PLAYERS

DISCOVERY_PORT = 5001
MULTICAST_GROUP = '239.255.50.1'
MAGIC = 'salto-en-red-v1'
ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
_SIOCGIFBRDADDR = 0x8919


def get_local_ip():
    """Devuelve la IP LAN principal de esta computadora, o 127.0.0.1 si no hay red."""
    for probe in (('10.255.255.255', 1), ('8.8.8.8', 80)):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.connect(probe)
                ip = sock.getsockname()[0]
                if ip and not ip.startswith('127.'):
                    return ip
        except OSError:
            continue
    return '127.0.0.1'


def broadcast_targets():
    """Lista destinos UDP para alcanzar múltiples computadoras incluso con varias interfaces."""
    targets = []

    def add(ip):
        if ip and ip != '0.0.0.0' and ip not in targets:
            targets.append(ip)

    if fcntl is not None and hasattr(socket, 'if_nameindex'):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                for _, name in socket.if_nameindex():
                    try:
                        packed = struct.pack('256s', name[:15].encode())
                        res = fcntl.ioctl(sock.fileno(), _SIOCGIFBRDADDR, packed)
                        add(socket.inet_ntoa(res[20:24]))
                    except OSError:
                        continue
        except OSError:
            pass

    local_ip = get_local_ip()
    if local_ip != '127.0.0.1':
        try:
            net = ipaddress.IPv4Network(f'{local_ip}/24', strict=False)
            add(str(net.broadcast_address))
        except ValueError:
            pass

    add('255.255.255.255')
    add(MULTICAST_GROUP)
    add('127.0.0.1')
    return targets


def _prepare_discovery_sender(sock):
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    try:
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1)
    except OSError:
        pass


def _send_probe(sock, payload):
    for target in broadcast_targets():
        try:
            sock.sendto(payload, (target, DISCOVERY_PORT))
        except OSError:
            pass


class RoomInfo:
    def __init__(self, host, port, code, players=0, max_players=DEFAULT_MAX_PLAYERS, host_name=''):
        self.host = host
        self.port = port
        self.code = code
        self.players = players
        self.max_players = max_players
        self.host_name = host_name or host

    @property
    def is_full(self):
        return self.players >= self.max_players

    def to_session(self):
        return Session(self.host, self.port, self.code)


class Session:
    def __init__(self, host, port, code, server=None, advertiser=None, thread=None, lan_ip=None):
        self.host, self.port, self.code = host, port, code
        self.server, self.advertiser, self.thread = server, advertiser, thread
        self.lan_ip = lan_ip

    def close(self):
        if self.advertiser:
            self.advertiser.close()
        if self.server:
            self.server.stop.set()
            self.thread.join(timeout=3)


class Advertiser:
    def __init__(self, code, port, status_fn=None, max_players=DEFAULT_MAX_PLAYERS, host_name=None):
        self.code, self.port = code, port
        self.status_fn = status_fn or (lambda: 0)
        self.max_players = max_players
        self.host_name = (host_name or socket.gethostname() or 'Equipo')[:24]
        self.stop = threading.Event()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, 'SO_REUSEPORT'):
                try:
                    self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                except OSError:
                    pass
            self.sock.bind(('', DISCOVERY_PORT))
            self._join_multicast()
            self.sock.settimeout(.2)
        except OSError:
            self.sock.close()
            raise
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def _join_multicast(self):
        interfaces = ['0.0.0.0']
        local_ip = get_local_ip()
        if local_ip != '127.0.0.1':
            interfaces.append(local_ip)
        for iface in interfaces:
            try:
                mreq = struct.pack('4s4s', socket.inet_aton(MULTICAST_GROUP), socket.inet_aton(iface))
                self.sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
            except OSError:
                continue

    def _reply_payload(self):
        return json.dumps(dict(
            app=MAGIC,
            code=self.code,
            port=self.port,
            players=int(self.status_fn()),
            max_players=self.max_players,
            host_name=self.host_name,
        )).encode()

    def run(self):
        while not self.stop.is_set():
            try:
                data, addr = self.sock.recvfrom(1024)
                request = json.loads(data)
                if not isinstance(request, dict) or request.get('app') != MAGIC:
                    continue
                if request.get('code') == self.code or request.get('action') == 'discover':
                    self.sock.sendto(self._reply_payload(), addr)
            except (ValueError, UnicodeError):
                continue
            except socket.timeout:
                continue
            except OSError:
                break

    def close(self):
        self.stop.set()
        self.sock.close()
        self.thread.join(timeout=1)


def _parse_reply(data, addr):
    reply = json.loads(data)
    if not isinstance(reply, dict) or reply.get('app') != MAGIC:
        return None
    code = reply.get('code')
    port = reply.get('port')
    if not isinstance(code, str) or len(code) != 6 or any(c not in ALPHABET for c in code):
        return None
    if type(port) is not int or not (0 < port < 65536):
        return None
    players = reply.get('players', 0)
    max_players = reply.get('max_players', DEFAULT_MAX_PLAYERS)
    host_name = reply.get('host_name', '')
    if type(players) is not int or players < 0:
        players = 0
    if type(max_players) is not int or max_players < 1:
        max_players = DEFAULT_MAX_PLAYERS
    if not isinstance(host_name, str):
        host_name = ''
    return RoomInfo(addr[0], port, code, players, max_players, host_name[:24])


def parse_direct_target(raw):
    """Permite conexión directa manual como '192.168.1.10:43113' o '192.168.1.10:43113#CODIGO'."""
    text = raw.strip()
    if '.' not in text and ':' not in text:
        return None
    code = None
    if '#' in text:
        text, code_part = text.split('#', 1)
        code = code_part.strip().upper()
        if len(code) != 6 or any(c not in ALPHABET for c in code):
            raise ValueError('El código tras # debe tener 6 caracteres válidos.')
    if ':' in text:
        host, port_str = text.rsplit(':', 1)
        try:
            port = int(port_str)
        except ValueError as exc:
            raise ValueError('Puerto inválido. Usa el formato IP:puerto.') from exc
        if not (0 < port < 65536):
            raise ValueError('El puerto debe estar entre 1 y 65535.')
    else:
        host, port = text, 5000
    host = host.strip()
    if not host:
        raise ValueError('Escribe una dirección IP válida.')
    return Session(host, port, code)


def create_room(max_players=DEFAULT_MAX_PLAYERS):
    code = ''.join(secrets.choice(ALPHABET) for _ in range(6))
    server = Server('0.0.0.0', 0, room_code=code, max_players=max_players)
    port = server.listener.getsockname()[1]
    try:
        advertiser = Advertiser(code, port, status_fn=server.player_count, max_players=max_players)
    except OSError:
        server.listener.close()
        raise
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    return Session('127.0.0.1', port, code, server, advertiser, thread, lan_ip=get_local_ip())


def discover_rooms(timeout=0.6):
    """Busca automáticamente todas las salas activas en la red local."""
    query = json.dumps(dict(app=MAGIC, action='discover')).encode()
    found = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        _prepare_discovery_sender(sock)
        sock.settimeout(.15)
        deadline = time.monotonic() + timeout
        _send_probe(sock, query)
        resent = False
        while time.monotonic() < deadline:
            if not resent and deadline - time.monotonic() < timeout / 2:
                _send_probe(sock, query)
                resent = True
            try:
                data, addr = sock.recvfrom(1024)
                info = _parse_reply(data, addr)
                if info is None:
                    continue
                prev = found.get(info.code)
                # Preferir IP LAN frente a 127.0.0.1 cuando la misma sala responde por ambas vías.
                if prev is None or (prev.host.startswith('127.') and not info.host.startswith('127.')):
                    found[info.code] = info
                else:
                    prev.players = info.players
                    prev.max_players = info.max_players
            except socket.timeout:
                continue
            except (ValueError, UnicodeError):
                continue
    return sorted(found.values(), key=lambda r: (r.is_full, -r.players, r.code))


def find_room(code, timeout=3):
    direct = parse_direct_target(code)
    if direct is not None:
        return direct
    code = code.strip().upper()
    if len(code) != 6 or any(c not in ALPHABET for c in code):
        raise ValueError('Escribe un código de 6 caracteres o una dirección IP:puerto.')
    query = json.dumps(dict(app=MAGIC, code=code)).encode()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        _prepare_discovery_sender(sock)
        sock.settimeout(.2)
        deadline = time.monotonic() + timeout
        next_send = 0
        while time.monotonic() < deadline:
            if time.monotonic() >= next_send:
                _send_probe(sock, query)
                next_send = time.monotonic() + .5
            try:
                data, addr = sock.recvfrom(1024)
                info = _parse_reply(data, addr)
                if info is not None and info.code == code:
                    return info.to_session()
            except socket.timeout:
                continue
            except (ValueError, UnicodeError):
                continue
    raise ValueError('No encontramos esa sala. Revisa el código y la conexión Wi-Fi.')
