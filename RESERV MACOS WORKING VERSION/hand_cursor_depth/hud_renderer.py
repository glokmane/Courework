"""
Высокопроизводительный модуль отрисовки визуального интерфейса (HUD / Overlay).
Оптимизирован для 30-60 FPS:
- Полный отказ от копирования всего кадра (zero full-frame copies)
- Быстрое наложение полупрозрачности только на небольшие области (ROI blending)
- Легковесная векторная графика
"""

import cv2
import numpy as np
from typing import List, Tuple, Optional, Any
from config import Config
from hand_detector import HandData
from gesture_engine import GestureAction, GestureState


class HudRenderer:
    def __init__(self):
        # Цветовая палитра BGR
        self.COLOR_BG_DARK = (24, 24, 28)
        self.COLOR_ACCENT_GREEN = (80, 230, 120)    # ЛКМ (Указательный)
        self.COLOR_ACCENT_PURPLE = (220, 80, 220)   # ПКМ (Средний)
        self.COLOR_ACCENT_BLUE = (255, 170, 40)     # Скролл (Безымянный)
        self.COLOR_ACCENT_YELLOW = (40, 220, 255)   # Зум (Мизинец)
        self.COLOR_WHITE = (245, 245, 245)
        self.COLOR_GRAY = (140, 140, 150)
        self.COLOR_BOX = (0, 220, 255)

    def draw_active_box(self, frame, w: int, h: int, box: Optional[Tuple[float, float, float, float]] = None):
        """Рисует рамку активной зоны без тяжелого копирования кадра."""
        if box is not None:
            b_left, b_top, b_right, b_bottom = box
        else:
            b_left, b_top, b_right, b_bottom = Config.BOX_LEFT, Config.BOX_TOP, Config.BOX_RIGHT, Config.BOX_BOTTOM

        x1 = int(b_left * w)
        y1 = int(b_top * h)
        x2 = int(b_right * w)
        y2 = int(b_bottom * h)

        # Тонкая рамка (прямая отрисовка без addWeighted)
        cv2.rectangle(frame, (x1, y1), (x2, y2), (70, 130, 180), 1, cv2.LINE_AA)

        # Выделенные стильные уголки
        corner_len = 20
        thickness = 2
        c = self.COLOR_BOX

        cv2.line(frame, (x1, y1), (x1 + corner_len, y1), c, thickness, cv2.LINE_AA)
        cv2.line(frame, (x1, y1), (x1, y1 + corner_len), c, thickness, cv2.LINE_AA)

        cv2.line(frame, (x2, y1), (x2 - corner_len, y1), c, thickness, cv2.LINE_AA)
        cv2.line(frame, (x2, y1), (x2, y1 + corner_len), c, thickness, cv2.LINE_AA)

        cv2.line(frame, (x1, y2), (x1 + corner_len, y2), c, thickness, cv2.LINE_AA)
        cv2.line(frame, (x1, y2), (x1, y2 - corner_len), c, thickness, cv2.LINE_AA)

        cv2.line(frame, (x2, y2), (x2 - corner_len, y2), c, thickness, cv2.LINE_AA)
        cv2.line(frame, (x2, y2), (x2, y2 - corner_len), c, thickness, cv2.LINE_AA)

        cv2.putText(frame, "ACTIVE ZONE", (x1 + 6, y1 - 6),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.35, self.COLOR_GRAY, 1, cv2.LINE_AA)

    def draw_badge(self, frame, text: str, pos: Tuple[int, int], bg_color: Tuple[int, int, int]):
        """Рисует плашку статуса с текстом."""
        font = cv2.FONT_HERSHEY_SIMPLEX
        scale = 0.50
        thickness = 2
        text_size, _ = cv2.getTextSize(text, font, scale, thickness)
        tw, th = text_size

        pad_x, pad_y = 10, 5
        x, y = pos
        x2 = x + tw + pad_x * 2
        y2 = y + th + pad_y * 2

        cv2.rectangle(frame, (x, y), (x2, y2), bg_color, -1, cv2.LINE_AA)
        cv2.rectangle(frame, (x, y), (x2, y2), self.COLOR_WHITE, 1, cv2.LINE_AA)
        cv2.putText(frame, text, (x + pad_x, y + th + pad_y - 2),
                    font, scale, self.COLOR_WHITE, thickness, cv2.LINE_AA)

    def draw_touch_bars(self, frame, w: int, action: GestureAction, enter_th: float = Config.INDEX_TOUCH_ENTER):
        """Отрисовывает 4 индикатора с двухпороговыми отметками гистерезиса."""
        panel_w = 175
        panel_x = w - panel_w - 8
        start_y = 8
        row_h = 12

        finger_items = [
            ("LMB: Index", action.touch_index, enter_th, self.COLOR_ACCENT_GREEN, action.active_finger_pair == 'index'),
            ("RMB: Middle", action.touch_middle, enter_th, self.COLOR_ACCENT_PURPLE, action.active_finger_pair == 'middle'),
            ("SCR: Ring", action.touch_ring, enter_th * 1.05, self.COLOR_ACCENT_BLUE, action.active_finger_pair == 'ring'),
            ("ZOM: Pinky", action.touch_pinky, enter_th * 1.10, self.COLOR_ACCENT_YELLOW, action.active_finger_pair == 'pinky')
        ]

        for i, (label, val, th_val, active_col, is_active) in enumerate(finger_items):
            y = start_y + i * (row_h + 2)
            text_col = active_col if is_active else self.COLOR_GRAY
            cv2.putText(frame, label, (panel_x, y + 8),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.28, text_col, 1, cv2.LINE_AA)

            bar_x = panel_x + 105
            bar_w = 60
            cv2.rectangle(frame, (bar_x, y), (bar_x + bar_w, y + row_h - 2), (40, 40, 45), -1)

            # Заполнение шкалы
            fill_ratio = max(0.0, min(1.0, 1.0 - (val / 0.75)))
            fill_len = int(bar_w * fill_ratio)
            col = active_col if is_active else (150, 150, 160)
            cv2.rectangle(frame, (bar_x, y), (bar_x + fill_len, y + row_h - 2), col, -1)

            # Маркер порога срабатывания (белая риска)
            th_ratio = max(0.0, min(1.0, 1.0 - (th_val / 0.75)))
            th_x = int(bar_x + bar_w * th_ratio)
            cv2.line(frame, (th_x, y), (th_x, y + row_h - 2), (255, 255, 255), 1, cv2.LINE_AA)

    def render(self, frame, action: GestureAction, hands: List[HandData], fps: float,
               active_box: Optional[Tuple[float, float, float, float]] = None,
               enter_th: float = Config.INDEX_TOUCH_ENTER,
               depth_data: Optional[Any] = None):
        """Отрисовывает интерфейс со сверхбыстрым ROI-блендингом и 3D-индикацией глубины."""
        h, w, _ = frame.shape

        # 1. Рамка активной зоны
        if Config.SHOW_ACTIVE_ZONE:
            self.draw_active_box(frame, w, h, box=active_box)

        # 2. Верхняя плашка: быстрое локальное затемнение только верхних 64 пикселей (ROI)
        header_h = 64
        header_roi = frame[0:header_h, :]
        dark_header = np.full_like(header_roi, (20, 20, 24))
        cv2.addWeighted(header_roi, 0.25, dark_header, 0.75, 0, header_roi)

        # Текст заголовка и FPS
        fps_color = (0, 255, 120) if fps >= 25 else ((0, 220, 255) if fps >= 18 else (50, 50, 255))
        cv2.putText(frame, "AIR MOUSE 3D", (12, 24),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.58, (0, 230, 255), 2, cv2.LINE_AA)
        cv2.putText(frame, f"FPS: {int(fps)}", (12, 46),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.45, fps_color, 2, cv2.LINE_AA)

        # Статус жеста
        state_colors = {
            GestureState.POINTER: (50, 180, 50),
            GestureState.CLICK: (0, 200, 255),
            GestureState.DRAGGING: (30, 140, 255),
            GestureState.RIGHT_CLICK: (180, 40, 200),
            GestureState.SCROLLING: (220, 120, 20),
            GestureState.ZOOMING: (220, 40, 140),
            GestureState.PAUSED: (40, 40, 220),
            GestureState.IDLE: (80, 80, 90)
        }
        badge_color = state_colors.get(action.state, (70, 70, 80))
        badge_text = f"MODE: {action.state.value}"
        self.draw_badge(frame, badge_text, (180, 10), badge_color)

        # Индикатор дистанции в шапке
        if depth_data is not None:
            zone_colors = {
                'close': (255, 200, 0),       # Циан
                'optimal': (80, 230, 120),    # Изумрудный
                'far': (40, 140, 255)         # Оранжевый
            }
            z_col = zone_colors.get(depth_data.depth_zone, (200, 200, 200))
            zone_names = {'close': 'БЛИЗКО', 'optimal': 'ОПТИМАЛЬНО', 'far': 'ДАЛЕКО'}
            z_badge = f"3D-Z: {depth_data.z_cm:.1f}cm [{zone_names.get(depth_data.depth_zone, '')}]"
            self.draw_badge(frame, z_badge, (340, 10), z_col)

        if action.info_text:
            cv2.putText(frame, action.info_text, (180, 52),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.42, self.COLOR_WHITE, 1, cv2.LINE_AA)

        # 3. Индикаторы пальцев
        self.draw_touch_bars(frame, w, action, enter_th=enter_th)

        # 4. Центр ладони с динамическим 3D-кольцом глубины
        if hands:
            hand = hands[0]
            palm_pt = hand.palm_center
            thumb_tip = hand.landmarks_px[4]

            # Размер прицела масштабируется по физической глубине Z
            if depth_data is not None:
                # Чем ближе рука к камере — тем больше кольцо
                ring_r = int(max(10, min(36, 16.0 * (50.0 / max(15.0, depth_data.z_cm)))))
            else:
                ring_r = 14

            # Прицел в центре ладони
            cv2.circle(frame, palm_pt, ring_r, badge_color, 2, cv2.LINE_AA)
            cv2.circle(frame, palm_pt, 3, (255, 255, 255), -1, cv2.LINE_AA)
            cv2.line(frame, (palm_pt[0] - ring_r - 6, palm_pt[1]), (palm_pt[0] - 4, palm_pt[1]), badge_color, 2, cv2.LINE_AA)
            cv2.line(frame, (palm_pt[0] + 4, palm_pt[1]), (palm_pt[0] + ring_r + 6, palm_pt[1]), badge_color, 2, cv2.LINE_AA)
            cv2.line(frame, (palm_pt[0], palm_pt[1] - ring_r - 6), (palm_pt[0], palm_pt[1] - 4), badge_color, 2, cv2.LINE_AA)
            cv2.line(frame, (palm_pt[0], palm_pt[1] + 4), (palm_pt[0], palm_pt[1] + ring_r + 6), badge_color, 2, cv2.LINE_AA)

            # Эффект Z-Push клика (волна в пространстве)
            if depth_data is not None and depth_data.is_z_push:
                cv2.circle(frame, palm_pt, ring_r + 14, (0, 240, 255), 3, cv2.LINE_AA)
                cv2.circle(frame, palm_pt, ring_r + 24, (0, 200, 255), 1, cv2.LINE_AA)

            # Метка дистанции прямо под ладонью
            if depth_data is not None:
                dist_label = f"Z: {int(depth_data.z_cm)}cm"
                cv2.putText(frame, dist_label, (palm_pt[0] - 18, palm_pt[1] + ring_r + 14),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.35, (0, 230, 255), 1, cv2.LINE_AA)

            # Линии касания пальцев с большим пальцем
            pair_targets = {
                'index': (8, self.COLOR_ACCENT_GREEN),
                'middle': (12, self.COLOR_ACCENT_PURPLE),
                'ring': (16, self.COLOR_ACCENT_BLUE),
                'pinky': (20, self.COLOR_ACCENT_YELLOW)
            }
            if action.active_finger_pair in pair_targets:
                target_idx, line_col = pair_targets[action.active_finger_pair]
                target_pt = hand.landmarks_px[target_idx]
                cv2.line(frame, thumb_tip, target_pt, line_col, 3, cv2.LINE_AA)
                cv2.circle(frame, thumb_tip, 8, line_col, -1, cv2.LINE_AA)
                cv2.circle(frame, target_pt, 8, line_col, -1, cv2.LINE_AA)

        # 5. Нижняя панель подсказок (ROI blending)
        footer_h = 30
        footer_roi = frame[h - footer_h:h, :]
        dark_footer = np.full_like(footer_roi, (18, 18, 22))
        cv2.addWeighted(footer_roi, 0.20, dark_footer, 0.80, 0, footer_roi)

        help_msg = " [Большой+Указ] ЛКМ | [Большой+Сред] ПКМ | [Большой+Безым] Скролл | [Большой+Мизин] Зум "
        cv2.putText(frame, help_msg, (8, h - 10),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.35, (210, 220, 230), 1, cv2.LINE_AA)

        controls_msg = "[P] Пауза  [Q] Выход"
        cw, _ = cv2.getTextSize(controls_msg, cv2.FONT_HERSHEY_SIMPLEX, 0.35, 1)[0]
        cv2.putText(frame, controls_msg, (w - cw - 10, h - 10),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.35, (100, 200, 255), 1, cv2.LINE_AA)

        return frame
