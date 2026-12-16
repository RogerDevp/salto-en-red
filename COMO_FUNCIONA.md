# Cómo funciona Salto en Red

Este documento explica la arquitectura interna, el protocolo de red, el manejo de hilos (threads) y la lógica de juego de **Salto en Red**, un juego de plataformas multijugador automático en red local (hasta 8 computadoras por sala por defecto).

---

## 1. Arquitectura general

El juego sigue un modelo **cliente-servidor autoritativo** sobre LAN, combinado con un **descubrimiento automático sin configuración** por UDP:

- **Descubrimiento (UDP puerto `5001`):** sirve únicamente para encontrar qué computadoras tienen una sala abierta en la red local y en qué IP y puerto TCP escuchan.
- **Partida en tiempo real (TCP puerto dinámico):** una vez encontrada la sala, cada jugador abre una conexión TCP persistente con el servidor de la sala.
- **Servidor autoritativo:** el servidor es la única fuente de verdad. Los clientes **solo envían qué teclas están presionando** (`left`, `right`, `jump`), nunca sus coordenadas ni su puntuación. El servidor calcula toda la física y devuelve el estado completo del mundo a todos los jugadores.
- **Anfitrión integrado:** cuando una persona pulsa **Crear sala nueva**, su propia computadora levanta el `Server` (TCP) y el `Advertiser` (UDP) en hilos en segundo plano, y luego se conecta a sí misma por `127.0.0.1` como un cliente más.

```mermaid
flowchart LR
    subgraph PC1["PC Anfitrión"]
        Adv["Advertiser (UDP :5001)"]
        Srv["Server TCP (:puerto dinámico)\nSimulación World a 60 Hz"]
        C1["Cliente Pygame (J1)"]
        C1 <-->|"TCP 127.0.0.1"| Srv
    end

    subgraph PC2["PC Jugador 2"]
        L2["Lobby / Cliente Pygame (J2)"]
    end

    subgraph PC3["PC Jugador N (hasta J8)"]
        L3["Lobby / Cliente Pygame (JN)"]
    end

    L2 -.->|"1. Sonda UDP broadcast/multicast"| Adv
    L3 -.->|"1. Sonda UDP broadcast/multicast"| Adv
    Adv -.->|"2. Respuesta UDP: código, puerto, jugadores"| L2
    Adv -.->|"2. Respuesta UDP: código, puerto, jugadores"| L3
    L2 <-->|"3. TCP inputs (60 Hz) / estados (30 Hz)"| Srv
    L3 <-->|"3. TCP inputs (60 Hz) / estados (30 Hz)"| Srv
```

---

## 2. Mapa de archivos

| Archivo | Rol principal |
| :--- | :--- |
| `jugar.sh` | Script de arranque (Linux/macOS): crea `.venv`, instala `pygame-ce` y `websockets` si faltan y ejecuta `game.py`. |
| `game.py` | Punto de entrada y cliente gráfico Pygame (soporta tanto LAN TCP como Online WebSocket). |
| `lobby.py` | Menú inicial con pestañas **Red Local (LAN)** y **Online (Internet)**. Lista salas automáticamente en ambos modos. |
| `rooms.py` | Capa de salas LAN y descubrimiento UDP (broadcast por interfaz, broadcast global y multicast `239.255.50.1`). |
| `server.py` | Servidor TCP multihilo para LAN y simulación fija a 60 Hz. |
| `online_server.py` | Servidor online multi-sala (HTTP + WebSocket en un solo `$PORT`) listo para Render; sirve `web/index.html` y `/ws`. |
| `online_client.py` | Cliente HTTP + WebSocket síncrono/con hilo receptor para que Pygame se conecte a Render. |
| `web/index.html` | Cliente web completo (HTML5 Canvas + controles táctiles) que comparte partidas en tiempo real con Pygame. |
| `render.yaml` | Blueprint de despliegue automático gratuito en Render (`requirements-server.txt` sin Pygame). |
| `network.py` | Serialización de mensajes TCP en JSON delimitado por salto de línea (`\n`). |
| `world.py` | Reglas y física puras del juego (compartidas entre LAN TCP y Online WebSocket). |
| `tests/` | Pruebas unitarias de física, protocolo TCP, descubrimiento UDP y servidor/cliente Online WebSocket. |

---

## 3. Flujo completo paso a paso

```mermaid
sequenceDiagram
    participant Host as PC 1 (Anfitrión)
    participant LAN as Red Local (UDP :5001)
    participant Guest as PC 2..N (Invitados)

    Host->>Host: Pulsa "Crear sala nueva"
    Host->>Host: Genera código (6 chars) + inicia Server TCP + Advertiser UDP
    Host->>Host: Cliente local conecta por TCP (127.0.0.1) y recibe id=0

    loop Cada ~1.2 s en el menú
        Guest->>LAN: UDP {"app":"salto-en-red-v1","action":"discover"}
        LAN->>Host: Llega a Advertiser
        Host-->>Guest: UDP {code, port, players, max_players, host_name}
        Guest->>Guest: Muestra la sala en "Salas en tu red"
    end

    Guest->>Host: Clic en sala -> TCP connect(ip_host, port)
    Guest->>Host: {"type":"join","code":"XXXXXX"}\n
    Host-->>Guest: {"type":"welcome","id":1}\n

    loop Partida activa
        Guest->>Host: {"type":"input","left":...,"right":...,"jump":...}\n (60 Hz)
        Host->>Host: World.step(inputs, 1/60) (60 Hz)
        Host-->>Guest: {"type":"state","players":[...],"coins":[...],"winner":null,...}\n (30 Hz)
    end
```

### Paso 1: Creación de sala (`rooms.create_room`)
1. Genera un código aleatorio de 6 caracteres usando un alfabeto sin letras ambiguas (`ALPHABET`, sin `I`, `O`, `0`, `1`).
2. Crea `Server('0.0.0.0', 0, room_code=code, max_players=8)`. Pasar puerto `0` hace que el sistema operativo asigne automáticamente un puerto TCP libre, permitiendo varias salas simultáneas sin colisiones.
3. Levanta un `Advertiser` escuchando en UDP `0.0.0.0:5001` (con `SO_REUSEADDR`, `SO_REUSEPORT` si el SO lo soporta, y unido al grupo multicast `239.255.50.1`).
4. Arranca `server.run()` en un hilo `daemon` y devuelve una `Session` apuntando a `127.0.0.1:<puerto>` más la IP LAN local (`get_local_ip()`) para mostrarla en pantalla.

### Paso 2: Descubrimiento automático en la LAN (`rooms.discover_rooms` y `rooms.find_room`)
Para funcionar en computadoras con varias tarjetas de red (Wi-Fi + Ethernet + Docker/VPN) y en distintos routers, cada consulta UDP se envía a múltiples destinos (`broadcast_targets()`):
1. **Broadcast dirigido de cada interfaz activa** (en Linux se obtiene con `fcntl.ioctl(SIOCGIFBRDADDR)`, por ejemplo `192.168.1.255`; en Windows/macOS se calcula el `/24` desde la IP local).
2. **Broadcast global** (`255.255.255.255`).
3. **Multicast de red local** (`239.255.50.1`, con `TTL = 1` y loopback habilitado).
4. **Loopback** (`127.0.0.1`) para pruebas en una misma computadora.

Cuando el `Advertiser` recibe un paquete con `app == "salto-en-red-v1"` y (`action == "discover"` o `code == self.code`), responde por UDP directamente al remitente con `{app, code, port, players, max_players, host_name}`. El cliente extrae la IP del remitente directamente del paquete UDP recibido (`addr[0]`) y elimina duplicados por código (prefiriendo la IP LAN sobre `127.0.0.1`).

Si un router bloquea tráfico UDP entre clientes (aislamiento parcial), el campo de texto del menú acepta también conexión directa manual en formato `IP:puerto#CODIGO` (o `IP:puerto` para servidor dedicado).

### Paso 3: Handshake TCP y registro (`server.Server.register`)
1. El cliente abre conexión TCP con `TCP_NODELAY = 1` (desactiva el algoritmo de Nagle para reducir latencia en paquetes pequeños).
2. Si la sala tiene código, el cliente envía `{"type":"join","code":"XXXXXX"}`. El servidor valida con un timeout de 3 segundos.
3. Dentro de `self.lock`, el servidor busca el menor `pid` libre en `range(self.max_players)`.
   - Si la sala está llena, envía `{"type":"error","message":"..."}` y cierra el socket.
   - Si hay cupo, registra el socket, agrega el jugador al `World`, sube el timeout del socket a 10 segundos y entra a `client_loop`.
4. El servidor envía `{"type":"welcome","id":pid}` y lanza el hilo `receive_loop` para ese jugador.

### Paso 4: Bucle de juego en tiempo real
- **En el cliente (`game.py`):**
  - El bucle principal corre a **60 FPS** (`clock.tick(60)`).
  - Vacía los mensajes pendientes en `client.inbox` para quedarse con el estado más reciente.
  - Si la ventana tiene el foco (`pygame.key.get_focused()`), envía el estado de las teclas (`left`, `right`, `jump`) hasta **60 veces por segundo**.
  - Dibuja fondo, plataformas, monedas animadas, bandera, jugadores con su color (`COLORS[pid % 8]`) y el marcador superior.
- **En el servidor (`server.py`):**
  - El bucle principal avanza la simulación `world.step(self.inputs, 1/60)` exactamente a **60 Hz** usando `time.monotonic()` para corregir deriva temporal.
  - Cada `client_loop` toma una foto del mundo (`world.snapshot()` + `max_players`) y la envía por TCP a **30 Hz** (`self.stop.wait(1/30)`).

### Paso 5: Desconexiones y reinicio
- Si un jugador cierra su ventana o pierde conexión, `server.disconnect()` elimina su socket, sus entradas y su personaje del `World`.
- **Los demás jugadores siguen jugando sin interrupciones.** El mundo solo se reinicia automáticamente si la sala queda completamente vacía (`if not self.clients`).
- Cuando alguien toca la bandera (`winner is not None`), la física se pausa y cualquier jugador conectado puede pulsar **R** para enviar `{"type":"restart"}`, lo que llama a `world.reset()` y comienza una nueva ronda.
- Si sale quien **creó** la sala, `session.close()` detiene el `Advertiser` y el `Server`, cerrando todas las conexiones de esa sala.

---

## 4. Protocolo de red (`network.py`)

TCP es un flujo continuo de bytes (no preserva límites de mensajes): un mensaje puede llegar partido en dos `recv()` o dos mensajes pueden llegar pegados en uno solo.

Para resolverlo, `network.py` usa **JSON delimitado por salto de línea (NDJSON)**:
- `encode(message)` serializa el diccionario sin espacios innecesarios (`allow_nan=False`) y agrega `\n`.
- `messages(sock)` acumula chunks de `4096` bytes en un `buffer` y extrae cada línea completa separada por `\n`.
- Impone un límite estricto `MAX_LINE = 8192` bytes (tanto por línea como en el buffer acumulado) para proteger memoria contra datos malformados.

### Mensajes TCP

| Dirección | `type` | Campos | Propósito |
| :--- | :--- | :--- | :--- |
| Cliente -> Servidor | `join` | `code` | Autentica el acceso a una sala con código. |
| Servidor -> Cliente | `welcome` | `id` | Asigna el identificador del jugador (`0` a `max_players - 1`). |
| Cliente -> Servidor | `input` | `left`, `right`, `jump` (bool) | Estado actual de los controles del jugador. |
| Servidor -> Cliente | `state` | `players`, `coins`, `winner`, `tick`, `max_players` | Fotografía autoritativa completa del mundo. |
| Cliente -> Servidor | `restart` | *(ninguno)* | Reinicia la ronda tras una victoria. |
| Servidor -> Cliente | `error` | `message` | Rechazo por código inválido o sala llena. |

### Mensajes UDP (puerto `5001`)

| Dirección | Campos | Propósito |
| :--- | :--- | :--- |
| Cliente -> Red | `app`, `action: "discover"` | Escaneo automático de todas las salas activas. |
| Cliente -> Red | `app`, `code` | Búsqueda puntual de una sala por su código. |
| Anfitrión -> Cliente | `app`, `code`, `port`, `players`, `max_players`, `host_name` | Anuncio de disponibilidad y estado de la sala. |

---

## 5. Concurrencia y diseño con hilos (Threads)

Pygame exige que los eventos de ventana y el dibujo ocurran en el **hilo principal**. Por eso, toda operación bloqueante de red vive en hilos secundarios y se comunica con la interfaz mediante estructuras seguras:

### Hilos en el menú (`lobby.py`)
1. **Hilo principal (Pygame):** dibuja la interfaz a 60 FPS y atiende clics/teclado.
2. **Hilo `scanner`:** ejecuta `discover_rooms()` cada ~1.2 s y actualiza la lista `discovered` protegida por `scan_lock`.
3. **Hilo `worker` (bajo demanda):** ejecuta `create_room()` o `find_room()` al hacer clic en crear/unirse y entrega la `Session` o el error al hilo principal mediante `queue.Queue`.

### Hilos en la partida del cliente (`game.py`)
1. **Hilo principal (Pygame):** renderiza a 60 FPS, lee `client.inbox` sin bloquear (`get_nowait`) y envía `input`.
2. **Hilo `Client.receive`:** bloqueado en `messages(self.sock)` leyendo estados del servidor y colocándolos en `inbox = queue.Queue(maxsize=16)`. Si el render se retrasa y la cola se llena, descarta el mensaje más antiguo (`get_nowait`) para mostrar siempre el estado más reciente y evitar retraso acumulado.

### Hilos en el servidor (`server.py` + `rooms.py`)
1. **Hilo `Server.run`:** simula la física (`world.step`) a 60 Hz constantes.
2. **Hilo `accept_loop`:** espera nuevas conexiones TCP (`listener.accept()`).
3. **Hilo `client_loop` (1 por jugador):** realiza el handshake y **es el único hilo que escribe** en el socket de ese cliente (envía `welcome` y luego `state` a 30 Hz), evitando que dos escrituras simultáneas corrompan el flujo JSON.
4. **Hilo `receive_loop` (1 por jugador):** lee mensajes `input` y `restart` de ese cliente y actualiza `self.inputs[pid]`.
5. **Hilo `Advertiser.run`:** responde consultas UDP en el puerto `5001` leyendo `server.player_count()` de forma segura.

### Reglas clave de sincronización
- Un único `self.lock` (`threading.Lock`) en `Server` protege `world`, `clients` e `inputs`.
- **Escritura fuera del lock:** en `client_loop`, primero se serializa `payload = encode(state)` dentro del `lock`, se libera el `lock`, y recién después se llama a `conn.sendall(payload)`. Así, si una computadora tiene Wi-Fi lento, **no congela la simulación ni frena a los demás jugadores**.

---

## 6. Física y reglas del mundo (`world.py`)

La simulación está totalmente desacoplada de Pygame para poder probarse sin pantalla y ejecutarse de forma determinista en el servidor:

- **Dimensiones:** arena de `1000 × 640` píxeles, jugador de `30 × 40`, velocidad horizontal `270 px/s`, gravedad `1500 px/s²` e impulso de salto `-590 px/s`.
- **Spawns dinámicos:** 8 posiciones iniciales distribuidas sobre la plataforma base (`x = 20 + i * 40`, `y = 520`), con módulo `SPAWNS[pid % len(SPAWNS)]` para soportar incluso más de 8 jugadores si se configura `--max-players`.
- **Colisiones separadas por eje:** primero se mueve en `X` y se corrigen choques horizontales contra `PLATFORMS`; después se aplica salto/gravedad en `Y` y se corrigen choques verticales (activando `grounded = True` al aterrizar). Separar ejes evita que el personaje quede atrapado en esquinas.
- **Anti auto-salto (`jump_held`):** solo salta en el flanco de subida (`jump and not jump_held and grounded`), obligando a soltar la tecla antes del siguiente salto.
- **Objetivos:** las 8 monedas (`COINS`) son compartidas (el primero que la toca suma `+1` y desaparece para todos); caer por debajo de `HEIGHT + 80` incrementa `deaths` y devuelve al jugador a su spawn; tocar `GOAL` define `winner = pid` y termina la ronda.

---

## 7. Modo Online en la nube (Render + WebSockets + Navegador)

Para jugar por Internet sin abrir puertos en el router, el proyecto añade una capa paralela en `online_server.py`, `online_client.py` y `web/index.html` que reutiliza exactamente la misma física (`world.py`) y el mismo formato JSON de mensajes (`input`, `state`, `restart`, `welcome`, `error`):

- **Un único puerto HTTP + WebSocket (`$PORT`):** Render expone HTTPS/WSS por el puerto 443 y redirige internamente al `$PORT` del proceso. `online_server.py` usa `websockets.asyncio.server.serve` con `process_request` para servir:
  - `GET /`: cliente web jugable (`web/index.html`, HTML5 Canvas + controles táctiles).
  - `GET /health`: verificación de salud de Render.
  - `GET /api/rooms`: listado JSON en tiempo real de salas activas.
  - `GET /ws`: conexión WebSocket persistente para partidas en vivo.
- **Hub multi-sala (`OnlineHub`):** un único servidor en la nube aloja hasta 50 salas simultáneas (`OnlineRoom`), cada una con su propio `World` corriendo a 60 Hz y difundiendo estados a 30 Hz con `websockets.broadcast()`. Cuando la última persona sale de una sala, sus tareas se cancelan y se libera la memoria automáticamente.
- **Cross-play total:** tanto el navegador web (`web/index.html`) como el cliente de escritorio Pygame (`online_client.WebSocketClient`) hablan el mismo protocolo sobre `/ws`, así que jugadores en Windows/Linux/Mac con Pygame pueden competir en la misma sala contra amigos desde Chrome, Safari o un celular.

---

## 8. Compatibilidad y alcance actual

- **Multiplataforma (Linux, Windows, macOS y navegadores móviles/escritorio):** el protocolo y la física son 100 % Python estándar + `websockets` + `pygame-ce` (solo en cliente de escritorio).
- **Alcance actual:** soporta **LAN automática** y **Online vía Render**. Aún no incluye predicción en cliente ni interpolación entre snapshots (útil si el ping supera ~120 ms), ni persistencia en base de datos.

