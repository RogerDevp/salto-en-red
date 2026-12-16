"""Menú inicial con dos modos: Red Local (LAN automático) y Online (Render/WebSocket)."""
import queue
import threading

import pygame

from online_client import (
    OnlineSession,
    fetch_online_rooms,
    load_saved_url,
    normalize_server_urls,
    save_url,
)
from rooms import ALPHABET, create_room, discover_rooms, find_room
from world import DEFAULT_MAX_PLAYERS, HEIGHT, WIDTH

ALLOWED_LAN_CHARS = set(ALPHABET) | set('0123456789.:#ABCDEFGHIJKLMNOPQRSTUVWXYZ')
ALLOWED_URL_CHARS = set('abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-._~:/?#@!$&()*+,;=%')


def _can_submit_lan(entry):
    text = entry.strip()
    if '.' in text or ':' in text:
        return len(text) >= 4
    return len(text) == 6


def _get_clipboard_text():
    try:
        if hasattr(pygame, 'scrap') and hasattr(pygame.scrap, 'get_text'):
            return (pygame.scrap.get_text() or '').strip()
    except Exception:
        pass
    return ''


def choose_room():
    pygame.init()
    screen = pygame.display.set_mode((WIDTH, HEIGHT))
    pygame.display.set_caption('Salto en Red · Salas')
    font = pygame.font.SysFont('DejaVu Sans', 18)
    bold = pygame.font.SysFont('DejaVu Sans', 17, bold=True)
    small = pygame.font.SysFont('DejaVu Sans', 14)
    tiny = pygame.font.SysFont('DejaVu Sans', 13)
    title = pygame.font.SysFont('DejaVu Sans', 40, bold=True)
    codefont = pygame.font.SysFont('DejaVu Sans Mono', 22, bold=True)
    urlfont = pygame.font.SysFont('DejaVu Sans Mono', 16)
    clock = pygame.time.Clock()

    tab_lan = pygame.Rect(575, 56, 180, 44)
    tab_online = pygame.Rect(768, 56, 182, 44)

    # Controles LAN
    lan_create_btn = pygame.Rect(75, 224, 365, 56)
    lan_field = pygame.Rect(75, 368, 365, 54)
    lan_join_btn = pygame.Rect(75, 438, 365, 50)

    # Controles Online
    online_url_field = pygame.Rect(185, 146, 650, 40)
    online_refresh_btn = pygame.Rect(845, 146, 105, 40)
    online_create_btn = pygame.Rect(75, 252, 365, 56)
    online_code_field = pygame.Rect(75, 392, 365, 54)
    online_join_btn = pygame.Rect(75, 460, 365, 48)

    mode = 'lan'
    focus = 'url'  # En modo online: 'url' o 'code'
    lan_entry = ''
    online_url = load_saved_url()
    online_code = ''
    error, busy = '', False

    lan_rooms = []
    online_rooms = []
    online_status = ''
    scan_lock = threading.Lock()
    state_lock = threading.Lock()
    shared = {'mode': mode, 'url': online_url}
    refresh_online_now = threading.Event()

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

    def lan_scan_loop():
        while not cancelled.is_set():
            with state_lock:
                cur_mode = shared['mode']
            if cur_mode == 'lan':
                try:
                    rooms = discover_rooms(timeout=0.55)
                    with scan_lock:
                        lan_rooms[:] = rooms
                except OSError:
                    pass
            cancelled.wait(1.2)

    def online_scan_loop():
        while not cancelled.is_set():
            with state_lock:
                cur_mode = shared['mode']
                cur_url = shared['url'].strip()
            if cur_mode == 'online' and cur_url:
                try:
                    normalize_server_urls(cur_url)
                    with scan_lock:
                        nonlocal online_status
                        if not online_rooms:
                            online_status = 'Consultando servidor online…'
                    rooms = fetch_online_rooms(cur_url, timeout=4)
                    with scan_lock:
                        online_rooms[:] = rooms
                        online_status = ''
                except (OSError, ValueError):
                    with scan_lock:
                        online_rooms[:] = []
                        online_status = 'Sin respuesta aún (si Render estaba en reposo, espera 30-50 s).'
            elif cur_mode == 'online':
                with scan_lock:
                    online_rooms[:] = []
                    online_status = 'Pega arriba la URL de tu servidor Render (ej: https://salto-en-red.onrender.com).'
            refresh_online_now.wait(2.5)
            refresh_online_now.clear()

    lan_scanner = threading.Thread(target=lan_scan_loop, daemon=True)
    online_scanner = threading.Thread(target=online_scan_loop, daemon=True)
    lan_scanner.start()
    online_scanner.start()

    def make_online_session(action, code=None):
        normalize_server_urls(online_url)
        save_url(online_url)
        return OnlineSession(online_url, action=action, code=code)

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
                lan_snapshot = list(lan_rooms[:4])
                lan_total = len(lan_rooms)
                online_snapshot = list(online_rooms[:4])
                online_total = len(online_rooms)
                cur_online_status = online_status

            if mode == 'lan':
                room_cards = [
                    (pygame.Rect(520, 228 + idx * 78, 405, 68), room)
                    for idx, room in enumerate(lan_snapshot)
                ]
            else:
                room_cards = [
                    (pygame.Rect(520, 258 + idx * 72, 405, 64), room)
                    for idx, room in enumerate(online_snapshot)
                ]

            for event in pygame.event.get():
                if event.type == pygame.QUIT or (event.type == pygame.KEYDOWN and event.key == pygame.K_ESCAPE):
                    return None
                if not busy and event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                    if tab_lan.collidepoint(event.pos):
                        mode = 'lan'
                        error = ''
                        with state_lock:
                            shared['mode'] = mode
                        continue
                    if tab_online.collidepoint(event.pos):
                        mode = 'online'
                        error = ''
                        focus = 'code' if online_url.strip() else 'url'
                        with state_lock:
                            shared['mode'] = mode
                            shared['url'] = online_url
                        refresh_online_now.set()
                        continue

                    if mode == 'lan':
                        if lan_create_btn.collidepoint(event.pos):
                            start(create_room)
                        elif lan_join_btn.collidepoint(event.pos) and _can_submit_lan(lan_entry):
                            start(lambda value=lan_entry: find_room(value))
                        else:
                            for rect, room in room_cards:
                                if rect.collidepoint(event.pos):
                                    if room.is_full:
                                        error = f'La sala {room.code} está llena ({room.players}/{room.max_players}).'
                                    else:
                                        return room.to_session()
                                    break
                    else:
                        if online_url_field.collidepoint(event.pos):
                            focus = 'url'
                        elif online_code_field.collidepoint(event.pos):
                            focus = 'code'
                        elif online_refresh_btn.collidepoint(event.pos):
                            error = ''
                            with state_lock:
                                shared['url'] = online_url
                            refresh_online_now.set()
                        elif online_create_btn.collidepoint(event.pos):
                            try:
                                return make_online_session('create')
                            except ValueError as exc:
                                error = str(exc)
                        elif online_join_btn.collidepoint(event.pos) and len(online_code) == 6:
                            try:
                                return make_online_session('join', online_code)
                            except ValueError as exc:
                                error = str(exc)
                        else:
                            for rect, room in room_cards:
                                if rect.collidepoint(event.pos):
                                    if room.is_full:
                                        error = f'La sala {room.code} está llena ({room.players}/{room.max_players}).'
                                    else:
                                        try:
                                            return make_online_session('join', room.code)
                                        except ValueError as exc:
                                            error = str(exc)
                                    break

                if not busy and event.type == pygame.KEYDOWN:
                    mods = pygame.key.get_mods()
                    is_paste = (mods & (pygame.KMOD_CTRL | pygame.KMOD_META)) and event.key == pygame.K_v
                    if mode == 'lan':
                        if event.key == pygame.K_BACKSPACE:
                            lan_entry = lan_entry[:-1]
                        elif event.key == pygame.K_RETURN and _can_submit_lan(lan_entry):
                            start(lambda value=lan_entry: find_room(value))
                        elif is_paste:
                            pasted = ''.join(c for c in _get_clipboard_text().upper() if c in ALLOWED_LAN_CHARS)
                            lan_entry = (lan_entry + pasted)[:34]
                        elif event.unicode:
                            ch = event.unicode.upper()
                            if ch in ALLOWED_LAN_CHARS and len(lan_entry) < 34:
                                lan_entry += ch
                    else:
                        if focus == 'url':
                            if event.key == pygame.K_BACKSPACE:
                                online_url = online_url[:-1]
                                with state_lock:
                                    shared['url'] = online_url
                            elif event.key == pygame.K_RETURN:
                                with state_lock:
                                    shared['url'] = online_url
                                refresh_online_now.set()
                                focus = 'code'
                            elif event.key == pygame.K_TAB:
                                focus = 'code'
                            elif is_paste:
                                pasted = ''.join(c for c in _get_clipboard_text() if c in ALLOWED_URL_CHARS)
                                if pasted:
                                    online_url = (online_url + pasted)[:120]
                                    with state_lock:
                                        shared['url'] = online_url
                                    refresh_online_now.set()
                            elif event.unicode and event.unicode in ALLOWED_URL_CHARS and len(online_url) < 120:
                                online_url += event.unicode
                                with state_lock:
                                    shared['url'] = online_url
                        else:
                            if event.key == pygame.K_BACKSPACE:
                                online_code = online_code[:-1]
                            elif event.key == pygame.K_TAB:
                                focus = 'url'
                            elif event.key == pygame.K_RETURN and len(online_code) == 6:
                                try:
                                    return make_online_session('join', online_code)
                                except ValueError as exc:
                                    error = str(exc)
                            elif is_paste:
                                pasted = ''.join(c for c in _get_clipboard_text().upper() if c in ALPHABET)
                                online_code = (online_code + pasted)[:6]
                            elif event.unicode:
                                ch = event.unicode.upper()
                                if ch in ALPHABET and len(online_code) < 6:
                                    online_code += ch

            # Renderizado
            screen.fill((17, 25, 49))
            text('SALTO EN RED', (55, 46), style=title)
            subtitle = (
                f'Red local automática · Hasta {DEFAULT_MAX_PLAYERS} computadoras por sala'
                if mode == 'lan'
                else 'Modo Online (Render / WebSocket) · Juega con PCs y navegadores'
            )
            text(subtitle, (58, 102), (176, 198, 232), small)

            # Pestañas LAN / Online
            for rect, label_txt, active in (
                (tab_lan, 'Red Local (LAN)', mode == 'lan'),
                (tab_online, 'Online (Internet)', mode == 'online'),
            ):
                bg = (71, 159, 137) if active else (26, 39, 66)
                border = (118, 232, 196) if active else (54, 76, 114)
                pygame.draw.rect(screen, bg, rect, border_radius=10)
                pygame.draw.rect(screen, border, rect, width=2 if active else 1, border_radius=10)
                text(label_txt, (rect.x + 18, rect.y + 12), style=bold)

            if mode == 'lan':
                pygame.draw.rect(screen, (26, 39, 66), (50, 165, 415, 385), border_radius=18)
                text('CREAR UNA SALA', (75, 188), style=bold)
                create_color = (54, 91, 102) if busy else (71, 159, 137)
                pygame.draw.rect(screen, create_color, lan_create_btn, border_radius=10)
                text('Crear sala nueva', (lan_create_btn.x + 22, lan_create_btn.y + 16), style=bold)
                text('Aparecerá automáticamente en las demás PCs.', (75, 292), (176, 198, 232), tiny)

                pygame.draw.line(screen, (43, 60, 94), (75, 326), (440, 326), 1)
                text('UNIRSE POR CÓDIGO O IP', (75, 338), style=bold)
                pygame.draw.rect(screen, (12, 19, 37), lan_field, border_radius=10)
                pygame.draw.rect(screen, (93, 218, 255), lan_field, width=2, border_radius=10)
                if lan_entry:
                    text(lan_entry[-20:], (lan_field.x + 14, lan_field.y + 14), (93, 218, 255), codefont)
                else:
                    text('Código (6) o IP:puerto', (lan_field.x + 14, lan_field.y + 16), (92, 114, 150), font)

                ready = not busy and _can_submit_lan(lan_entry)
                join_color = (71, 159, 137) if ready else (48, 66, 92)
                pygame.draw.rect(screen, join_color, lan_join_btn, border_radius=10)
                text('Unirse', (lan_join_btn.x + 22, lan_join_btn.y + 14), style=bold)
                text('Ejemplo: K7P9QX  o  192.168.1.15:43113#K7P9QX', (75, 502), (154, 177, 212), tiny)

                pygame.draw.rect(screen, (26, 39, 66), (495, 165, 455, 385), border_radius=18)
                text(f'SALAS EN TU RED ({lan_total})', (520, 188), style=bold)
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
            else:
                # Barra superior de URL del servidor Render
                pygame.draw.rect(screen, (26, 39, 66), (50, 136, 900, 60), border_radius=14)
                text('Servidor URL:', (68, 156), style=bold)
                pygame.draw.rect(screen, (12, 19, 37), online_url_field, border_radius=9)
                url_border = (93, 218, 255) if focus == 'url' else (54, 76, 114)
                pygame.draw.rect(screen, url_border, online_url_field, width=2, border_radius=9)
                if online_url:
                    shown_url = online_url[-54:]
                    text(shown_url, (online_url_field.x + 12, online_url_field.y + 10), (93, 218, 255), urlfont)
                else:
                    text('https://tu-app.onrender.com (Ctrl+V para pegar)',
                         (online_url_field.x + 12, online_url_field.y + 10), (92, 114, 150), small)
                pygame.draw.rect(screen, (52, 82, 128), online_refresh_btn, border_radius=9)
                text('Actualizar', (online_refresh_btn.x + 14, online_refresh_btn.y + 11), style=small)

                # Panel izquierdo Online
                pygame.draw.rect(screen, (26, 39, 66), (50, 210, 415, 344), border_radius=18)
                text('CREAR SALA ONLINE', (75, 224), style=bold)
                create_ready = bool(online_url.strip()) and not busy
                pygame.draw.rect(screen, (71, 159, 137) if create_ready else (48, 66, 92),
                                 online_create_btn, border_radius=10)
                text('Crear sala online', (online_create_btn.x + 22, online_create_btn.y + 16), style=bold)
                text('Cualquier amigo (PC o navegador) podrá entrar.', (75, 318), (176, 198, 232), tiny)

                pygame.draw.line(screen, (43, 60, 94), (75, 348), (440, 348), 1)
                text('UNIRSE POR CÓDIGO', (75, 362), style=bold)
                pygame.draw.rect(screen, (12, 19, 37), online_code_field, border_radius=10)
                code_border = (93, 218, 255) if focus == 'code' else (54, 76, 114)
                pygame.draw.rect(screen, code_border, online_code_field, width=2, border_radius=10)
                text(online_code + '_' * (6 - len(online_code)),
                     (online_code_field.x + 18, online_code_field.y + 14), (93, 218, 255), codefont)

                join_ready = bool(online_url.strip()) and len(online_code) == 6 and not busy
                pygame.draw.rect(screen, (71, 159, 137) if join_ready else (48, 66, 92),
                                 online_join_btn, border_radius=10)
                text('Unirse a sala online', (online_join_btn.x + 22, online_join_btn.y + 13), style=bold)
                text('TAB cambia entre URL y código.', (75, 520), (154, 177, 212), tiny)

                # Panel derecho Online
                pygame.draw.rect(screen, (26, 39, 66), (495, 210, 455, 344), border_radius=18)
                text(f'SALAS ONLINE ACTIVAS ({online_total})', (520, 224), style=bold)
                pygame.draw.circle(screen, (87, 204, 157), (918, 234), 6)

                if room_cards:
                    for rect, room in room_cards:
                        hovered = rect.collidepoint(pygame.mouse.get_pos()) and not room.is_full and not busy
                        bg = (41, 61, 100) if hovered else (18, 29, 54)
                        border = (93, 218, 255) if hovered else (46, 66, 102)
                        pygame.draw.rect(screen, bg, rect, border_radius=12)
                        pygame.draw.rect(screen, border, rect, width=2 if hovered else 1, border_radius=12)
                        text(f'SALA {room.code}  ·  {room.host_name[:16]}', (rect.x + 14, rect.y + 10), (234, 242, 255), bold)
                        text(f'{room.players}/{room.max_players} jugadores online',
                             (rect.x + 14, rect.y + 36), (165, 189, 224), tiny)
                        badge = pygame.Rect(rect.right - 88, rect.y + 16, 74, 32)
                        badge_color = (74, 82, 102) if room.is_full else (71, 159, 137)
                        pygame.draw.rect(screen, badge_color, badge, border_radius=8)
                        text('Llena' if room.is_full else 'Entrar', (badge.x + 13, badge.y + 7), style=small)
                else:
                    msg_txt = cur_online_status or 'No hay salas activas ahora. ¡Crea la primera!'
                    for idx in range(0, len(msg_txt), 44):
                        text(msg_txt[idx:idx + 44], (520, 280 + (idx // 44) * 24), (176, 198, 232), small)
                    text('También puedes abrir la URL en cualquier navegador.', (520, 396), (144, 168, 204), tiny)

            if busy:
                text('Conectando…', (55, 576), (93, 218, 255), bold)
            elif error:
                text(error[:108], (55, 576), (255, 143, 126), small)
            else:
                tip = (
                    'Conecta todas las computadoras al mismo Wi-Fi o red local. Pulsa ESC para salir.'
                    if mode == 'lan'
                    else 'Juega desde cualquier lugar usando tu servidor en Render. Pulsa ESC para salir.'
                )
                text(tip, (55, 578), (154, 177, 212), small)

            pygame.display.flip()
    finally:
        cancelled.set()
        refresh_online_now.set()
        lan_scanner.join(timeout=2)
        online_scanner.join(timeout=2)
        if worker:
            worker.join(timeout=4)
        while not result.empty():
            pending, _ = result.get_nowait()
            if pending:
                pending.close()
        pygame.quit()
