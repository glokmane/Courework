#!/usr/bin/env bash

# ==============================================================================
# Air Darts Pro — Запуск игры вместе с приложением управления жестами
# ==============================================================================

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PARENT_DIR="$(dirname "$SCRIPT_DIR")"

# Поиск виртуального окружения
if [ -f "$PARENT_DIR/hand_mouse_env/bin/python3" ]; then
    PYTHON_EXEC="$PARENT_DIR/hand_mouse_env/bin/python3"
elif [ -f "$SCRIPT_DIR/venv/bin/python3" ]; then
    PYTHON_EXEC="$SCRIPT_DIR/venv/bin/python3"
else
    PYTHON_EXEC="python3"
fi

export MPLCONFIGDIR="/tmp/matplotlib_cache"

echo "=========================================================="
echo "🎯  Запуск Air Darts Pro и 3D-трекинга жестов с глубиной..."
echo "=========================================================="

# 1. Открываем игру Дартс в браузере по умолчанию (Safari / Chrome)
open "$SCRIPT_DIR/darts_game.html"
sleep 1

# 2. Запускаем приложение Air Mouse Pro
cd "$SCRIPT_DIR"
"$PYTHON_EXEC" main.py "$@"
