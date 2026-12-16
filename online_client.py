"""Cliente online (HTTP + WebSocket) compatible con el servidor en Render."""
import json
import os
import pathlib
import queue
import socket
import threading
import urllib.error
import urllib.request
from urllib.parse import urlparse

from websockets.exceptions import WebSocketException
from websockets.sync.client import connect as ws_connect

from rooms import ALPHABET
from world import DEFAULT_MAX_PLAYERS

URL_CACHE_FILE = pathlib.Path(__file__).with_name('.online_url')


def normalize_server_urls(raw):
    """Convierte una URL de Render/local en (http_base, ws_url)."""
    text = (raw or '').strip().rstrip('/')
    if not text:
        raise ValueError('Escribe la URL del servidor online (ej: https://salto-en-red.onrender.com).')
    if '://' not in text:
        scheme = 'http' if text.startswith(('localhost', '127.', '192.168.', '10.')) else 'https'
        text = f'{scheme}://{text}'
    parsed = urlparse(text)
    if parsed.scheme not in ('http', 'https', 'ws', 'wss') or not parsed.netloc:
        raise ValueError('URL de servidor inválida. Ejemplo: https://salto-en-red.onrender.com')
    secure = parsed.scheme in ('https', 'wss')
    http_scheme = 'https' if secure else 'http'
    ws_scheme = 'wss' if secure else 'ws'
    base_path = parsed.path.rstrip('/')
    if base_path.endswith('/ws'):
        base_path = base_path[:-3]
    http_base = f'{http_scheme}://{parsed.netloc}{base_path}'
    ws_url = f'{ws_scheme}://{parsed.netloc}{base_path}/ws'
    return http_base, ws_url


def load_saved_url():
    env_url = os.environ.get('SALTO_ONLINE_URL', '').strip()
    if env_url:
        return env_url
    try:
        if URL_CACHE_FILE.is_file():
            return URL_CACHE_FILE.read_text(encoding='utf-8').strip()
    except OSError:
        pass
    return ''


def save_url(url):
    try:
        URL_CACHE_FILE.write_text(url.strip(), encoding='utf-8')
    except OSError:
        pass


class OnlineRoomInfo:
    def __init__(self, code, players=0, max_players=DEFAULT_MAX_PLAYERS, host_name='Online'):
        self.code = code
        self.players = players
        self.max_players = max_players
        self.host_name = host_name or 'Online'

    @property
    def is_full(self):
        return self.players >= self.max_players


class OnlineSession:
    def __init__(self, server_url, action='create', code=None, host_name=None):
        self.mode = 'online'
        self.server_url = server_url
        self.action = action
        self.code = code
        self.host_name = host_name or (socket.gethostname() or 'Pygame')[:24]
        self.host = None
        self.port = None
        self.lan_ip = None

    def close(self):
        pass


def fetch_online_rooms(server_url, timeout=4):
    http_base, _ = normalize_server_urls(server_url)
    req = urllib.request.Request(f'{http_base}/api/rooms', headers={'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode('utf-8'))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise OSError(f'No se pudo consultar el servidor online: {exc}') from exc

    rooms = []
    for item in data.get('rooms', []):
        if not isinstance(item, dict):
            continue
        code = str(item.get('code', '')).upper()
        if len(code) != 6 or any(c not in ALPHABET for c in code):
            continue
        players = item.get('players', 0)
        max_players = item.get('max_players', DEFAULT_MAX_PLAYERS)
        host_name = str(item.get('host_name', 'Online'))[:24]
        rooms.append(OnlineRoomInfo(
            code=code,
            players=players if type(players) is int else 0,
            max_players=max_players if type(max_players) is int and max_players > 0 else DEFAULT_MAX_PLAYERS,
            host_name=host_name,
        ))
    return rooms


class WebSocketClient:
    """Cliente WebSocket con la misma interfaz que game.Client (cola segura + hilo receptor)."""

    def __init__(self, server_url, action='join', code=None, host_name=None, timeout=15):
        _, ws_url = normalize_server_urls(server_url)
        if action == 'join':
            code = (code or '').strip().upper()
            if len(code) != 6 or any(c not in ALPHABET for c in code):
                raise ValueError('El código de sala online debe tener 6 caracteres válidos.')
        try:
            self.ws = ws_connect(ws_url, open_timeout=timeout, close_timeout=2, max_size=8192)
        except (OSError, WebSocketException, TimeoutError) as exc:
            raise OSError(f'No se pudo conectar al servidor online ({ws_url}): {exc}') from exc

        self._send_lock = threading.Lock()
        self.inbox = queue.Queue(maxsize=16)
        self.closed = threading.Event()
        if action == 'create':
            hello = dict(type='create', host_name=(host_name or socket.gethostname() or 'Pygame')[:24])
        else:
            hello = dict(type='join', code=code)
        self.send(hello)
        threading.Thread(target=self.receive, daemon=True).start()

    def post(self, msg):
        try:
            self.inbox.put_nowait(msg)
        except queue.Full:
            try:
                self.inbox.get_nowait()
            except queue.Empty:
                pass
            self.inbox.put_nowait(msg)

    def receive(self):
        try:
            for raw in self.ws:
                if isinstance(raw, bytes):
                    raw = raw.decode('utf-8', errors='replace')
                msg = json.loads(raw)
                if isinstance(msg, dict):
                    self.post(msg)
        except (OSError, WebSocketException, ValueError, UnicodeError):
            pass
        finally:
            self.post(dict(type='disconnected'))

    def send(self, msg):
        payload = json.dumps(msg, separators=(',', ':'), allow_nan=False)
        try:
            with self._send_lock:
                self.ws.send(payload)
        except (OSError, WebSocketException):
            self.post(dict(type='disconnected'))

    def close(self):
        self.closed.set()
        try:
            self.ws.close()
        except (OSError, WebSocketException):
            pass
