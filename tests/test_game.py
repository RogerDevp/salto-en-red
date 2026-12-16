import socket
import threading
import unittest

from game import player_color
from network import encode, messages
from server import Server
from world import COINS, GOAL, SPAWNS, World


class PhysicsTests(unittest.TestCase):
    def test_landing_jump_and_respawn(self):
        world = World()
        world.add(0)
        for _ in range(60):
            world.step({}, 1 / 60)
        p = world.players[0]
        self.assertEqual(p['y'], 560)
        self.assertTrue(p['grounded'])
        world.step({0: {'jump': True}}, 1 / 60)
        self.assertLess(p['y'], 560)
        p.update(x=390, y=730)
        world.step({}, 1 / 60)
        self.assertEqual(p['deaths'], 1)
        self.assertEqual(p['x'], SPAWNS[0][0])

    def test_coin_collected_once_and_victory_reset(self):
        world = World()
        world.add(0)
        p = world.players[0]
        p.update(x=COINS[0][0], y=COINS[0][1] - 10)
        world.step({}, 1 / 60)
        world.step({}, 1 / 60)
        self.assertEqual(p['score'], 1)
        self.assertNotIn(0, world.coins)
        p.update(x=GOAL[0], y=GOAL[1])
        world.step({}, 1 / 60)
        self.assertEqual(world.winner, 0)
        world.reset()
        self.assertIsNone(world.winner)
        self.assertEqual(len(world.coins), len(COINS))
        self.assertEqual(world.players[0]['score'], 0)

    def test_many_players_spawns_and_colors(self):
        world = World()
        for pid in range(10):
            world.add(pid)
            self.assertEqual(len(player_color(pid)), 3)
        world.step({pid: {'right': True} for pid in range(10)}, 1 / 60)
        snap = world.snapshot()
        self.assertEqual([p['id'] for p in snap['players']], list(range(10)))


class ProtocolTests(unittest.TestCase):
    def test_fragmented_and_grouped_messages(self):
        left, right = socket.socketpair()
        try:
            data = encode({'type': 'input', 'left': True}) + encode({'type': 'restart'})
            right.sendall(data[:7])
            right.sendall(data[7:])
            right.shutdown(socket.SHUT_WR)
            self.assertEqual(list(messages(left)), [dict(type='input', left=True), dict(type='restart')])
        finally:
            left.close()
            right.close()

    def test_multiple_clients_capacity_and_disconnect(self):
        server = Server('127.0.0.1', 0, max_players=4)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        sockets = []
        try:
            streams = []
            for pid in range(4):
                sock = socket.create_connection(server.listener.getsockname(), timeout=2)
                sockets.append(sock)
                stream = messages(sock)
                self.assertEqual(next(stream), dict(type='welcome', id=pid))
                streams.append(stream)
            sockets[0].sendall(encode(dict(type='input', right=True)))
            for stream in streams:
                for _ in range(40):
                    state = next(stream)
                    if len(state['players']) == 4 and state['players'][0]['x'] > SPAWNS[0][0]:
                        self.assertEqual(state['max_players'], 4)
                        break
                else:
                    self.fail('Los clientes no recibieron el movimiento compartido')

            fifth = socket.create_connection(server.listener.getsockname(), timeout=2)
            sockets.append(fifth)
            self.assertEqual(next(messages(fifth))['type'], 'error')

            # Desconectar a un jugador no reinicia a los demás.
            sockets[3].close()
            for _ in range(40):
                state = next(streams[0])
                if len(state['players']) == 3:
                    self.assertGreater(state['players'][0]['x'], SPAWNS[0][0])
                    break
            else:
                self.fail('La desconexión de un jugador no se reflejó en los demás')
        finally:
            for sock in sockets:
                sock.close()
            server.stop.set()
            thread.join(timeout=3)
            self.assertFalse(thread.is_alive())


if __name__ == '__main__':
    unittest.main()
