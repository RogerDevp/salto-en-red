"""Cliente Pygame (LAN TCP y Online WebSocket). El hilo receptor entrega estados mediante una cola segura."""
import argparse
import math
import queue
import socket
import threading

import pygame

from network import encode, messages
from world import COINS, DEFAULT_MAX_PLAYERS, GOAL, HEIGHT, PLATFORMS, PLAYER_H, PLAYER_W, WIDTH

COLORS = [
    (255, 113, 98),   # J1 Coral
    (93, 218, 255),   # J2 Celeste
    (118, 232, 152),  # J3 Menta
    (255, 214, 92),   # J4 Amarillo
    (192, 146, 255),  # J5 Lavanda
    (255, 164, 91),   # J6 Naranja
    (255, 130, 206),  # J7 Rosa
    (120, 240, 224),  # J8 Turquesa
]


def player_color(pid):
    return COLORS[pid % len(COLORS)]


class Client:
    def __init__(self, host, port, code=None):
        self.sock = socket.create_connection((host, port), timeout=4)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sock.settimeout(10)
        if code is not None:
            self.sock.sendall(encode(dict(type='join', code=code)))
        self.inbox = queue.Queue(maxsize=16)
        self.closed = threading.Event()
        threading.Thread(target=self.receive, daemon=True).start()

    def post(self, msg):
        # Si el render se retrasa, conservar los mensajes recientes.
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
            for msg in messages(self.sock):
                self.post(msg)
        except (OSError, ValueError, UnicodeError):
            pass
        finally:
            self.post(dict(type='disconnected'))

    def send(self, msg):
        try:
            self.sock.sendall(encode(msg))
        except OSError:
            self.post(dict(type='disconnected'))

    def close(self):
        self.closed.set()
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()


def run(host=None, port=5000, code=None, lan_ip=None, online_url=None, online_action='join', host_name=None):
    pygame.init()
    screen = pygame.display.set_mode((WIDTH, HEIGHT))
    pygame.display.set_caption('Salto en Red | Online' if online_url else 'Salto en Red | Pygame + threads')
    clock = pygame.time.Clock()
    font = pygame.font.SysFont('DejaVu Sans', 17)
    big = pygame.font.SysFont('DejaVu Sans', 34, bold=True)
    small = pygame.font.SysFont('DejaVu Sans', 13)

    def label(text, pos, color=(224, 235, 252), style=None):
        screen.blit((style or font).render(text, True, color), pos)

    client = None
    error = ''
    try:
        if online_url:
            from online_client import WebSocketClient
            client = WebSocketClient(online_url, action=online_action, code=code, host_name=host_name)
        else:
            client = Client(host, port, code)
    except (OSError, ValueError) as exc:
        error = f'No se pudo conectar: {exc}'
    pid = None
    state = dict(players=[], coins=list(range(len(COINS))), winner=None, max_players=DEFAULT_MAX_PLAYERS)
    connected = client is not None
    running = True
    send_elapsed = 0
    try:
        while running:
            dt = clock.tick(60) / 1000
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                if event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        running = False
                    if event.key == pygame.K_r and connected and state['winner'] is not None:
                        client.send(dict(type='restart'))
            if client:
                while True:
                    try:
                        msg = client.inbox.get_nowait()
                    except queue.Empty:
                        break
                    if msg.get('type') == 'welcome':
                        pid = msg['id']
                        if msg.get('code'):
                            code = msg['code']
                    elif msg.get('type') == 'state':
                        state = msg
                    elif msg.get('type') == 'error':
                        error = msg['message']
                    elif msg.get('type') == 'disconnected':
                        connected = False
                        error = error or 'Se perdió la conexión. Pulsa ESC para volver al menú.'
            send_elapsed += dt
            if connected and pid is not None and send_elapsed >= 1 / 60:
                keys = pygame.key.get_pressed()
                active = pygame.key.get_focused()
                client.send(dict(type='input',
                                 left=bool(active and (keys[pygame.K_a] or keys[pygame.K_LEFT])),
                                 right=bool(active and (keys[pygame.K_d] or keys[pygame.K_RIGHT])),
                                 jump=bool(active and (keys[pygame.K_SPACE] or keys[pygame.K_w] or keys[pygame.K_UP]))))
                send_elapsed = 0

            screen.fill((17, 25, 49))
            # Fondo y montañas hechos con primitivas: no necesita imágenes externas.
            for i in range(35):
                x, y = (i * 137 + 43) % WIDTH, (i * 61 + 105) % 460
                pygame.draw.circle(screen, (57, 73, 107), (x, y), 2)
            pygame.draw.circle(screen, (245, 221, 159), (890, 120), 35)
            for x, top in [(-100, 300), (180, 350), (480, 280), (750, 330)]:
                pygame.draw.polygon(screen, (26, 39, 66), [(x, 600), (x + 180, top), (x + 360, 600)])
            for x, y, w, h in PLATFORMS:
                pygame.draw.rect(screen, (48, 65, 87), (x, y, w, h), border_radius=5)
                pygame.draw.rect(screen, (87, 204, 157), (x, y, w, 5), border_radius=2)
            t = pygame.time.get_ticks() / 1000
            for index in state['coins']:
                x, y = COINS[index]
                y += int(math.sin(t * 3 + index) * 3)
                pygame.draw.circle(screen, (252, 197, 74), (x, y), 10)
                pygame.draw.circle(screen, (255, 234, 158), (x - 2, y - 2), 5, 2)
            gx, gy, _, gh = GOAL
            pygame.draw.line(screen, (228, 238, 250), (gx + 4, gy), (gx + 4, gy + gh), 4)
            pygame.draw.polygon(screen, (152, 139, 255), [(gx + 6, gy), (gx + 52, gy + 14), (gx + 6, gy + 29)])
            players = state['players']
            for p in players:
                x, y = round(p['x']), round(p['y'])
                color = player_color(p['id'])
                pygame.draw.rect(screen, color, (x, y, PLAYER_W, PLAYER_H), border_radius=8)
                pygame.draw.rect(screen, (33, 42, 63), (x + 5, y + 10, 20, 12), border_radius=4)
                pygame.draw.circle(screen, (255, 255, 255), (x + 19, y + 15), 3)
                label('TÚ' if p['id'] == pid else f"J{p['id'] + 1}", (x, y - 22), color, small)

            pygame.draw.rect(screen, (12, 19, 37), (0, 0, WIDTH, 86))
            label('SALTO EN RED', (24, 14), style=big)
            label('Llega primero a la bandera · recoge monedas en el camino', (25, 58), style=small)

            if len(players) <= 2:
                for idx, p in enumerate(players):
                    tag = f"J{p['id'] + 1} (TÚ)" if p['id'] == pid else f"J{p['id'] + 1}"
                    label(f"{tag}   {p['score']} monedas   {p['deaths']} caídas",
                          (520, 14 + 32 * idx), player_color(p['id']))
            else:
                for idx, p in enumerate(players[:8]):
                    col, row = idx % 4, idx // 4
                    sx = 420 + col * 142
                    sy = 12 + row * 36
                    color = player_color(p['id'])
                    pygame.draw.rect(screen, color, (sx, sy + 4, 10, 10), border_radius=3)
                    tag = 'TÚ' if p['id'] == pid else f"J{p['id'] + 1}"
                    label(f"{tag} {p['score']}m {p['deaths']}c", (sx + 16, sy), color, small)

            pygame.draw.rect(screen, (12, 19, 37), (0, 614, WIDTH, 26))
            label('A / D o ← / →  mover     ESPACIO saltar     R reiniciar al ganar     ESC salir', (24, 619), style=small)

            max_players = state.get('max_players', DEFAULT_MAX_PLAYERS)
            if code or online_url:
                prefix = 'ONLINE · ' if online_url else ''
                room_info = f'{prefix}SALA: {code or "..."}   ·   {len(players)}/{max_players} jugadores'
                if lan_ip and not lan_ip.startswith('127.'):
                    room_info += f'   ·   {lan_ip}:{port}'
                room_info += '   ·   ESC menú'
                label(room_info, (24, 94), COLORS[1], small)
            if len(players) == 1 and connected:
                wait_msg = (
                    'Puedes practicar. Comparte el código o la URL para que entren más jugadores…'
                    if online_url
                    else 'Puedes practicar. Esperando a otras computadoras en la red…'
                )
                label(wait_msg, (190 if online_url else 250, 118))

            if state['winner'] is not None or error:
                shade = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
                shade.fill((8, 13, 26, 210))
                screen.blit(shade, (0, 0))
                if error:
                    label('Sin conexión', (70, 250), style=big)
                    # Evita que los errores largos salgan de la ventana.
                    for i in range(0, len(error), 90):
                        label(error[i:i + 90], (70, 315 + (i // 90) * 28))
                    label('Pulsa ESC para volver e intentar otra vez.', (70, 410))
                else:
                    winner = state['winner']
                    win_text = f'¡Jugador {winner + 1} ganó!' + (' (¡TÚ!)' if winner == pid else '')
                    label(win_text, (270, 260), player_color(winner), big)
                    label('Pulsa R para jugar otra vez', (350, 325))
            pygame.display.flip()
    finally:
        if client:
            client.close()
        pygame.quit()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Salto en Red: cliente Pygame (LAN y Online)')
    parser.add_argument('--host', default=None, help='Conexión directa opcional a una IP LAN')
    parser.add_argument('--port', type=int, default=5000)
    parser.add_argument('--code', default=None, help='Código de sala opcional')
    parser.add_argument('--online', default=None, help='URL de servidor online (ej: https://salto-en-red.onrender.com)')
    args = parser.parse_args()
    if args.online:
        action = 'join' if args.code else 'create'
        run(online_url=args.online, online_action=action, code=args.code)
    elif args.host:
        run(args.host, args.port, args.code)
    else:
        from lobby import choose_room
        while True:
            session = choose_room()
            if session is None:
                break
            try:
                if getattr(session, 'mode', None) == 'online':
                    run(
                        online_url=session.server_url,
                        online_action=session.action,
                        code=session.code,
                        host_name=session.host_name,
                    )
                else:
                    run(session.host, session.port, session.code, session.lan_ip)
            finally:
                session.close()
