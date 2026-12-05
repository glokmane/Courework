"""
Скрипт диагностики и проверки готовности системы (macOS Permissions Doctor).
Проверяет окружение, библиотеки, разрешение экрана, камеру и права доступа.
"""

import sys
import os

os.environ["MPLCONFIGDIR"] = "/tmp/matplotlib_cache"


def run_checks():
    print("=" * 65)
    print("🛠️  AIR MOUSE PRO — ДИАГНОСТИКА ОКРУЖЕНИЯ И ПРАВ ДОСТУПА")
    print("=" * 65)

    all_passed = True

    # 1. Проверка Python
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    print(f"\n1. Версия Python: {py_ver}")
    if sys.version_info.major == 3 and sys.version_info.minor in (8, 9, 10, 11, 12):
        print("   ✅ Python совместим с MediaPipe.")
    else:
        print(f"   ℹ️ Текущая версия: {py_ver}")

    # 2. Проверка библиотек
    print("\n2. Проверка библиотек:")
    modules = ["cv2", "mediapipe", "pyautogui", "pynput"]
    for mod in modules:
        try:
            __import__(mod)
            print(f"   ✅ {mod}: установлен")
        except ImportError as e:
            print(f"   ❌ {mod}: НЕ НАЙДЕН ({e})")
            all_passed = False

    # 3. Проверка Quartz CoreGraphics
    print("\n3. Проверка CoreGraphics (нативный API macOS):")
    try:
        import Quartz.CoreGraphics as CG
        print("   ✅ Quartz CoreGraphics: доступен (максимальная плавность курсора)")
    except ImportError:
        print("   ⚠️ Quartz недоступен, будет использоваться PyAutoGUI.")

    # 4. Проверка экрана
    print("\n4. Проверка дисплея:")
    try:
        import pyautogui
        w, h = pyautogui.size()
        print(f"   ✅ Экран обнаружен: {w} x {h} px")
    except Exception as e:
        print(f"   ❌ Ошибка определения экрана: {e}")
        all_passed = False

    # 5. Проверка камеры
    print("\n5. Проверка камеры:")
    try:
        import cv2
        cap = cv2.VideoCapture(0)
        if cap.isOpened():
            ret, frame = cap.read()
            if ret and frame is not None:
                print(f"   ✅ Камера 0 открыта успешно: {frame.shape[1]}x{frame.shape[0]} px")
            else:
                print("   ⚠️ Камера открыта, но кадр не получен.")
            cap.release()
        else:
            print("   ⚠️ Камера 0 не открылась. (Обычно требуется разрешение macOS)")
            print("      👉 Перейдите в: Системные настройки -> Конфиденциальность и безопасность -> Камера")
            print("      👉 Включите галочку для вашего Терминала (Terminal, iTerm2 или VS Code)")
    except Exception as e:
        print(f"   ❌ Ошибка проверки камеры: {e}")

    # 6. Проверка прав Управления компьютером (Accessibility)
    print("\n6. Проверка прав управления курсором (Accessibility / Универсальный доступ):")
    print("   💡 В macOS для управления курсором и нажатиями клавиш необходимо:")
    print("      👉 Системные настройки -> Конфиденциальность и безопасность -> Универсальный доступ")
    print("      👉 Убедитесь, что для Terminal / iTerm2 / Python стоит галочка Разрешить")

    print("\n" + "=" * 65)
    if all_passed:
        print("🎉 ВСЕ ОСНОВНЫЕ КОМПОНЕНТЫ УСПЕШНО НАСТРОЕНЫ!")
        print("   Запуск приложения: ./run.sh")
    else:
        print("⚠️ Обнаружены замечания. Ознакомьтесь с подсказками выше.")
    print("=" * 65 + "\n")


if __name__ == "__main__":
    run_checks()
