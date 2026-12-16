# Salto en Red

Juego de plataformas multijugador en red local (hasta **8 computadoras** por
sala de forma automática), con Python, Pygame CE (se importa como `pygame`),
sockets y threads. Gana quien llega primero a la bandera. Las monedas son
compartidas y caer al hueco te devuelve al inicio.

## Jugar entre múltiples computadoras (automático)

En **cada computadora**, clona o copia el proyecto e inicia:

```bash
./jugar.sh
```

El script crea `.venv` e instala las dependencias cuando faltan. Requiere Python
3.10 o superior con `venv`, Bash y una sesión gráfica (Linux / macOS).

1. Conecta todas las computadoras al mismo Wi-Fi o red local.
2. En la primera computadora pulsa **Crear sala nueva**.
3. En las demás computadoras, la sala aparecerá **automáticamente** en el panel
   **Salas en tu red** (con código, nombre del equipo y cantidad de jugadores).
4. Haz clic en la sala para entrar al instante (también puedes escribir el código
   de 6 caracteres o una dirección `IP:puerto#CODIGO` si la red bloquea UDP).

Cada persona controla su propio personaje con color e identificador propio
(`J1` a `J8`). No hace falta escribir una IP ni iniciar un servidor a mano.
Si un jugador se desconecta, los demás siguen jugando sin perder la partida;
si sale quien creó la sala, se cierra el servidor. Puedes crear varias salas
independientes en la misma red.

Para probar en una sola computadora, ejecuta `./jugar.sh` varias veces; solo la
ventana que tiene el foco recibe el teclado.

## Controles

- **A / D** o **flechas izquierda / derecha**: moverse.
- **Espacio**, **W** o **flecha arriba**: saltar; suelta para volver a saltar.
- **R**: reiniciar después de que alguien gane.
- **Esc**: volver al menú.

## Si no aparece la sala automáticamente

Comprueba que todas las computadoras estén en la misma red (evita redes de
invitados con aislamiento entre dispositivos). El firewall debe permitir al
proceso Python recibir descubrimiento **UDP 5001** (broadcast de subred y
multicast `239.255.50.1`) y conexiones TCP locales al puerto que asigna el
sistema a cada sala.

Si el router bloquea tráfico UDP entre equipos, el anfitrión muestra su
`IP:puerto` en la parte superior de la partida y los demás pueden escribir
`IP:puerto#CODIGO` directamente en el campo de texto del menú.

## Instalación manual / Windows

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 game.py
```

En Windows usa `python` en lugar de `python3` y activa con
`.venv\Scripts\activate`. El menú es el mismo; no necesitas el script Bash.

## Conexión directa opcional (servidor dedicado)

Para pruebas técnicas o redes con más jugadores configurables:

```bash
python3 server.py --port 5000 --max-players 8
python3 game.py --host 127.0.0.1 --port 5000
```

En otra computadora reemplaza `127.0.0.1` por la IP del servidor. Esta modalidad
separada no utiliza códigos ni se anuncia en el menú.

## Threads y protocolo

- `lobby.py`: menú de salas con escaneo LAN automático en segundo plano; las
  operaciones de red corren en hilos separados y entregan resultados al hilo
  gráfico de forma segura.
- `rooms.py`: descubrimiento UDP por broadcast en todas las interfaces activas
  y multicast (`239.255.50.1:5001`), listado automático de salas con contador de
  jugadores en vivo y fallback por `IP:puerto#CODIGO`.
- `server.py`: hilo principal con simulación autoritativa a 60 Hz; hilo de
  aceptación, receptor por cliente y emisor de estados a 30 Hz para múltiples
  clientes simultáneos. Un `Lock` protege el mundo y las entradas. La escritura
  de red ocurre fuera del lock.
- `game.py`: Pygame en el hilo principal con soporte visual y marcador para
  múltiples jugadores; un hilo recibe estados por una cola segura.
- `network.py`: JSON delimitado por saltos de línea, con tamaño limitado y
  reconstrucción de mensajes que TCP fragmenta o agrupa.
- `world.py`: física independiente de Pygame con spawns dinámicos. Los clientes
  envían botones, nunca posiciones ni puntuaciones.

Prototipo de LAN: no incluye predicción, interpolación ni reconexión automática.
Los códigos identifican salas locales y no son una autenticación para Internet.

## Verificar

```bash
python3 -m unittest discover -s tests -v
```
