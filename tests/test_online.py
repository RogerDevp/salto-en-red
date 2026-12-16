import asyncio
import json
import queue
import threading
import time
import unittest
import urllib.request

from online_client import WebSocketClient, fetch_online_rooms, normalize_server_urls
from online_server import OnlineHub, create_server
from world import SPAWNS


class OnlineServerRunner:
    def __init__(self):
        self.hub = OnlineHub()
        self.port = None
        self.ready = threading.Event()
        self.loop = None
        self.stop_event = None
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        asyncio.run(self._serve())

    async def _serve(self):
        self.loop = asyncio.get_running_loop()
        self.stop_event = asyncio.Event()
        async with create_server('127.0.0.1', 0, hub=self.hub) as server:
            self.port = server.sockets[0].getsockname()[1]
            self.ready.set()
            await self.stop_event.wait()
        self.hub.close_all()

    def start(self):
        self.thread.start()
        assert self.ready.wait(timeout=5), 'El servidor online no inició a tiempo'
        return f'http://127.0.0.1:{self.port}'

    def stop(self):
        if self.loop and self.stop_event:
            self.loop.call_soon_threadsafe(self.stop_event.set)
        self.thread.join(timeout=5)


def wait_for_msg(client, predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            msg = client.inbox.get(timeout=0.1)
        except queue.Empty:
            continue
        if predicate(msg):
            return msg
    raise AssertionError('Tiempo agotado esperando mensaje WebSocket')


class OnlineTests(unittest.TestCase):
    def test_normalize_server_urls(self):
        self.assertEqual(
            normalize_server_urls('salto-en-red.onrender.com'),
            ('https://salto-en-red.onrender.com', 'wss://salto-en-red.onrender.com/ws'),
        )
        self.assertEqual(
            normalize_server_urls('http://localhost:8000/'),
            ('http://localhost:8000', 'ws://localhost:8000/ws'),
        )
        self.assertEqual(
            normalize_server_urls('wss://demo.onrender.com/ws'),
            ('https://demo.onrender.com', 'wss://demo.onrender.com/ws'),
        )
        with self.assertRaises(ValueError):
            normalize_server_urls('')

    def test_http_endpoints_multiplayer_and_cleanup(self):
        runner = OnlineServerRunner()
        base_url = runner.start()
        clients = []
        try:
            with urllib.request.urlopen(f'{base_url}/', timeout=3) as resp:
                html = resp.read().decode('utf-8')
                self.assertEqual(resp.status, 200)
                self.assertIn('SALTO EN RED', html)
                self.assertIn('<canvas', html)

            with urllib.request.urlopen(f'{base_url}/health', timeout=3) as resp:
                health = json.loads(resp.read().decode('utf-8'))
                self.assertTrue(health['ok'])

            host = WebSocketClient(base_url, action='create', host_name='PC-Host')
            clients.append(host)
            welcome0 = wait_for_msg(host, lambda m: m.get('type') == 'welcome')
            self.assertEqual(welcome0['id'], 0)
            code = welcome0['code']
            self.assertEqual(len(code), 6)

            rooms = fetch_online_rooms(base_url)
            self.assertEqual(len(rooms), 1)
            self.assertEqual(rooms[0].code, code)
            self.assertEqual(rooms[0].players, 1)

            guest1 = WebSocketClient(base_url, action='join', code=code)
            guest2 = WebSocketClient(base_url, action='join', code=code)
            clients.extend([guest1, guest2])
            self.assertEqual(wait_for_msg(guest1, lambda m: m.get('type') == 'welcome')['id'], 1)
            self.assertEqual(wait_for_msg(guest2, lambda m: m.get('type') == 'welcome')['id'], 2)

            self.assertEqual(fetch_online_rooms(base_url)[0].players, 3)

            host.send(dict(type='input', left=False, right=True, jump=False))
            moved = wait_for_msg(
                guest1,
                lambda m: m.get('type') == 'state'
                and len(m['players']) == 3
                and m['players'][0]['x'] > SPAWNS[0][0],
            )
            self.assertEqual(moved['max_players'], 8)

            # Sala inexistente devuelve error.
            missing = WebSocketClient(base_url, action='join', code='AAAAAA')
            clients.append(missing)
            err = wait_for_msg(missing, lambda m: m.get('type') == 'error')
            self.assertIn('No existe', err['message'])

            # Cerrar un invitado mantiene la sala viva para los demás.
            guest2.close()
            wait_for_msg(guest1, lambda m: m.get('type') == 'state' and len(m['players']) == 2)

            # Cerrar todos limpia la sala automáticamente.
            for c in clients:
                c.close()
            clients.clear()
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                if not fetch_online_rooms(base_url):
                    break
                time.sleep(0.05)
            self.assertEqual(fetch_online_rooms(base_url), [])
        finally:
            for c in clients:
                c.close()
            runner.stop()


if __name__ == '__main__':
    unittest.main()
