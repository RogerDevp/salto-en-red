"""Servidor TCP: un hilo por cliente y simulación fija a 60 Hz."""
import argparse
import socket
import threading
import time

from network import encode, messages
from world import DEFAULT_MAX_PLAYERS, World


class Server:
    def __init__(self, host='0.0.0.0', port=5000, room_code=None, max_players=DEFAULT_MAX_PLAYERS):
        if max_players < 1:
            raise ValueError('max_players debe ser al menos 1')
        self.room_code = room_code
        self.max_players = max_players
        self.world = World()
        self.inputs = {}
        self.clients = {}
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind((host, port))
        self.listener.listen(max(8, self.max_players * 2))
        self.listener.settimeout(.5)

    def player_count(self):
        with self.lock:
            return len(self.clients)

    def accept_loop(self):
        while not self.stop.is_set():
            try:
                conn, addr = self.listener.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            conn.settimeout(3)
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            threading.Thread(target=self.register, args=(conn, addr), daemon=True).start()

    def register(self, conn, addr):
        stream = messages(conn)
        try:
            if self.room_code is not None:
                hello = next(stream)
                if hello.get('type') != 'join' or hello.get('code') != self.room_code:
                    conn.sendall(encode(dict(type='error', message='Código de sala incorrecto.')))
                    conn.close()
                    return
            with self.lock:
                pid = next((i for i in range(self.max_players) if i not in self.clients), None)
                if self.stop.is_set():
                    conn.close()
                    return
                if pid is not None:
                    self.clients[pid] = conn
                    self.world.add(pid)
                    self.inputs[pid] = {}
            if pid is None:
                conn.sendall(encode(dict(
                    type='error',
                    message=f'La sala está llena (máximo {self.max_players} jugadores).',
                )))
                conn.close()
                return
            conn.settimeout(10)
            print(f'Jugador {pid + 1} conectado: {addr}', flush=True)
            self.client_loop(pid, conn, stream)
        except (OSError, ValueError, UnicodeError, StopIteration):
            conn.close()

    def client_loop(self, pid, conn, stream):
        try:
            # Solo este hilo escribe al socket: saludo y estados no se entremezclan.
            conn.sendall(encode(dict(type='welcome', id=pid)))
            threading.Thread(target=self.receive_loop, args=(pid, conn, stream), daemon=True).start()
            while not self.stop.is_set():
                with self.lock:
                    if self.clients.get(pid) is not conn:
                        break
                    state = self.world.snapshot()
                    state['max_players'] = self.max_players
                    payload = encode(state)
                conn.sendall(payload)
                self.stop.wait(1 / 30)
        except (OSError, ValueError):
            pass
        finally:
            self.disconnect(pid, conn)

    def receive_loop(self, pid, conn, stream):
        try:
            for msg in stream:
                with self.lock:
                    if self.clients.get(pid) is not conn:
                        return
                    if msg.get('type') == 'input':
                        self.inputs[pid] = {k: msg.get(k) is True for k in ('left', 'right', 'jump')}
                    elif msg.get('type') == 'restart' and self.world.winner is not None:
                        self.world.reset()
                        self.inputs = {i: {} for i in self.clients}
        except (OSError, ValueError, UnicodeError):
            pass
        finally:
            self.disconnect(pid, conn)

    def disconnect(self, pid, conn):
        with self.lock:
            if self.clients.get(pid) is conn:
                del self.clients[pid]
                self.inputs.pop(pid, None)
                self.world.players.pop(pid, None)
                # Reiniciar solo cuando la sala queda vacía para no interrumpir a los demás.
                if not self.clients:
                    self.world.reset()
                print(f'Jugador {pid + 1} desconectado', flush=True)
        try:
            conn.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        conn.close()

    def run(self):
        print(f'Servidor listo en {self.listener.getsockname()}. Ctrl+C para salir.', flush=True)
        threading.Thread(target=self.accept_loop, daemon=True).start()
        try:
            deadline = time.monotonic()
            while not self.stop.is_set():
                with self.lock:
                    self.world.step(self.inputs, 1 / 60)
                deadline += 1 / 60
                delay = deadline - time.monotonic()
                if delay < -.25:
                    deadline = time.monotonic()
                self.stop.wait(max(0, delay))
        except KeyboardInterrupt:
            pass
        finally:
            self.stop.set()
            self.listener.close()
            with self.lock:
                clients = list(self.clients.items())
            for pid, conn in clients:
                self.disconnect(pid, conn)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Servidor de Salto en Red')
    parser.add_argument('--host', default='0.0.0.0')
    parser.add_argument('--port', type=int, default=5000)
    parser.add_argument('--max-players', type=int, default=DEFAULT_MAX_PLAYERS)
    args = parser.parse_args()
    Server(args.host, args.port, max_players=args.max_players).run()
