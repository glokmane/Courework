"""
Движок распознавания жестов руки с двухпороговым гистерезисом (Hysteresis Touch Engine).
Особенности:
- Исключает дребезг контактов пальцев (Schmitt trigger с отдельными порогами ENTER и EXIT)
- Временной дебаунс (подтверждение касания в течение нескольких кадров)
- Приоритетное удержание активного жеста (исключает случайные переключения между пальцами)
- Стабильный скролл и зум с защитой от скачков
"""

import time
import math
from enum import Enum
from typing import List, Tuple, Optional, Dict, Any
from config import Config
from hand_detector import HandData


class GestureState(Enum):
    IDLE = "IDLE"
    POINTER = "POINTER"
    CLICK = "CLICK"
    DRAGGING = "DRAGGING"
    RIGHT_CLICK = "RIGHT_CLICK"
    SCROLLING = "SCROLLING"
    ZOOMING = "ZOOMING"
    PAUSED = "PAUSED"


class FingerHysteresis:
    """Двухпороговый триггер Шмитта для надежного распознавания касания пальца."""
    def __init__(self, enter_th: float, exit_th: float, confirm_frames: int = 1):
        self.enter_th = enter_th
        self.exit_th = exit_th
        self.confirm_frames = confirm_frames
        self.is_active = False
        self.candidate_frames = 0

    def update(self, dist: float) -> bool:
        if not self.is_active:
            if dist <= self.enter_th:
                self.candidate_frames += 1
                if self.candidate_frames >= self.confirm_frames:
                    self.is_active = True
            else:
                self.candidate_frames = 0
        else:
            if dist > self.exit_th:
                self.candidate_frames = 0
                self.is_active = False

        return self.is_active

    def reset(self):
        self.is_active = False
        self.candidate_frames = 0


class GestureAction:
    def __init__(self,
                 state: GestureState,
                 screen_pos: Optional[Tuple[float, float]] = None,
                 action: Optional[str] = None,
                 scroll_dy: float = 0.0,
                 zoom_type: Optional[str] = None,
                 touch_index: float = 1.0,
                 touch_middle: float = 1.0,
                 touch_ring: float = 1.0,
                 touch_pinky: float = 1.0,
                 info_text: str = "",
                 active_finger_pair: Optional[str] = None):
        self.state = state
        self.screen_pos = screen_pos
        self.action = action              # 'left_click', 'right_click', 'start_drag', 'stop_drag', 'scroll'
        self.scroll_dy = scroll_dy
        self.zoom_type = zoom_type        # 'in', 'out', 'reset'
        self.touch_index = touch_index
        self.touch_middle = touch_middle
        self.touch_ring = touch_ring
        self.touch_pinky = touch_pinky
        self.info_text = info_text
        self.active_finger_pair = active_finger_pair  # 'index', 'middle', 'ring', 'pinky'


class GestureEngine:
    def __init__(self, screen_w: int, screen_h: int):
        self.screen_w = max(100, screen_w)
        self.screen_h = max(100, screen_h)

        # Двухпороговые триггеры для 4 пар пальцев
        self.dpi = 1.0
        self.touch_distance_enter = Config.INDEX_TOUCH_ENTER
        self.touch_distance_exit = Config.INDEX_TOUCH_EXIT
        self.auto_dpi_depth_comp = getattr(Config, 'AUTO_DPI_DEPTH_COMP', True)
        self.z_push_enabled = getattr(Config, 'Z_PUSH_CLICK_ENABLED', True)

        self.hysteresis = {
            'index': FingerHysteresis(Config.INDEX_TOUCH_ENTER, Config.INDEX_TOUCH_EXIT, Config.TOUCH_CONFIRM_FRAMES),
            'middle': FingerHysteresis(Config.MIDDLE_TOUCH_ENTER, Config.MIDDLE_TOUCH_EXIT, Config.TOUCH_CONFIRM_FRAMES),
            'ring': FingerHysteresis(Config.RING_TOUCH_ENTER, Config.RING_TOUCH_EXIT, Config.TOUCH_CONFIRM_FRAMES),
            'pinky': FingerHysteresis(Config.PINKY_TOUCH_ENTER, Config.PINKY_TOUCH_EXIT, Config.TOUCH_CONFIRM_FRAMES)
        }

        # Текущий зафиксированный активный палец (устраняет конкуренцию пальцев)
        self.locked_finger: Optional[str] = None

        # Состояния ЛКМ и Захвата (Указательный)
        self.is_touch_index = False
        self.touch_index_start_time = 0.0
        self.is_dragging = False
        self.last_left_click_time = 0.0

        # Состояния ПКМ (Средний)
        self.is_touch_middle = False
        self.last_right_click_time = 0.0

        # Состояния Скролла (Безымянный)
        self.prev_scroll_y: Optional[float] = None
        self.smooth_scroll_dy = 0.0

        # Состояния Зума (Мизинец)
        self.prev_zoom_y: Optional[float] = None
        self.last_zoom_time = 0.0

        # Двуручный зум
        self.prev_two_hand_dist: Optional[float] = None

        # Пауза
        self.is_paused = False

    def toggle_pause(self) -> bool:
        self.is_paused = not self.is_paused
        return self.is_paused

    def set_dpi(self, dpi: float):
        """Устанавливает DPI (чувствительность / скорость курсора)."""
        self.dpi = max(0.2, min(4.0, float(dpi)))

    def set_touch_distance(self, enter_th: float):
        """
        Устанавливает межпальцевое расстояние активации кнопки (порог клика).
        Автоматически пересчитывает гистерезис и адаптирует пороги для всех пальцев.
        """
        self.touch_distance_enter = max(0.12, min(0.70, float(enter_th)))
        self.touch_distance_exit = self.touch_distance_enter + 0.09

        # Указательный (ЛКМ / Захват)
        self.hysteresis['index'].enter_th = self.touch_distance_enter
        self.hysteresis['index'].exit_th = self.touch_distance_exit

        # Средний (ПКМ)
        self.hysteresis['middle'].enter_th = self.touch_distance_enter
        self.hysteresis['middle'].exit_th = self.touch_distance_exit

        # Безымянный (Скролл)
        self.hysteresis['ring'].enter_th = self.touch_distance_enter * 1.05
        self.hysteresis['ring'].exit_th = self.touch_distance_enter * 1.05 + 0.09

        # Мизинец (Зум)
        self.hysteresis['pinky'].enter_th = self.touch_distance_enter * 1.10
        self.hysteresis['pinky'].exit_th = self.touch_distance_enter * 1.10 + 0.09

    def get_active_box(self, custom_dpi: Optional[float] = None) -> Tuple[float, float, float, float]:
        """Возвращает нормализованные границы активной зоны (left, top, right, bottom) с учетом DPI."""
        dpi_val = custom_dpi if custom_dpi is not None else self.dpi
        cx = (Config.BOX_RIGHT + Config.BOX_LEFT) / 2.0
        cy = (Config.BOX_BOTTOM + Config.BOX_TOP) / 2.0
        base_half_w = (Config.BOX_RIGHT - Config.BOX_LEFT) / 2.0
        base_half_h = (Config.BOX_BOTTOM - Config.BOX_TOP) / 2.0

        half_w = base_half_w / max(0.1, dpi_val)
        half_h = base_half_h / max(0.1, dpi_val)

        return (
            max(0.02, cx - half_w),
            max(0.02, cy - half_h),
            min(0.98, cx + half_w),
            min(0.98, cy + half_h)
        )

    def map_to_screen(self, norm_x: float, norm_y: float, custom_dpi: Optional[float] = None) -> Tuple[float, float]:
        """Преобразует нормализованные координаты центра ладони в пиксели экрана с учетом DPI."""
        if math.isnan(norm_x) or math.isinf(norm_x):
            norm_x = 0.5
        if math.isnan(norm_y) or math.isinf(norm_y):
            norm_y = 0.5

        dpi_val = custom_dpi if custom_dpi is not None else self.dpi
        cx = (Config.BOX_RIGHT + Config.BOX_LEFT) / 2.0
        cy = (Config.BOX_BOTTOM + Config.BOX_TOP) / 2.0
        base_half_w = (Config.BOX_RIGHT - Config.BOX_LEFT) / 2.0
        base_half_h = (Config.BOX_BOTTOM - Config.BOX_TOP) / 2.0

        half_w = base_half_w / max(0.1, dpi_val)
        half_h = base_half_h / max(0.1, dpi_val)

        rel_x = (norm_x - cx) / (2.0 * half_w) + 0.5
        rel_y = (norm_y - cy) / (2.0 * half_h) + 0.5

        clamped_x = max(0.0, min(1.0, rel_x))
        clamped_y = max(0.0, min(1.0, rel_y))

        screen_x = clamped_x * self.screen_w
        screen_y = clamped_y * self.screen_h

        return screen_x, screen_y

    def process(self, hands: List[HandData], frame_w: int, frame_h: int, depth_data: Optional[Any] = None) -> GestureAction:
        now = time.time()

        if self.is_paused:
            return GestureAction(GestureState.PAUSED, info_text="Управление на паузе (Клавиша 'P')")

        if not hands:
            # Рука вышла из зоны видимости: безопасный сброс всех состояний
            action_name = None
            if self.is_dragging:
                self.is_dragging = False
                self.is_touch_index = False
                action_name = 'stop_drag'

            self.locked_finger = None
            for h in self.hysteresis.values():
                h.reset()

            self.prev_scroll_y = None
            self.prev_zoom_y = None
            self.prev_two_hand_dist = None
            return GestureAction(GestureState.IDLE, action=action_name, info_text="Покажите руку в камеру")

        # --- РЕЖИМ ДВУХ РУК (ДОПОЛНИТЕЛЬНЫЙ ЗУМ) ---
        if len(hands) >= 2:
            try:
                h1_center = hands[0].palm_center
                h2_center = hands[1].palm_center
                dist_px = math.hypot(h1_center[0] - h2_center[0], h1_center[1] - h2_center[1])
                norm_dist = dist_px / max(1.0, float(frame_w))

                zoom_action = None
                if self.prev_two_hand_dist is not None:
                    diff = norm_dist - self.prev_two_hand_dist
                    if abs(diff) > Config.ZOOM_TWO_HAND_THRESHOLD and (now - self.last_zoom_time) > Config.ZOOM_COOLDOWN_SEC:
                        zoom_action = 'in' if diff > 0 else 'out'
                        self.last_zoom_time = now
                        self.prev_two_hand_dist = norm_dist
                else:
                    self.prev_two_hand_dist = norm_dist

                return GestureAction(
                    GestureState.ZOOMING,
                    zoom_type=zoom_action,
                    info_text=f"Зум двумя руками: {'+' if zoom_action == 'in' else ('-' if zoom_action == 'out' else 'Разведите/сведите руки')}"
                )
            except Exception:
                pass

        self.prev_two_hand_dist = None

        # --- ОСНОВНАЯ РУКА: ЦЕНТР ЛАДОНИ УПРАВЛЯЕТ КУРСОРОМ ---
        primary_hand = hands[0]
        palm_norm_x, palm_norm_y = primary_hand.palm_center_norm

        # Компенсация чувствительности курсора в зависимости от расстояния до камеры
        effective_dpi = self.dpi
        if depth_data is not None and self.auto_dpi_depth_comp:
            effective_dpi = self.dpi * depth_data.z_comp_multiplier

        screen_x, screen_y = self.map_to_screen(palm_norm_x, palm_norm_y, custom_dpi=effective_dpi)

        # Вычисляем 3D-расстояния от большого пальца (4) до кончиков остальных пальцев
        d_index = primary_hand.get_norm_distance(4, 8)     # Указательный
        d_middle = primary_hand.get_norm_distance(4, 12)   # Средний
        d_ring = primary_hand.get_norm_distance(4, 16)     # Безымянный
        d_pinky = primary_hand.get_norm_distance(4, 20)    # Мизинец

        # Проверка воздушного клика Z-Push (движение руки вперед к экрану)
        if depth_data is not None and depth_data.is_z_push and self.z_push_enabled and not self.is_dragging:
            return GestureAction(
                GestureState.CLICK,
                screen_pos=(screen_x, screen_y),
                action='left_click',
                touch_index=d_index,
                touch_middle=d_middle,
                touch_ring=d_ring,
                touch_pinky=d_pinky,
                active_finger_pair='index',
                info_text=f"🚀 Z-Push Клик! ({depth_data.z_cm:.0f} см)"
            )
        d_ring = primary_hand.get_norm_distance(4, 16)     # Безымянный
        d_pinky = primary_hand.get_norm_distance(4, 20)    # Мизинец

        # Обновляем триггеры гистерезиса для каждого пальца
        dist_map = {
            'index': d_index,
            'middle': d_middle,
            'ring': d_ring,
            'pinky': d_pinky
        }

        # 1. Если палец уже зафиксирован — проверяем, остается ли он активным по порогу EXIT
        active_finger = None
        if self.locked_finger is not None:
            if self.hysteresis[self.locked_finger].update(dist_map[self.locked_finger]):
                active_finger = self.locked_finger
            else:
                self.locked_finger = None

        # 2. Если никакой палец не зафиксирован — ищем лучший кандидат на вход (ENTER)
        if active_finger is None:
            candidates = []
            for name, dist in dist_map.items():
                if self.hysteresis[name].update(dist):
                    # Приоритет пальцу с минимальным относительным расстоянием к порогу
                    ratio = dist / self.hysteresis[name].enter_th
                    candidates.append((name, ratio))

            if candidates:
                candidates.sort(key=lambda x: x[1])
                active_finger = candidates[0][0]
                self.locked_finger = active_finger

        # =========================================================================
        # 1. СРЕДНИЙ ПАЛЕЦ -> ПРАВЫЙ КЛИК (ПКМ)
        # =========================================================================
        if active_finger == 'middle':
            self.prev_scroll_y = None
            self.prev_zoom_y = None

            if not self.is_touch_middle and (now - self.last_right_click_time) > Config.CLICK_COOLDOWN_SEC:
                self.is_touch_middle = True
                self.last_right_click_time = now
                return GestureAction(
                    GestureState.RIGHT_CLICK,
                    screen_pos=(screen_x, screen_y),
                    action='right_click',
                    touch_index=d_index,
                    touch_middle=d_middle,
                    touch_ring=d_ring,
                    touch_pinky=d_pinky,
                    active_finger_pair='middle',
                    info_text="👉 Правый клик (ПКМ)"
                )
            return GestureAction(
                GestureState.RIGHT_CLICK,
                screen_pos=(screen_x, screen_y),
                touch_index=d_index,
                touch_middle=d_middle,
                touch_ring=d_ring,
                touch_pinky=d_pinky,
                active_finger_pair='middle',
                info_text="ПКМ (Удержание)"
            )
        else:
            self.is_touch_middle = False

        # =========================================================================
        # 2. БЕЗЫМЯННЫЙ ПАЛЕЦ -> СКРОЛЛ (ПРОКРУТКА)
        # =========================================================================
        if active_finger == 'ring':
            self.prev_zoom_y = None
            curr_y = palm_norm_y

            scroll_amount = 0.0
            if self.prev_scroll_y is not None:
                delta_y = curr_y - self.prev_scroll_y
                if abs(delta_y) > Config.SCROLL_DEADZONE:
                    direction = -1.0 if Config.NATURAL_SCROLLING else 1.0
                    raw_amount = delta_y * Config.SCROLL_SPEED_MULTIPLIER * 120.0 * direction
                    # Экспоненциальное сглаживание скорости скролла
                    self.smooth_scroll_dy = 0.70 * self.smooth_scroll_dy + 0.30 * raw_amount
                    scroll_amount = self.smooth_scroll_dy
                    self.prev_scroll_y = curr_y
            else:
                self.prev_scroll_y = curr_y
                self.smooth_scroll_dy = 0.0

            return GestureAction(
                GestureState.SCROLLING,
                screen_pos=(screen_x, screen_y),
                action='scroll' if abs(scroll_amount) > 0.1 else None,
                scroll_dy=scroll_amount,
                touch_index=d_index,
                touch_middle=d_middle,
                touch_ring=d_ring,
                touch_pinky=d_pinky,
                active_finger_pair='ring',
                info_text="📜 Скролл: двигайте ладонь Вверх / Вниз"
            )
        else:
            self.prev_scroll_y = None
            self.smooth_scroll_dy = 0.0

        # =========================================================================
        # 3. МИЗИНЕЦ -> ЗУМ (МАСШТАБИРОВАНИЕ НА САЙТАХ)
        # =========================================================================
        if active_finger == 'pinky':
            self.prev_scroll_y = None
            curr_y = palm_norm_y

            zoom_action = None
            if self.prev_zoom_y is not None:
                dy = self.prev_zoom_y - curr_y
                if abs(dy) > Config.ZOOM_HAND_DELTA_THRESHOLD and (now - self.last_zoom_time) > Config.ZOOM_COOLDOWN_SEC:
                    zoom_action = 'in' if dy > 0 else 'out'
                    self.last_zoom_time = now
                    self.prev_zoom_y = curr_y
            else:
                self.prev_zoom_y = curr_y

            return GestureAction(
                GestureState.ZOOMING,
                screen_pos=(screen_x, screen_y),
                zoom_type=zoom_action,
                touch_index=d_index,
                touch_middle=d_middle,
                touch_ring=d_ring,
                touch_pinky=d_pinky,
                active_finger_pair='pinky',
                info_text="🔍 Зум: Двигайте ладонь ВВЕРХ (+) или ВНИЗ (-)"
            )
        else:
            self.prev_zoom_y = None

        # =========================================================================
        # 4. УКАЗАТЕЛЬНЫЙ ПАЛЕЦ -> ЛКМ / ЗАХВАТ (DRAG & DROP)
        # =========================================================================
        if active_finger == 'index':
            if not self.is_touch_index:
                # Момент первого замыкания
                self.is_touch_index = True
                self.touch_index_start_time = now

            duration = now - self.touch_index_start_time

            # Удержание пальцев дольше порога переходит в режим захвата
            if duration >= Config.DRAG_HOLD_DELAY_SEC:
                drag_action = None
                if not self.is_dragging:
                    self.is_dragging = True
                    drag_action = 'start_drag'

                return GestureAction(
                    GestureState.DRAGGING,
                    screen_pos=(screen_x, screen_y),
                    action=drag_action,
                    touch_index=d_index,
                    touch_middle=d_middle,
                    touch_ring=d_ring,
                    touch_pinky=d_pinky,
                    active_finger_pair='index',
                    info_text="✊ Захват активен (перемещайте ладонь)"
                )
            else:
                return GestureAction(
                    GestureState.CLICK,
                    screen_pos=(screen_x, screen_y),
                    touch_index=d_index,
                    touch_middle=d_middle,
                    touch_ring=d_ring,
                    touch_pinky=d_pinky,
                    active_finger_pair='index',
                    info_text="👆 Клик ЛКМ..."
                )
        else:
            # Указательный палец разомкнут (выход по порогу EXIT)
            action_to_send = None
            if self.is_touch_index:
                duration = now - self.touch_index_start_time
                self.is_touch_index = False

                if self.is_dragging:
                    # Завершение захвата: отпускаем кнопку
                    self.is_dragging = False
                    action_to_send = 'stop_drag'
                elif duration < Config.DRAG_HOLD_DELAY_SEC:
                    # Быстрый четкий тап: одиночный клик ЛКМ
                    if (now - self.last_left_click_time) > Config.CLICK_COOLDOWN_SEC:
                        self.last_left_click_time = now
                        action_to_send = 'left_click'

            # =====================================================================
            # 5. СВОБОДНОЕ ПЕРЕМЕЩЕНИЕ КУРСОРА (ЦЕНТР ЛАДОНИ)
            # =====================================================================
            return GestureAction(
                GestureState.POINTER,
                screen_pos=(screen_x, screen_y),
                action=action_to_send,
                touch_index=d_index,
                touch_middle=d_middle,
                touch_ring=d_ring,
                touch_pinky=d_pinky,
                info_text="🎯 Курсор: двигайте ладонь"
            )
