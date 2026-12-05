#!/usr/bin/env bash

# ==============================================================================
# Air Mouse Pro — Скрипт быстрого запуска приложения
# ==============================================================================

# Директория проекта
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

# Оптимизация кэша Matplotlib для ускорения старта
export MPLCONFIGDIR="/tmp/matplotlib_cache"

echo "=========================================================="
echo "🖐️  Запуск Air Mouse 3D Pro (с пониманием глубины и 3D-матрицей)..."
echo "=========================================================="
echo "Python интерпретатор: $PYTHON_EXEC"

# Переход в директорию скрипта и запуск
cd "$SCRIPT_DIR"
"$PYTHON_EXEC" main.py "$@"
