#!/usr/bin/env bash
# Ejecutar desde cualquier carpeta: ./jugar.sh
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

PYTHON="${PYTHON:-python3}"
if [[ ! -x .venv/bin/python ]]; then
    "$PYTHON" -m venv .venv
fi
if ! .venv/bin/python -c 'import pygame, websockets; assert pygame.IS_CE' >/dev/null 2>&1; then
    .venv/bin/python -m pip install -r requirements.txt
fi

# Cada persona abre una ventana y elige crear o unirse a una sala.
exec .venv/bin/python game.py "$@"
