import socket
import unittest

from network import encode, messages
from rooms import create_room, discover_rooms, find_room


class RoomTests(unittest.TestCase):
    def test_discovery_auth_capacity_and_isolation(self):
        room = create_room(max_players=4)
        other = create_room(max_players=4)
        sockets = []

        def connect(session, code):
            sock = socket.create_connection((session.host, session.port), timeout=2)
            sockets.append(sock)
            sock.sendall(encode(dict(type='join', code=code)))
            return messages(sock)

        try:
            listed = {info.code: info for info in discover_rooms(timeout=0.5)}
            self.assertIn(room.code, listed)
            self.assertIn(other.code, listed)
            self.assertEqual(listed[room.code].max_players, 4)

            found = find_room(room.code, timeout=1)
            self.assertEqual(found.port, room.port)
            self.assertEqual(find_room(other.code, timeout=1).port, other.port)
            wrong = next(connect(found, 'WRONG1'))
            self.assertEqual(wrong['type'], 'error')
            for pid in range(4):
                self.assertEqual(next(connect(found, room.code)), dict(type='welcome', id=pid))
            self.assertEqual(next(connect(found, room.code))['type'], 'error')

            updated = {info.code: info for info in discover_rooms(timeout=0.5)}
            self.assertEqual(updated[room.code].players, 4)
            self.assertTrue(updated[room.code].is_full)

            # Otra sala conserva su propia plaza de jugador 1.
            self.assertEqual(next(connect(other, other.code)), dict(type='welcome', id=0))
        finally:
            for sock in sockets:
                sock.close()
            room.close()
            other.close()
        self.assertFalse(room.thread.is_alive())
        self.assertFalse(other.thread.is_alive())

    def test_direct_target_and_invalid_code(self):
        direct = find_room('192.168.1.25:43210#ABCDEF')
        self.assertEqual((direct.host, direct.port, direct.code), ('192.168.1.25', 43210, 'ABCDEF'))
        direct_no_code = find_room('192.168.1.25:5000')
        self.assertEqual((direct_no_code.host, direct_no_code.port, direct_no_code.code), ('192.168.1.25', 5000, None))
        with self.assertRaises(ValueError):
            find_room('ABC')
        with self.assertRaises(ValueError):
            find_room('192.168.1.25:99999')
        with self.assertRaisesRegex(ValueError, 'No encontramos'):
            find_room('AAAAAA', timeout=.25)
