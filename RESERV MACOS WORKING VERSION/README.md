# Резервная версия Hand Control X для macOS

- [hand_cursor_control](hand_cursor_control/) — управление курсором жестами.
- [hand_cursor_depth](hand_cursor_depth/) — управление жестами с оценкой глубины.

## Установка и запуск

Из этой папки в Терминале macOS выполните:

```bash
python3.9 -m venv hand_mouse_env
./hand_mouse_env/bin/python -m pip install -r requirements.txt
./hand_cursor_depth/run.sh
```

Для базовой версии запустите `./hand_cursor_control/run.sh`. При первом запуске разрешите доступ к камере и универсальному доступу, как описано в документации каждой версии.
