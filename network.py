"""Mensajes JSON separados por salto de línea, con límite de tamaño."""
import json

MAX_LINE = 8192


def encode(message):
    return (json.dumps(message, separators=(',', ':'), allow_nan=False) + '\n').encode()


def messages(sock):
    buffer = b''
    while True:
        chunk = sock.recv(4096)
        if not chunk:
            return
        buffer += chunk
        while b'\n' in buffer:
            line, buffer = buffer.split(b'\n', 1)
            if len(line) > MAX_LINE:
                raise ValueError('Mensaje demasiado grande')
            message = json.loads(line)
            if not isinstance(message, dict):
                raise ValueError('Se esperaba un objeto JSON')
            yield message
        if len(buffer) > MAX_LINE:
            raise ValueError('Mensaje demasiado grande')
