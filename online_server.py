"""Servidor online multi-sala (HTTP + WebSocket) listo para Render.

Sirve el cliente web en `/` y acepta conexiones WebSocket en `/ws` tanto desde
el navegador como desde el cliente Pygame, compartiendo la misma partida.
"""
import argparse
import asyncio
import json
import os
import pathlib
import secrets
import signal
import time

import websockets
from websockets.asyncio.server import serve
from websockets.datastructures import Headers
from websockets.http11 import Response

from world import COINS, DEFAULT_MAX_PLAYERS, GOAL, HEIGHT, PLATFORMS, PLAYER_H, PLAYER_W, WIDTH, World

ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
MAX_ROOMS = 50
MAX_MESSAGE_BYTES = 8192
WEB_INDEX = pathlib.Path(__file__).with_name('web') / 'index.html'


def world_metadata():
    return dict(
        width=WIDTH,
        height=HEIGHT,
        player_w=PLAYER_W,
        player_h=PLAYER_H,
        platforms=PLATFORMS,
        coins=COINS,
        goal=GOAL,
        default_max_players=DEFAULT_MAX_PLAYERS,
    )


def encode_json(data):
    return json.dumps(data, separators=(',', ':'), allow_nan=False)


class OnlineRoom:
    def __init__(self, code, max_players=DEFAULT_MAX_PLAYERS, host_name='Online'):
        self.code = code
        self.max_players = max_players
        self.host_name = (host_name or 'Online').strip()[:24] or 'Online'
        self.world = World()
        self.clients = {}
        self.inputs = {}
        self.created_at = time.monotonic()
        self.task = None

    def add_client(self, ws):
        pid = next((i for i in range(self.max_players) if i not in self.clients), None)
        if pid is None:
            return None
        self.clients[pid] = ws
        self.world.add(pid)
        self.inputs[pid] = {}
        return pid

    def remove_client(self, pid, ws):
        if self.clients.get(pid) is ws:
            del self.clients[pid]
            self.inputs.pop(pid, None)
            self.world.players.pop(pid, None)
            if not self.clients:
                self.world.reset()
            return True
        return False

    def info(self):
        return dict(
            code=self.code,
            players=len(self.clients),
            max_players=self.max_players,
            host_name=self.host_name,
        )

    def start(self):
        if self.task is None or self.task.done():
            self.task = asyncio.create_task(self.run_loop())

    def stop(self):
        if self.task and not self.task.done():
            self.task.cancel()

    async def run_loop(self):
        step = 1 / 60
        deadline = time.monotonic()
        tick = 0
        try:
            while self.clients:
                self.world.step(self.inputs, step)
                tick += 1
                if tick % 2 == 0 and self.clients:
                    state = self.world.snapshot()
                    state['max_players'] = self.max_players
                    websockets.broadcast(list(self.clients.values()), encode_json(state))
                deadline += step
                delay = deadline - time.monotonic()
                if delay < -0.25:
                    deadline = time.monotonic()
                    delay = 0
                await asyncio.sleep(max(0.0, delay))
        except asyncio.CancelledError:
            pass


class OnlineHub:
    def __init__(self, max_rooms=MAX_ROOMS):
        self.max_rooms = max_rooms
        self.rooms = {}

    def _new_code(self):
        for _ in range(100):
            code = ''.join(secrets.choice(ALPHABET) for _ in range(6))
            if code not in self.rooms:
                return code
        raise RuntimeError('No hay códigos de sala disponibles.')

    def create_room(self, ws, max_players=DEFAULT_MAX_PLAYERS, host_name='Online'):
        if len(self.rooms) >= self.max_rooms:
            return None, None, 'El servidor alcanzó el límite máximo de salas activas.'
        if type(max_players) is not int:
            max_players = DEFAULT_MAX_PLAYERS
        max_players = max(2, min(16, max_players))
        code = self._new_code()
        room = OnlineRoom(code, max_players=max_players, host_name=str(host_name or 'Online'))
        pid = room.add_client(ws)
        self.rooms[code] = room
        room.start()
        return room, pid, None

    def join_room(self, ws, code):
        code = str(code or '').strip().upper()
        if len(code) != 6 or any(c not in ALPHABET for c in code):
            return None, None, 'Código de sala inválido (debe tener 6 caracteres).'
        room = self.rooms.get(code)
        if room is None:
            return None, None, f'No existe ninguna sala online con código {code}.'
        pid = room.add_client(ws)
        if pid is None:
            return None, None, f'La sala {code} está llena (máximo {room.max_players} jugadores).'
        return room, pid, None

    def leave(self, room, pid, ws):
        if room is None or pid is None:
            return
        room.remove_client(pid, ws)
        if not room.clients:
            room.stop()
            if self.rooms.get(room.code) is room:
                del self.rooms[room.code]

    def list_rooms(self):
        items = [room.info() for room in self.rooms.values() if room.clients]
        items.sort(key=lambda r: (r['players'] >= r['max_players'], -r['players'], r['code']))
        return items

    def total_players(self):
        return sum(len(room.clients) for room in self.rooms.values())

    def close_all(self):
        for room in list(self.rooms.values()):
            room.stop()
        self.rooms.clear()


def _http_response(status, reason, body, content_type):
    if isinstance(body, str):
        body = body.encode('utf-8')
    headers = Headers([
        ('Content-Type', content_type),
        ('Content-Length', str(len(body))),
        ('Access-Control-Allow-Origin', '*'),
        ('Cache-Control', 'no-store'),
    ])
    return Response(status, reason, headers, body)


def make_process_request(hub):
    html_cache = None

    def load_html():
        nonlocal html_cache
        if WEB_INDEX.is_file():
            return WEB_INDEX.read_bytes()
        if html_cache is None:
            html_cache = b'<h1>Salto en Red</h1><p>Servidor online activo.</p>'
        return html_cache

    def process_request(connection, request):
        path = request.path.split('?', 1)[0]
        if path == '/ws':
            if request.headers.get('Upgrade', '').lower() == 'websocket':
                return None
            return _http_response(426, 'Upgrade Required', 'Usa WebSocket en /ws', 'text/plain; charset=utf-8')
        if path in ('/', '/index.html'):
            return _http_response(200, 'OK', load_html(), 'text/html; charset=utf-8')
        if path == '/health':
            payload = encode_json(dict(ok=True, rooms=len(hub.rooms), players=hub.total_players()))
            return _http_response(200, 'OK', payload, 'application/json; charset=utf-8')
        if path == '/api/rooms':
            payload = encode_json(dict(rooms=hub.list_rooms()))
            return _http_response(200, 'OK', payload, 'application/json; charset=utf-8')
        if path == '/api/world':
            return _http_response(200, 'OK', encode_json(world_metadata()), 'application/json; charset=utf-8')
        return _http_response(404, 'Not Found', 'No encontrado', 'text/plain; charset=utf-8')

    return process_request


def make_ws_handler(hub):
    async def handler(ws):
        room = None
        pid = None
        try:
            raw_hello = await asyncio.wait_for(ws.recv(), timeout=8)
            if not isinstance(raw_hello, str):
                await ws.send(encode_json(dict(type='error', message='Se esperaba un mensaje JSON.')))
                return
            hello = json.loads(raw_hello)
            if not isinstance(hello, dict):
                await ws.send(encode_json(dict(type='error', message='Mensaje inicial inválido.')))
                return

            kind = hello.get('type')
            if kind == 'list_rooms':
                await ws.send(encode_json(dict(type='rooms', rooms=hub.list_rooms())))
                return
            if kind == 'create':
                room, pid, err = hub.create_room(
                    ws,
                    max_players=hello.get('max_players', DEFAULT_MAX_PLAYERS),
                    host_name=hello.get('host_name', 'Online'),
                )
            elif kind == 'join':
                room, pid, err = hub.join_room(ws, hello.get('code'))
            else:
                err = 'Acción inicial no válida. Usa create o join.'

            if err:
                await ws.send(encode_json(dict(type='error', message=err)))
                return

            await ws.send(encode_json(dict(
                type='welcome',
                id=pid,
                code=room.code,
                max_players=room.max_players,
                world=world_metadata(),
            )))
            # Enviar un estado inicial inmediato sin esperar al próximo tick.
            initial_state = room.world.snapshot()
            initial_state['max_players'] = room.max_players
            await ws.send(encode_json(initial_state))

            async for raw in ws:
                if not isinstance(raw, str):
                    continue
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(msg, dict):
                    continue
                mtype = msg.get('type')
                if mtype == 'input':
                    room.inputs[pid] = {k: msg.get(k) is True for k in ('left', 'right', 'jump')}
                elif mtype == 'restart' and room.world.winner is not None:
                    room.world.reset()
                    room.inputs = {i: {} for i in room.clients}
        except (asyncio.TimeoutError, ValueError, websockets.ConnectionClosed):
            pass
        finally:
            hub.leave(room, pid, ws)

    return handler


def create_server(host='0.0.0.0', port=8000, hub=None):
    hub = hub or OnlineHub()
    return serve(
        make_ws_handler(hub),
        host,
        port,
        process_request=make_process_request(hub),
        max_size=MAX_MESSAGE_BYTES,
        ping_interval=20,
        ping_timeout=20,
    )


async def run_forever(host='0.0.0.0', port=8000):
    hub = OnlineHub()
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass
    async with create_server(host, port, hub=hub):
        print(f'Servidor online Salto en Red escuchando en http://{host}:{port}', flush=True)
        await stop_event.wait()
    hub.close_all()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Servidor online HTTP + WebSocket de Salto en Red')
    parser.add_argument('--host', default='0.0.0.0')
    parser.add_argument('--port', type=int, default=int(os.environ.get('PORT', '8000')))
    args = parser.parse_args()
    asyncio.run(run_forever(args.host, args.port))
