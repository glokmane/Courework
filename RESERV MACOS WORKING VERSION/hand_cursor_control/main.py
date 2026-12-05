"""
Главный модуль приложения Air Mouse Pro.
Оптимизирован для 30-60 FPS с асинхронным захватом видео, zero-copy инференсом MediaPipe
и аппаратным ускорением Apple Silicon / macOS.
"""

import os
import sys
import time
import argparse

# Оптимизация кэша Matplotlib до импортов
os.environ["MPLCONFIGDIR"] = "/tmp/matplotlib_cache"

import cv2
import numpy as np
from config import Config
from camera_stream import ThreadedCamera
from filter import PointSmoother
from hand_detector import HandDetector
from mouse_controller import MouseController
from gesture_engine import GestureEngine, GestureState
from hud_renderer import HudRenderer
from analog_panel import AnalogControlPanel


def parse_args():
    parser = argparse.ArgumentParser(description="Air Mouse Pro - Высокопроизводительное управление жестами (30-60 FPS)")
    parser.add_argument("--camera", type=int, default=Config.CAMERA_INDEX, help="Индекс камеры (по умолчанию 0)")
    parser.add_argument("--width", type=int, default=Config.CAM_WIDTH, help=f"Ширина кадра (по умолчанию {Config.CAM_WIDTH})")
    parser.add_argument("--height", type=int, default=Config.CAM_HEIGHT, help=f"Высота кадра (по умолчанию {Config.CAM_HEIGHT})")
    parser.add_argument("--fps", type=int, default=Config.TARGET_FPS, help="Целевой FPS камеры (30 или 60)")
    parser.add_argument("--two-hands", action="store_true", help="Включить отслеживание 2 рук (по умолчанию 1 рука для максимального FPS)")
    parser.add_argument("--no-gui", action="store_true", help="Фоновый режим без окна предпросмотра")
    parser.add_argument("--sensitivity", type=float, default=1.0, help="Множитель чувствительности курсора (по умолчанию 1.0)")
    parser.add_argument("--darts", action="store_true", help="Автоматически открыть тестовую игру Дартс в браузере")
    return parser.parse_args()


def main():
    args = parse_args()

    # Запуск игры Дартс при передаче флага --darts
    if args.darts:
        darts_path = os.path.join(os.path.dirname(__file__), "darts_game.html")
        if os.path.exists(darts_path):
            import subprocess
            subprocess.Popen(["open", darts_path])
            print("🎯 Открыта игра Air Darts Pro в браузере!")

    print("=" * 60)
    print("🚀  Запуск Air Mouse Pro (Оптимизированная версия 30+ FPS)...")
    print("=" * 60)

    # 1. Асинхронный многопоточный захват видеопотока
    cam = ThreadedCamera(
        camera_index=args.camera,
        width=args.width,
        height=args.height,
        target_fps=args.fps
    ).start()

    if not cam.is_opened():
        print(f"❌ ОШИБКА: Не удалось открыть камеру с индексом {args.camera}.")
        print("💡 Совет для macOS: Проверьте доступ к Камере для вашего Терминала:")
        print("   Системные настройки -> Конфиденциальность и безопасность -> Камера")
        sys.exit(1)

    # 2. Инициализация MediaPipe с легкой моделью
    max_hands = 2 if args.two_hands else 1
    detector = HandDetector(
        max_hands=max_hands,
        model_complexity=Config.MODEL_COMPLEXITY,
        detection_conf=Config.MIN_DETECTION_CONFIDENCE,
        tracking_conf=Config.MIN_TRACKING_CONFIDENCE
    )

    smoother = PointSmoother(
        min_cutoff=Config.ONE_EURO_MIN_CUTOFF,
        beta=Config.ONE_EURO_BETA * args.sensitivity,
        deadzone=Config.DEADZONE_RADIUS
    )

    mouse = MouseController()
    gesture_engine = GestureEngine(mouse.screen_width, mouse.screen_height)
    hud = HudRenderer()

    # Инициализация аналоговой панели управления (2 регулятора: DPI и Дистанция клика)
    analog_panel = AnalogControlPanel(panel_w=270)
    gesture_engine.set_dpi(analog_panel.dpi)
    gesture_engine.set_touch_distance(analog_panel.touch_distance)
    smoother.set_dpi(analog_panel.dpi)

    print(f"🖥️  Экран: {mouse.screen_width} x {mouse.screen_height} px")
    print(f"⚡ Разрешение камеры: {args.width}x{args.height} @ {args.fps} FPS")
    print(f"✋ Руки: {'2 руки' if args.two_hands else '1 рука (максимальный FPS)'}")
    print(f"🎛️  Аналоговые регуляторы (справа в окне):")
    print(f"   [DPI / Чувствительность]:  {analog_panel.dpi:.2f}x ({int(analog_panel.dpi * 1000)} DPI)")
    print(f"   [Дистанция касания (Клик)]: {analog_panel.touch_distance:.2f}")
    print("   Настройка: мышью на панели справа или клавишами '['/']' (DPI) и '-'/'+' (Дистанция)")
    print("\n👉 Управление:")
    print("   [Ладонь]             - Перемещение курсора")
    print("   [Большой + Указат]   - ЛКМ / Удержание: Захват (Drag)")
    print("   [Большой + Средний]  - ПКМ")
    print("   [Большой + Безымян]  - Скролл страницы")
    print("   [Большой + Мизинец]  - Зум на сайтах")
    print("   [P] Пауза  |  [Q] Выход\n")

    prev_frame_time = time.time()
    fps = 30.0

    window_name = "Air Mouse Pro (High FPS)"
    total_window_w = args.width + analog_panel.panel_w
    if not args.no_gui:
        cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
        # Комфортный размер окна с учетом аналоговой панели справа
        cv2.resizeWindow(window_name, total_window_w, args.height)

        def on_mouse_event(event, x, y, flags, param):
            # Проверяем, находится ли клик/движение в области правой панели
            if x >= args.width:
                local_x = x - args.width
                local_y = y
                changed = analog_panel.handle_mouse_event(event, local_x, local_y, flags)
                if changed:
                    gesture_engine.set_dpi(analog_panel.dpi)
                    gesture_engine.set_touch_distance(analog_panel.touch_distance)
                    smoother.set_dpi(analog_panel.dpi)

        cv2.setMouseCallback(window_name, on_mouse_event)

    try:
        while True:
            try:
                ret, frame = cam.read()
                if not ret or frame is None:
                    time.sleep(0.002)
                    continue

                # Зеркальное отражение по горизонтали
                if Config.FLIP_HORIZONTAL:
                    frame = cv2.flip(frame, 1)

                curr_time = time.time()
                dt = curr_time - prev_frame_time
                prev_frame_time = curr_time
                if dt > 0:
                    fps = 0.92 * fps + 0.08 * (1.0 / dt)

                # 1. Детекция ключевых точек (zero-copy)
                hands = detector.process_frame(frame)

                # 2. Отрисовка скелета рук
                if Config.SHOW_LANDMARKS:
                    for hand in hands:
                        detector.draw_hand_skeleton(frame, hand)

                # 3. Распознавание жеста
                action = gesture_engine.process(hands, frame.shape[1], frame.shape[0])

                # 4. Выполнение действий с курсором
                if action.screen_pos and action.state in (
                    GestureState.POINTER,
                    GestureState.DRAGGING,
                    GestureState.CLICK,
                    GestureState.RIGHT_CLICK
                ):
                    sx, sy = smoother.smooth(action.screen_pos[0], action.screen_pos[1], curr_time)
                    mouse.move_to(sx, sy)

                # Одиночный левый клик (ЛКМ)
                if action.action == 'left_click':
                    mouse.freeze(Config.FREEZE_ON_CLICK_MS)
                    mouse.left_click()

                # Правый клик (ПКМ)
                elif action.action == 'right_click':
                    mouse.freeze(Config.FREEZE_ON_CLICK_MS)
                    mouse.right_click()

                # Начало захвата / перетаскивания (Drag)
                elif action.action == 'start_drag':
                    mouse.start_drag()

                # Окончание захвата / отпускание
                elif action.action == 'stop_drag':
                    mouse.stop_drag()

                # Прокрутка страницы (Scroll)
                elif action.action == 'scroll' and action.scroll_dy != 0.0:
                    mouse.scroll(action.scroll_dy)

                # Зум на сайтах / в приложениях (Zoom In / Out)
                if action.zoom_type == 'in':
                    mouse.zoom_in()
                elif action.zoom_type == 'out':
                    mouse.zoom_out()
                elif action.zoom_type == 'reset':
                    mouse.zoom_reset()

                # 5. Визуализация HUD и аналоговой панели управления
                if not args.no_gui:
                    active_box = gesture_engine.get_active_box()
                    hud.render(frame, action, hands, fps, active_box=active_box, enter_th=analog_panel.touch_distance)

                    # Отрисовка правой панели с аналоговыми переключателями
                    is_touching = (action.active_finger_pair == 'index' or action.state in (GestureState.CLICK, GestureState.DRAGGING))
                    panel_img = analog_panel.render(
                        height=frame.shape[0],
                        live_dist=action.touch_index,
                        is_touching=is_touching
                    )

                    # Объединяем видео и аналоговую панель справа
                    combined_view = np.hstack((frame, panel_img))
                    cv2.imshow(window_name, combined_view)

                    key = cv2.waitKey(1) & 0xFF
                    if key in (ord('q'), ord('Q'), 27):
                        print("\nЗавершение работы по команде пользователя...")
                        break
                    elif key in (ord('p'), ord('P')):
                        is_paused = gesture_engine.toggle_pause()
                        print(f"⏸️  Режим управления: {'ПАУЗА' if is_paused else 'АКТИВЕН'}")
                    elif key in (ord('['), ord('1')):
                        analog_panel.adjust_dpi(-0.05)
                        gesture_engine.set_dpi(analog_panel.dpi)
                        smoother.set_dpi(analog_panel.dpi)
                        print(f"🎛️  DPI: {analog_panel.dpi:.2f}x ({int(analog_panel.dpi * 1000)} DPI)")
                    elif key in (ord(']'), ord('2')):
                        analog_panel.adjust_dpi(+0.05)
                        gesture_engine.set_dpi(analog_panel.dpi)
                        smoother.set_dpi(analog_panel.dpi)
                        print(f"🎛️  DPI: {analog_panel.dpi:.2f}x ({int(analog_panel.dpi * 1000)} DPI)")
                    elif key in (ord('-'), ord('_'), ord('3')):
                        analog_panel.adjust_touch_distance(-0.02)
                        gesture_engine.set_touch_distance(analog_panel.touch_distance)
                        print(f"🎛️  Дистанция касания (Клик): {analog_panel.touch_distance:.2f}")
                    elif key in (ord('='), ord('+'), ord('4')):
                        analog_panel.adjust_touch_distance(+0.02)
                        gesture_engine.set_touch_distance(analog_panel.touch_distance)
                        print(f"🎛️  Дистанция касания (Клик): {analog_panel.touch_distance:.2f}")
                    elif key in (ord('0'),):
                        analog_panel.reset_defaults()
                        gesture_engine.set_dpi(analog_panel.dpi)
                        gesture_engine.set_touch_distance(analog_panel.touch_distance)
                        smoother.set_dpi(analog_panel.dpi)
                        print("🎛️  Сброс аналоговых регуляторов к значениям по умолчанию")
                    elif key in (ord('z'), ord('Z')):
                        mouse.zoom_reset()
                        print("🔍 Масштаб сброшен к 100% (Cmd + 0)")
                    elif key in (ord('r'), ord('R')):
                        smoother.reset()

            except Exception:
                time.sleep(0.005)

    except KeyboardInterrupt:
        print("\nПрерывание работы (Ctrl+C)...")
    finally:
        analog_panel.save_settings()
        mouse.stop_drag()
        cam.release()
        detector.close()
        if not args.no_gui:
            cv2.destroyAllWindows()
        print("✅ Air Mouse Pro успешно остановлен.")


if __name__ == "__main__":
    main()
