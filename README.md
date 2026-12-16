# Salto en Red

Juego de plataformas multijugador en **red local (LAN automático)** y **Online por Internet (Render + WebSockets)** para hasta **8 jugadores por sala**, con Python, Pygame CE y navegador web (HTML5 Canvas). Gana quien llega primero a la bandera. Las monedas son compartidas y caer al hueco te devuelve al inicio.

---

## Modo Online en Render (navegador + Pygame juntos)

El proyecto incluye `online_server.py`, un cliente web completo (`web/index.html`) y el Blueprint `render.yaml` para desplegarlo gratis en **Render**.

### Cómo desplegarlo en Render (2 clics)

1. Entra a [https://dashboard.render.com](https://dashboard.render.com) con tu cuenta de GitHub.
2. Pulsa **New → Blueprint** y selecciona tu repositorio `salto-en-red`.
3. Render leerá automáticamente `render.yaml` (`requirements-server.txt` y `python online_server.py`, sin instalar Pygame en el servidor).
4. Pulsa **Apply** y espera ~1 minuto a que quede **Live**. Obtendrás una URL como:
   `https://salto-en-red.onrender.com`

*(En el plan gratuito de Render el servidor entra en reposo tras 15 minutos sin actividad y tarda ~30–50 segundos en despertar con la primera visita).*

### Cómo jugar Online

- **Desde cualquier navegador (PC o celular, sin instalar nada):**
  Abre `https://tu-app.onrender.com`, pulsa **Crear sala nueva** o haz clic en una sala activa. También puedes compartir el enlace directo `https://tu-app.onrender.com/?room=CODIGO`.
- **Desde el cliente Pygame (cross-play con el navegador):**
  Ejecuta `./jugar.sh` (o `python game.py`), cambia a la pestaña **Online (Internet)**, pega tu URL de Render (se guarda automáticamente para la próxima vez) y crea o entra a cualquier sala.
  También puedes entrar por consola:
  ```bash
  python3 game.py --online https://tu-app.onrender.com
  python3 game.py --online https://tu-app.onrender.com --code ABC123
  ```

### Probar el servidor online en local

```bash
.venv/bin/python online_server.py --port 8000
```

Luego abre `http://localhost:8000` en tu navegador y/o conéctate desde Pygame con `http://localhost:8000` en la pestaña **Online (Internet)**.

---

## Modo Red Local / LAN (múltiples computadoras, automático)

En **cada computadora**, clona el proyecto e inicia:

```bash
./jugar.sh
```

El script crea `.venv` e instala las dependencias cuando faltan. Requiere Python 3.10+ con `venv`, Bash y una sesión gráfica (Linux / macOS).

1. Conecta todas las computadoras al mismo Wi-Fi o red local.
2. En la primera computadora pulsa **Crear sala nueva** (pestaña **Red Local (LAN)**).
3. En las demás computadoras, la sala aparecerá **automáticamente** en **Salas en tu red** con nombre de equipo y contador de jugadores (`N/8`).
4. Haz clic en la sala para entrar al instante (o escribe el código de 6 caracteres o `IP:puerto#CODIGO` si el router bloquea UDP).

---

## Controles

- **A / D** o **flechas izquierda / derecha**: moverse.
- **Espacio**, **W** o **flecha arriba**: saltar; suelta para volver a saltar.
- **R**: reiniciar después de que alguien gane.
- **Esc**: volver al menú.
- En teléfonos/tablets (versión web): controles táctiles en pantalla.

## Instalación manual / Windows

```bat
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python game.py
```

En Windows, permite el acceso en el Firewall de Windows la primera vez que se abra Python para usar el modo LAN (el modo Online por HTTPS/WSS funciona sin abrir puertos).

## Conexión directa opcional (servidor TCP dedicado)

```bash
python3 server.py --port 5000 --max-players 8
python3 game.py --host 127.0.0.1 --port 5000
```

## Arquitectura y verificación

Consulta [COMO_FUNCIONA.md](COMO_FUNCIONA.md) para ver diagramas y detalles de los hilos, el protocolo UDP/TCP/WebSocket y la física compartida.

Para ejecutar todas las pruebas (física, TCP LAN, descubrimiento UDP y servidor/cliente Online WebSocket):

```bash
.venv/bin/python -m unittest discover -s tests -v
```
