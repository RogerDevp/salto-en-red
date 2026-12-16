"""Menú inicial con detección automática de salas en la LAN."""
import queue
import threading

import pygame

from rooms import ALPHABET, create_room, discover_rooms, find_room
from world import DEFAULT_MAX_PLAYERS, HEIGHT, WIDTH

ALLOWED_ENTRY_CHARS = set(ALPHABET) | set('0123456789.:#ABCDEFGHIJKLMNOPQRSTUVWXYZ')


def _can_submit(entry):
    text = entry.strip()
    if '.' in text or ':' in text:
        return len(text) >= 4
    return len(text) == 6


def choose_room():
    pygame.init()
    screen = pygame.display.set_mode((WIDTH, HEIGHT))
    pygame.display.set_caption('Salto en Red · Salas')
    font = pygame.font.SysFont('DejaVu Sans', 18)
    bold = pygame.font.SysFont('DejaVu Sans', 18, bold=True)
    small = pygame.font.SysFont('DejaVu Sans', 14)
    tiny = pygame.font.SysFont('DejaVu Sans', 13)
    title = pygame.font.SysFont('DejaVu Sans', 42, bold=True)
    codefont = pygame.font.SysFont('DejaVu Sans Mono', 24, bold=True)
    clock = pygame.time.Clock()

    create_btn = pygame.Rect(75, 224, 365, 56)
    field = pygame.Rect(75, 368, 365, 54)
    join_btn = pygame.Rect(75, 438, 365, 50)

    entry, error, busy = '', '', False
    discovered = []
    scan_lock = threading.Lock()
    result = queue.Queue()
    cancelled = threading.Event()
    worker = None

    def text(value, pos, color=(226, 235, 252), style=None):
        screen.blit((style or font).render(value, True, color), pos)

    def start(action):
        nonlocal busy, error, worker
        busy, error = True, ''

        def work():
            try:
                session = action()
                if cancelled.is_set():
                    session.close()
                else:
                    result.put((session, None))
            except (OSError, ValueError) as exc:
                result.put((None, str(exc)))

        worker = threading.Thread(target=work, daemon=True)
        worker.start()

    def scan_loop():
        while not cancelled.is_set():
            try:
                rooms = discover_rooms(timeout=0.55)
                with scan_lock:
                    discovered[:] = rooms
            except OSError:
                pass
            cancelled.wait(1.2)

    scanner = threading.Thread(target=scan_loop, daemon=True)
    scanner.start()

    try:
        while True:
            clock.tick(60)
            try:
                session, failure = result.get_nowait()
                busy = False
                if session:
                    return session
                error = failure
            except queue.Empty:
                pass

            with scan_lock:
                rooms_snapshot = list(discovered[:4])
                total_rooms = len(discovered)

            room_cards = [
                (pygame.Rect(520, 228 + idx * 78, 405, 68), room)
                for idx, room in enumerate(rooms_snapshot)
            ]

            for event in pygame.event.get():
                if event.type == pygame.QUIT or (event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE):
                    return None
                if not busy and event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_BACKSPACE:
                        entry = entry[:-1]
                    elif event.key == pygame.K_RETURN and _can_submit(entry):
                        start(lambda value=entry: find_room(value))
                    elif event.unicode:
                        ch = event.unicode.upper()
                        if ch in ALLOWED_ENTRY_CHARS and len(entry) < 34:
                            entry += ch
                if not busy and event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                    if create_btn.collidepoint(event.pos):
                        start(create_room)
                    elif join_btn.collidepoint(event.pos) and _can_submit(entry):
                        start(lambda value=entry: find_room(value))
                    else:
                        for rect, room in room_cards:
                            if rect.collidepoint(event.pos):
                                if room.is_full:
                                    error = f'La sala {room.code} está llena ({room.players}/{room.max_players}).'
                                else:
                                    return room.to_session()
                                break

            screen.fill((17, 25, 49))
            text('SALTO EN RED', (55, 52), style=title)
            text(
                f'Multijugador automático en red local · Hasta {DEFAULT_MAX_PLAYERS} computadoras por sala',
                (58, 112),
                (176, 198, 232),
            )

            # Panel izquierdo: crear sala o unirse manualmente
            pygame.draw.rect(screen, (26, 39, 66), (50, 165, 415, 385), border_radius=18)
            text('CREAR UNA SALA', (75, 188), style=bold)
            create_color = (54, 91, 102) if busy else (71, 159, 137)
            pygame.draw.rect(screen, create_color, create_btn, border_radius=10)
            text('Crear sala nueva', (create_btn.x + 22, create_btn.y + 16), style=bold)
            text('Aparecerá automáticamente en las demás PCs.', (75, 292), (176, 198, 232), tiny)

            pygame.draw.line(screen, (43, 60, 94), (75, 326), (440, 326), 1)
            text('UNIRSE POR CÓDIGO O IP', (75, 338), style=bold)
            pygame.draw.rect(screen, (12, 19, 37), field, border_radius=10)
            pygame.draw.rect(screen, (93, 218, 255), field, width=2, border_radius=10)
            if entry:
                shown = entry[-20:]
                text(shown, (field.x + 14, field.y + 13), (93, 218, 255), codefont)
            else:
                text('Código (6) o IP:puerto', (field.x + 14, field.y + 16), (92, 114, 150), font)

            ready = not busy and _can_submit(entry)
            join_color = (71, 159, 137) if ready else (48, 66, 92)
            pygame.draw.rect(screen, join_color, join_btn, border_radius=10)
            text('Unirse', (join_btn.x + 22, join_btn.y + 14), style=bold)
            text('Ejemplo: K7P9QX  o  192.168.1.15:43113#K7P9QX', (75, 502), (154, 177, 212), tiny)

            # Panel derecho: descubrimiento automático en LAN
            pygame.draw.rect(screen, (26, 39, 66), (495, 165, 455, 385), border_radius=18)
            header = f'SALAS EN TU RED ({total_rooms})'
            text(header, (520, 188), style=bold)
            pygame.draw.circle(screen, (87, 204, 157), (918, 199), 6)

            if room_cards:
                for rect, room in room_cards:
                    hovered = rect.collidepoint(pygame.mouse.get_pos()) and not room.is_full and not busy
                    bg = (41, 61, 100) if hovered else (18, 29, 54)
                    border = (93, 218, 255) if hovered else (46, 66, 102)
                    pygame.draw.rect(screen, bg, rect, border_radius=12)
                    pygame.draw.rect(screen, border, rect, width=2 if hovered else 1, border_radius=12)
                    text(f'SALA {room.code}  ·  {room.host_name[:16]}', (rect.x + 14, rect.y + 11), (234, 242, 255), bold)
                    text(
                        f'{room.players}/{room.max_players} jugadores  ·  {room.host}:{room.port}',
                        (rect.x + 14, rect.y + 39),
                        (165, 189, 224),
                        tiny,
                    )
                    badge = pygame.Rect(rect.right - 88, rect.y + 18, 74, 32)
                    badge_color = (74, 82, 102) if room.is_full else (71, 159, 137)
                    pygame.draw.rect(screen, badge_color, badge, border_radius=8)
                    text('Llena' if room.is_full else 'Entrar', (badge.x + 13, badge.y + 7), style=small)
            else:
                text('Buscando salas en tu red local…', (520, 260), (93, 218, 255))
                text('Cuando otra computadora cree una sala,', (520, 304), (176, 198, 232), small)
                text('aparecerá aquí automáticamente.', (520, 328), (176, 198, 232), small)
                text('Haz clic en una sala para unirte al instante.', (520, 372), (144, 168, 204), tiny)

            if busy:
                text('Conectando…', (55, 574), (93, 218, 255), bold)
            elif error:
                text(error[:105], (55, 574), (255, 143, 126), small)
            else:
                text(
                    'Conecta todas las computadoras al mismo Wi-Fi o red local. Pulsa ESC para salir.',
                    (55, 576),
                    (154, 177, 212),
                    small,
                )

            pygame.display.flip()
    finally:
        cancelled.set()
        scanner.join(timeout=2)
        if worker:
            worker.join(timeout=4)
        # Cerrar una sesión creada justo cuando el usuario cerró el menú.
        while not result.empty():
            pending, _ = result.get_nowait()
            if pending:
                pending.close()
        pygame.quit()
