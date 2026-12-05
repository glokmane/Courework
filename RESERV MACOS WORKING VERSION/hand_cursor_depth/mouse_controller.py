"""
Контроллер мыши и клавиатуры для macOS.
Использует высокоскоростной нативный Apple CoreGraphics (Quartz) с гарантированной защитой от сбоев
и автоматическим переключением на PyAutoGUI.
"""

import time
import math
from typing import Tuple, Optional
import pyautogui

# Отключаем задержку pyautogui для максимальной отзывчивости
pyautogui.PAUSE = 0.0
pyautogui.FAILSAFE = False

# Проверка доступности Quartz CoreGraphics
QUARTZ_AVAILABLE = False
try:
    import Quartz.CoreGraphics as CG
    QUARTZ_AVAILABLE = True
except ImportError:
    QUARTZ_AVAILABLE = False


class MouseController:
    """Управление курсором, кликами, перетаскиванием, скроллом и зумом с обработкой ошибок."""
    def __init__(self):
        try:
            self.screen_width, self.screen_height = pyautogui.size()
        except Exception:
            self.screen_width, self.screen_height = 1440, 900

        self.is_quartz = QUARTZ_AVAILABLE
        self.is_dragging = False
        self.last_pos = (int(self.screen_width / 2), int(self.screen_height / 2))
        self.frozen_pos: Optional[Tuple[int, int]] = None
        self.freeze_until_time: float = 0.0

        # Виртуальные коды клавиш macOS для масштабирования:
        # 24: '=', 27: '-', 29: '0'
        self.VK_EQUAL = 24
        self.VK_MINUS = 27
        self.VK_ZERO = 29

    def freeze(self, duration_ms: int = 100):
        """Временно фиксирует позицию курсора на доли секунды во время клика."""
        self.frozen_pos = self.last_pos
        self.freeze_until_time = time.time() + (duration_ms / 1000.0)

    def move_to(self, x: float, y: float):
        """Безопасное перемещение курсора в координаты (x, y)."""
        now = time.time()
        if now < self.freeze_until_time and self.frozen_pos is not None:
            target_x, target_y = self.frozen_pos
        else:
            self.frozen_pos = None
            # Защита от NaN и Inf
            if math.isnan(x) or math.isinf(x):
                x = self.last_pos[0]
            if math.isnan(y) or math.isinf(y):
                y = self.last_pos[1]

            target_x = max(0, min(int(x), self.screen_width - 1))
            target_y = max(0, min(int(y), self.screen_height - 1))

        self.last_pos = (target_x, target_y)

        if self.is_quartz:
            try:
                pt = CG.CGPoint(target_x, target_y)
                if self.is_dragging:
                    event = CG.CGEventCreateMouseEvent(None, CG.kCGEventLeftMouseDragged, pt, CG.kCGMouseButtonLeft)
                else:
                    event = CG.CGEventCreateMouseEvent(None, CG.kCGEventMouseMoved, pt, CG.kCGMouseButtonLeft)
                if event is not None:
                    CG.CGEventPost(CG.kCGHIDEventTap, event)
                    return
            except Exception:
                pass

        # Резервный вызов через PyAutoGUI
        try:
            if self.is_dragging:
                pyautogui.dragTo(target_x, target_y, button='left')
            else:
                pyautogui.moveTo(target_x, target_y)
        except Exception:
            pass

    def left_click(self):
        """Одиночный левый клик (ЛКМ)."""
        x, y = self.last_pos
        if self.is_quartz:
            try:
                pt = CG.CGPoint(x, y)
                down = CG.CGEventCreateMouseEvent(None, CG.kCGEventLeftMouseDown, pt, CG.kCGMouseButtonLeft)
                up = CG.CGEventCreateMouseEvent(None, CG.kCGEventLeftMouseUp, pt, CG.kCGMouseButtonLeft)
                if down and up:
                    CG.CGEventPost(CG.kCGHIDEventTap, down)
                    time.sleep(0.01)
                    CG.CGEventPost(CG.kCGHIDEventTap, up)
                    return
            except Exception:
                pass

        try:
            pyautogui.click(x, y, button='left')
        except Exception:
            pass

    def right_click(self):
        """Правый клик (ПКМ)."""
        x, y = self.last_pos
        if self.is_quartz:
            try:
                pt = CG.CGPoint(x, y)
                down = CG.CGEventCreateMouseEvent(None, CG.kCGEventRightMouseDown, pt, CG.kCGMouseButtonRight)
                up = CG.CGEventCreateMouseEvent(None, CG.kCGEventRightMouseUp, pt, CG.kCGMouseButtonRight)
                if down and up:
                    CG.CGEventPost(CG.kCGHIDEventTap, down)
                    time.sleep(0.01)
                    CG.CGEventPost(CG.kCGHIDEventTap, up)
                    return
            except Exception:
                pass

        try:
            pyautogui.click(x, y, button='right')
        except Exception:
            pass

    def start_drag(self):
        """Начало перетаскивания (зажатие кнопки мыши)."""
        if not self.is_dragging:
            self.is_dragging = True
            x, y = self.last_pos
            if self.is_quartz:
                try:
                    pt = CG.CGPoint(x, y)
                    down = CG.CGEventCreateMouseEvent(None, CG.kCGEventLeftMouseDown, pt, CG.kCGMouseButtonLeft)
                    if down:
                        CG.CGEventPost(CG.kCGHIDEventTap, down)
                        return
                except Exception:
                    pass
            try:
                pyautogui.mouseDown(button='left')
            except Exception:
                pass

    def stop_drag(self):
        """Завершение перетаскивания (отпускание кнопки мыши)."""
        if self.is_dragging:
            self.is_dragging = False
            x, y = self.last_pos
            if self.is_quartz:
                try:
                    pt = CG.CGPoint(x, y)
                    up = CG.CGEventCreateMouseEvent(None, CG.kCGEventLeftMouseUp, pt, CG.kCGMouseButtonLeft)
                    if up:
                        CG.CGEventPost(CG.kCGHIDEventTap, up)
                        return
                except Exception:
                    pass
            try:
                pyautogui.mouseUp(button='left')
            except Exception:
                pass

    def scroll(self, delta_y: float, delta_x: float = 0.0):
        """
        Плавная прокрутка страницы.
        Использует корректную сигнатуру CGEventCreateScrollWheelEvent.
        Никогда не вызывает сбоев благодаря встроенным проверкам.
        """
        if math.isnan(delta_y) or math.isinf(delta_y):
            return

        dy = int(delta_y)
        if dy == 0:
            return

        if self.is_quartz:
            try:
                # В macOS Quartz CGEventCreateScrollWheelEvent принимает 4 аргумента:
                # source: None
                # units: kCGScrollEventUnitPixel (0) для плавного трекпад-скролла
                # wheelCount: 1 (ось Y)
                # wheel1: dy (пиксели скролла)
                event = CG.CGEventCreateScrollWheelEvent(None, CG.kCGScrollEventUnitPixel, 1, dy)
                if event is not None:
                    CG.CGEventPost(CG.kCGHIDEventTap, event)
                    return
            except Exception:
                pass

        # Резервный вариант через PyAutoGUI
        try:
            clicks = int(dy / 8.0)
            if clicks == 0:
                clicks = 1 if dy > 0 else -1
            pyautogui.scroll(clicks)
        except Exception:
            pass

    def zoom_in(self):
        """Приближение страницы (Cmd + '+')."""
        if self.is_quartz:
            if self._send_key_combination(self.VK_EQUAL, [CG.kCGEventFlagMaskCommand]):
                return
        try:
            pyautogui.hotkey('command', '=')
        except Exception:
            pass

    def zoom_out(self):
        """Отдаление страницы (Cmd + '-')."""
        if self.is_quartz:
            if self._send_key_combination(self.VK_MINUS, [CG.kCGEventFlagMaskCommand]):
                return
        try:
            pyautogui.hotkey('command', '-')
        except Exception:
            pass

    def zoom_reset(self):
        """Сброс масштаба страницы (Cmd + '0')."""
        if self.is_quartz:
            if self._send_key_combination(self.VK_ZERO, [CG.kCGEventFlagMaskCommand]):
                return
        try:
            pyautogui.hotkey('command', '0')
        except Exception:
            pass

    def _send_key_combination(self, keycode: int, flags: list) -> bool:
        """Отправка сочетания клавиш через Quartz с проверкой на ошибки."""
        try:
            flag_mask = 0
            for f in flags:
                flag_mask |= f

            down = CG.CGEventCreateKeyboardEvent(None, keycode, True)
            up = CG.CGEventCreateKeyboardEvent(None, keycode, False)

            if down and up:
                CG.CGEventSetFlags(down, flag_mask)
                CG.CGEventSetFlags(up, flag_mask)
                CG.CGEventPost(CG.kCGHIDEventTap, down)
                time.sleep(0.01)
                CG.CGEventPost(CG.kCGHIDEventTap, up)
                return True
        except Exception:
            pass
        return False
