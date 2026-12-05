"""
Модуль аналоговой панели управления (Analog Control Panel) для Air Mouse Pro.
Предоставляет 2 аналоговых регулятора:
1. DPI / Чувствительность курсора (скорость и зона движения руки)
2. Межпальцевое расстояние активации кнопки (порог клика при касании пальцев)

Оснащен:
- Живым датчиком расстояния между пальцами в реальном времени
- Быстрыми пресетами (чипами)
- Кнопкой сброса к значениям по умолчанию
- Полной поддержкой управления мышью (клик, перетаскивание, колесико) и клавиатурой
- Автосохранением настроек в user_settings.json
"""

import os
import json
import time
import math
from typing import Tuple, Optional, Dict, Any
import cv2
import numpy as np


class AnalogControlPanel:
    def __init__(self, panel_w: int = 270):
        self.panel_w = panel_w
        self.settings_file = os.path.join(os.path.dirname(__file__), "user_settings.json")

        # --- НАСТРОЙКИ DPI ---
        self.dpi_min = 0.30
        self.dpi_max = 3.00
        self.dpi_default = 1.00
        self.dpi = self.dpi_default

        # --- НАСТРОЙКИ ДИСТАНЦИИ КЛИКА (3D нормализованное расстояние) ---
        self.dist_min = 0.15
        self.dist_max = 0.65
        self.dist_default = 0.35
        self.touch_distance = self.dist_default

        # --- СОСТОЯНИЯ ИНТЕРФЕЙСА ---
        self.active_slider: Optional[str] = None  # 'dpi' или 'dist'
        self.hover_slider: Optional[str] = None
        self.hover_btn: Optional[str] = None
        self.mouse_pos: Tuple[int, int] = (-1, -1)
        self.is_dragging = False

        # Статусные сообщения и автосохранение
        self.status_msg = "Настройки активны"
        self.status_time = time.time()
        self.last_save_time = 0.0

        # Цветовая палитра BGR
        self.COLOR_BG = (22, 24, 28)
        self.COLOR_PANEL_BORDER = (45, 50, 60)
        self.COLOR_CYAN = (255, 200, 0)
        self.COLOR_CYAN_GLOW = (255, 230, 80)
        self.COLOR_EMERALD = (80, 230, 120)
        self.COLOR_EMERALD_GLOW = (120, 255, 160)
        self.COLOR_ORANGE = (30, 140, 255)
        self.COLOR_WHITE = (245, 245, 248)
        self.COLOR_GRAY = (140, 145, 155)
        self.COLOR_DARK_SLATE = (34, 38, 46)
        self.COLOR_TRACK = (14, 16, 20)

        # Пресеты
        self.dpi_presets = [
            ("0.7x", 0.70),
            ("1.0x", 1.00),
            ("1.5x", 1.50),
            ("2.2x", 2.20)
        ]

        self.dist_presets = [
            ("Плотное", 0.22),
            ("Норма", 0.35),
            ("Легкое", 0.48)
        ]

        # Загрузка сохраненных настроек
        self.load_settings()

    def load_settings(self):
        """Загружает сохраненные параметры из JSON-файла."""
        if os.path.exists(self.settings_file):
            try:
                with open(self.settings_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if "dpi" in data:
                        self.dpi = max(self.dpi_min, min(self.dpi_max, float(data["dpi"])))
                    if "touch_distance" in data:
                        self.touch_distance = max(self.dist_min, min(self.dist_max, float(data["touch_distance"])))
                    self.status_msg = "Загружены настройки"
                    self.status_time = time.time()
            except Exception as e:
                print(f"⚠️ Ошибка загрузки настроек: {e}")

    def save_settings(self):
        """Сохраняет параметры в JSON-файл."""
        try:
            data = {
                "dpi": round(self.dpi, 2),
                "touch_distance": round(self.touch_distance, 2)
            }
            with open(self.settings_file, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            self.status_msg = "✓ Сохранено в конфиг"
            self.status_time = time.time()
        except Exception as e:
            print(f"⚠️ Ошибка сохранения настроек: {e}")

    def reset_defaults(self):
        """Сброс параметров к заводским значениям."""
        self.dpi = self.dpi_default
        self.touch_distance = self.dist_default
        self.save_settings()
        self.status_msg = "Сброс к умолчанию"
        self.status_time = time.time()

    def adjust_dpi(self, delta: float):
        """Плавное изменение DPI с клавиатуры или колесика."""
        self.dpi = max(self.dpi_min, min(self.dpi_max, round(self.dpi + delta, 2)))
        self.save_settings()

    def adjust_touch_distance(self, delta: float):
        """Плавное изменение дистанции касания с клавиатуры или колесика."""
        self.touch_distance = max(self.dist_min, min(self.dist_max, round(self.touch_distance + delta, 2)))
        self.save_settings()

    def _get_layout(self, height: int):
        """Вычисляет координаты элементов с учетом высоты панели."""
        # Базовый размер 480
        scale = max(0.85, height / 480.0)
        track_x1 = 28
        track_w = self.panel_w - 56
        track_x2 = track_x1 + track_w

        return {
            "scale": scale,
            "track_x1": track_x1,
            "track_w": track_w,
            "track_x2": track_x2,
            # DPI Slider
            "dpi_y": int(86 * scale),
            "dpi_track_h": int(10 * scale),
            "dpi_ticks_y": int(112 * scale),
            "dpi_presets_y": int(158 * scale),
            # Dist Slider
            "dist_y": int(226 * scale),
            "dist_track_h": int(10 * scale),
            "dist_ticks_y": int(252 * scale),
            "dist_presets_y": int(296 * scale),
            # Live gauge
            "live_y": int(342 * scale),
            "live_h": int(18 * scale),
            # Reset button
            "reset_y": int(396 * scale),
            "reset_h": int(24 * scale)
        }

    def handle_mouse_event(self, event: int, x: int, y: int, flags: int) -> bool:
        """
        Обработка событий мыши в координатах панели.
        Возвращает True, если параметры изменились.
        """
        self.mouse_pos = (x, y)
        layout = self._get_layout(480)
        track_x1 = layout["track_x1"]
        track_w = layout["track_w"]
        changed = False

        # --- 1. ПЕРЕМЕЩЕНИЕ КУРСOPA ---
        if event == cv2.EVENT_MOUSEMOVE:
            if self.is_dragging and self.active_slider:
                rel_x = max(0.0, min(1.0, (x - track_x1) / float(track_w)))
                if self.active_slider == "dpi":
                    new_val = self.dpi_min + rel_x * (self.dpi_max - self.dpi_min)
                    self.dpi = round(new_val, 2)
                    changed = True
                elif self.active_slider == "dist":
                    new_val = self.dist_min + rel_x * (self.dist_max - self.dist_min)
                    self.touch_distance = round(new_val, 2)
                    changed = True

        # --- 2. НАЖАТИЕ ЛЕВОЙ КНОПКИ МЫШИ ---
        elif event == cv2.EVENT_LBUTTONDOWN:
            # Проверка клика по дорожке DPI (включая ручку)
            dpi_y = layout["dpi_y"]
            if (dpi_y - 12) <= y <= (dpi_y + 18) and (track_x1 - 10) <= x <= (track_x1 + track_w + 10):
                self.active_slider = "dpi"
                self.is_dragging = True
                rel_x = max(0.0, min(1.0, (x - track_x1) / float(track_w)))
                self.dpi = round(self.dpi_min + rel_x * (self.dpi_max - self.dpi_min), 2)
                changed = True

            # Проверка клика по дорожке Дистанции
            dist_y = layout["dist_y"]
            if (dist_y - 12) <= y <= (dist_y + 18) and (track_x1 - 10) <= x <= (track_x1 + track_w + 10):
                self.active_slider = "dist"
                self.is_dragging = True
                rel_x = max(0.0, min(1.0, (x - track_x1) / float(track_w)))
                self.touch_distance = round(self.dist_min + rel_x * (self.dist_max - self.dist_min), 2)
                changed = True

            # Проверка пресетов DPI
            dpi_py = layout["dpi_presets_y"]
            if dpi_py <= y <= (dpi_py + 20):
                chip_w = (track_w - 18) // 4
                for i, (label, val) in enumerate(self.dpi_presets):
                    bx = track_x1 + i * (chip_w + 6)
                    if bx <= x <= (bx + chip_w):
                        self.dpi = val
                        changed = True
                        self.save_settings()
                        break

            # Проверка пресетов Дистанции
            dist_py = layout["dist_presets_y"]
            if dist_py <= y <= (dist_py + 20):
                chip_w = (track_w - 12) // 3
                for i, (label, val) in enumerate(self.dist_presets):
                    bx = track_x1 + i * (chip_w + 6)
                    if bx <= x <= (bx + chip_w):
                        self.touch_distance = val
                        changed = True
                        self.save_settings()
                        break

            # Проверка кнопки Сброс
            reset_y = layout["reset_y"]
            reset_h = layout["reset_h"]
            if reset_y <= y <= (reset_y + reset_h) and track_x1 <= x <= (track_x1 + track_w):
                self.reset_defaults()
                changed = True

        # --- 3. ОТПУСКАНИЕ КНОПКИ МЫШИ ---
        elif event == cv2.EVENT_LBUTTONUP:
            if self.is_dragging:
                self.is_dragging = False
                self.active_slider = None
                self.save_settings()
                changed = True

        # --- 4. КОЛЕСИКО МЫШИ ---
        elif event == cv2.EVENT_MOUSEWHEEL:
            delta = 1 if flags > 0 else -1
            if y < layout["dist_y"] - 20:
                self.adjust_dpi(delta * 0.05)
            else:
                self.adjust_touch_distance(delta * 0.02)
            changed = True

        return changed

    def _draw_fader_knob(self, img: np.ndarray, cx: int, cy: int, accent_color: Tuple[int, int, int], is_active: bool):
        """Отрисовывает объемный металлический бегунок аналогового фейдера."""
        kw, kh = 22, 26
        x1 = cx - kw // 2
        y1 = cy - kh // 2
        x2 = x1 + kw
        y2 = y1 + kh

        # Тень под бегунком
        shadow_rect = (x1 + 2, y1 + 3, kw, kh)
        cv2.rectangle(img, (shadow_rect[0], shadow_rect[1]), (shadow_rect[0] + kw, shadow_rect[1] + kh), (10, 10, 14), -1)

        # Основное тело бегунка (металлический градиент)
        knob_color = (75, 80, 92) if not is_active else (90, 95, 110)
        cv2.rectangle(img, (x1, y1), (x2, y2), knob_color, -1)

        # Внутренний скос / светлый блик сверху
        cv2.line(img, (x1, y1), (x2 - 1, y1), (170, 180, 195), 1, cv2.LINE_AA)
        cv2.line(img, (x1, y1), (x1, y2 - 1), (150, 160, 175), 1, cv2.LINE_AA)
        cv2.line(img, (x2 - 1, y1), (x2 - 1, y2 - 1), (40, 44, 52), 1, cv2.LINE_AA)
        cv2.line(img, (x1, y2 - 1), (x2 - 1, y2 - 1), (30, 34, 40), 1, cv2.LINE_AA)

        # Рифленые канавки бегунка (Grip ridges)
        for dx in (-4, 0, 4):
            cv2.line(img, (cx + dx, y1 + 5), (cx + dx, y2 - 6), (42, 45, 54), 1, cv2.LINE_AA)

        # Центральная аналоговая риска / индикаторная линия
        glow_col = (255, 255, 255) if is_active else accent_color
        cv2.line(img, (cx, y1 + 2), (cx, y2 - 3), glow_col, 2, cv2.LINE_AA)

        # Окантовка
        border_col = accent_color if is_active else (130, 140, 155)
        cv2.rectangle(img, (x1, y1), (x2, y2), border_col, 1, cv2.LINE_AA)

    def render(self, height: int, live_dist: float = 1.0, is_touching: bool = False) -> np.ndarray:
        """
        Генерирует высококачественную графическую панель с 2 аналоговыми регуляторами.
        """
        panel = np.full((height, self.panel_w, 3), self.COLOR_BG, dtype=np.uint8)
        layout = self._get_layout(height)
        scale = layout["scale"]
        track_x1 = layout["track_x1"]
        track_w = layout["track_w"]
        track_x2 = layout["track_x2"]

        # Левая вертикальная граница панели (разделитель от видео)
        cv2.line(panel, (0, 0), (0, height), self.COLOR_PANEL_BORDER, 2)
        cv2.line(panel, (1, 0), (1, height), (32, 36, 44), 1)

        # =========================================================================
        # 1. ШАПКА ПАНЕЛИ (HEADER)
        # =========================================================================
        cv2.putText(panel, "AIR MOUSE PRO", (track_x1, int(24 * scale)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.52 * scale, self.COLOR_CYAN, 2, cv2.LINE_AA)
        cv2.putText(panel, "АНАЛОГОВОЕ УПРАВЛЕНИЕ", (track_x1, int(40 * scale)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.32 * scale, self.COLOR_GRAY, 1, cv2.LINE_AA)

        div_y1 = int(48 * scale)
        cv2.line(panel, (track_x1, div_y1), (track_x2, div_y1), self.COLOR_PANEL_BORDER, 1, cv2.LINE_AA)

        # =========================================================================
        # 2. РЕГУЛЯТОР 1: DPI / ЧУВСТВИТЕЛЬНОСТЬ МЫШИ
        # =========================================================================
        dpi_val_str = f"{self.dpi:.2f}x ({int(self.dpi * 1000)} DPI)"
        cv2.putText(panel, "DPI ЧУВСТВИТЕЛЬНОСТЬ", (track_x1, int(66 * scale)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.36 * scale, self.COLOR_WHITE, 1, cv2.LINE_AA)

        tw, _ = cv2.getTextSize(dpi_val_str, cv2.FONT_HERSHEY_SIMPLEX, 0.35 * scale, 1)[0]
        cv2.putText(panel, dpi_val_str, (track_x2 - tw, int(66 * scale)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.35 * scale, self.COLOR_CYAN, 1, cv2.LINE_AA)

        # Дорожка фейдера DPI
        dpi_y = layout["dpi_y"]
        dpi_h = layout["dpi_track_h"]
        cv2.rectangle(panel, (track_x1, dpi_y), (track_x2, dpi_y + dpi_h), self.COLOR_TRACK, -1)
        cv2.rectangle(panel, (track_x1, dpi_y), (track_x2, dpi_y + dpi_h), (50, 56, 68), 1, cv2.LINE_AA)

        # Заполнение дорожки
        t_dpi = (self.dpi - self.dpi_min) / (self.dpi_max - self.dpi_min)
        knob_dpi_x = track_x1 + int(t_dpi * track_w)
        cv2.rectangle(panel, (track_x1 + 1, dpi_y + 2), (knob_dpi_x, dpi_y + dpi_h - 2), (180, 140, 20), -1)

        # Градуировочные деления шкалы (Ticks)
        ticks_dpi = [
            (0.40, "0.4"),
            (1.00, "1.0"),
            (1.50, "1.5"),
            (2.20, "2.2"),
            (3.00, "3.0")
        ]
        ticks_y = layout["dpi_ticks_y"]
        for val, label in ticks_dpi:
            rel = (val - self.dpi_min) / (self.dpi_max - self.dpi_min)
            tx = track_x1 + int(rel * track_w)
            cv2.line(panel, (tx, dpi_y + dpi_h + 2), (tx, dpi_y + dpi_h + 6), (120, 130, 145), 1, cv2.LINE_AA)
            lw, _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.28 * scale, 1)[0]
            cv2.putText(panel, label, (tx - lw // 2, ticks_y),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.28 * scale, self.COLOR_GRAY, 1, cv2.LINE_AA)

        # Бегунок DPI
        is_dpi_active = (self.active_slider == "dpi")
        self._draw_fader_knob(panel, knob_dpi_x, dpi_y + dpi_h // 2, self.COLOR_CYAN, is_dpi_active)

        # Статус / режим DPI
        mode_y = int(136 * scale)
        if self.dpi < 0.85:
            mode_text = "[ ТОЧНОСТЬ: МАКС. ПРИЦЕЛ ]"
            mode_col = self.COLOR_CYAN
        elif self.dpi <= 1.60:
            mode_text = "[ БАЛАНС: ОПТИМАЛЬНО ]"
            mode_col = self.COLOR_EMERALD
        else:
            mode_text = "[ СКОРОСТЬ: МИНИМУМ ДВИЖЕНИЙ ]"
            mode_col = self.COLOR_ORANGE
        cv2.putText(panel, mode_text, (track_x1, mode_y),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.31 * scale, mode_col, 1, cv2.LINE_AA)

        # Пресеты DPI (чипы)
        dpi_py = layout["dpi_presets_y"]
        chip_w = (track_w - 18) // 4
        chip_h = int(18 * scale)
        for i, (label, val) in enumerate(self.dpi_presets):
            bx = track_x1 + i * (chip_w + 6)
            is_selected = abs(self.dpi - val) < 0.05
            btn_bg = (40, 46, 58) if not is_selected else (60, 70, 88)
            btn_border = self.COLOR_CYAN if is_selected else (60, 68, 80)
            text_col = self.COLOR_WHITE if is_selected else self.COLOR_GRAY

            cv2.rectangle(panel, (bx, dpi_py), (bx + chip_w, dpi_py + chip_h), btn_bg, -1)
            cv2.rectangle(panel, (bx, dpi_py), (bx + chip_w, dpi_py + chip_h), btn_border, 1, cv2.LINE_AA)
            bw, _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.29 * scale, 1)[0]
            cv2.putText(panel, label, (bx + (chip_w - bw) // 2, dpi_py + int(13 * scale)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.29 * scale, text_col, 1, cv2.LINE_AA)

        # Разделитель между блоками
        div_y2 = int(188 * scale)
        cv2.line(panel, (track_x1, div_y2), (track_x2, div_y2), self.COLOR_PANEL_BORDER, 1, cv2.LINE_AA)

        # =========================================================================
        # 3. РЕГУЛЯТОР 2: МЕЖПАЛЬЦЕВОЕ РАССТОЯНИЕ АКТИВАЦИИ КЛИКА
        # =========================================================================
        dist_val_str = f"Порог: {self.touch_distance:.2f}"
        cv2.putText(panel, "ДИСТАНЦИЯ КЛИКА", (track_x1, int(206 * scale)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.36 * scale, self.COLOR_WHITE, 1, cv2.LINE_AA)

        tw2, _ = cv2.getTextSize(dist_val_str, cv2.FONT_HERSHEY_SIMPLEX, 0.35 * scale, 1)[0]
        cv2.putText(panel, dist_val_str, (track_x2 - tw2, int(206 * scale)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.35 * scale, self.COLOR_EMERALD, 1, cv2.LINE_AA)

        # Дорожка фейдера Дистанции
        dist_y = layout["dist_y"]
        dist_h = layout["dist_track_h"]
        cv2.rectangle(panel, (track_x1, dist_y), (track_x2, dist_y + dist_h), self.COLOR_TRACK, -1)
        cv2.rectangle(panel, (track_x1, dist_y), (track_x2, dist_y + dist_h), (50, 56, 68), 1, cv2.LINE_AA)

        # Заполнение дорожки
        t_dist = (self.touch_distance - self.dist_min) / (self.dist_max - self.dist_min)
        knob_dist_x = track_x1 + int(t_dist * track_w)
        cv2.rectangle(panel, (track_x1 + 1, dist_y + 2), (knob_dist_x, dist_y + dist_h - 2), (40, 140, 70), -1)

        # Градуировочные деления шкалы
        ticks_dist = [
            (0.18, "0.18"),
            (0.28, "0.28"),
            (0.38, "0.38"),
            (0.50, "0.50"),
            (0.65, "0.65")
        ]
        ticks_dist_y = layout["dist_ticks_y"]
        for val, label in ticks_dist:
            rel = (val - self.dist_min) / (self.dist_max - self.dist_min)
            tx = track_x1 + int(rel * track_w)
            cv2.line(panel, (tx, dist_y + dist_h + 2), (tx, dist_y + dist_h + 6), (120, 130, 145), 1, cv2.LINE_AA)
            lw, _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.28 * scale, 1)[0]
            cv2.putText(panel, label, (tx - lw // 2, ticks_dist_y),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.28 * scale, self.COLOR_GRAY, 1, cv2.LINE_AA)

        # Бегунок Дистанции
        is_dist_active = (self.active_slider == "dist")
        self._draw_fader_knob(panel, knob_dist_x, dist_y + dist_h // 2, self.COLOR_EMERALD, is_dist_active)

        # Описание режима чувствительности касания
        dist_mode_y = int(274 * scale)
        if self.touch_distance <= 0.26:
            dist_desc = "[ ТОЛЬКО ПЛОТНОЕ ПРИКОСНОВЕНИЕ ]"
            dist_desc_col = self.COLOR_CYAN
        elif self.touch_distance <= 0.40:
            dist_desc = "[ СТАНДАРТНОЕ КАСАНИЕ ПАЛЬЦЕВ ]"
            dist_desc_col = self.COLOR_EMERALD
        else:
            dist_desc = "[ ЛЕГКИЙ БЕСКОНТАКТНЫЙ ЩИПОК ]"
            dist_desc_col = self.COLOR_ORANGE
        cv2.putText(panel, dist_desc, (track_x1, dist_mode_y),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.31 * scale, dist_desc_col, 1, cv2.LINE_AA)

        # Пресеты Дистанции (чипы)
        dist_py = layout["dist_presets_y"]
        chip_dist_w = (track_w - 12) // 3
        for i, (label, val) in enumerate(self.dist_presets):
            bx = track_x1 + i * (chip_dist_w + 6)
            is_selected = abs(self.touch_distance - val) < 0.04
            btn_bg = (40, 46, 58) if not is_selected else (45, 75, 55)
            btn_border = self.COLOR_EMERALD if is_selected else (60, 68, 80)
            text_col = self.COLOR_WHITE if is_selected else self.COLOR_GRAY

            cv2.rectangle(panel, (bx, dist_py), (bx + chip_dist_w, dist_py + chip_h), btn_bg, -1)
            cv2.rectangle(panel, (bx, dist_py), (bx + chip_dist_w, dist_py + chip_h), btn_border, 1, cv2.LINE_AA)
            bw, _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.29 * scale, 1)[0]
            cv2.putText(panel, label, (bx + (chip_dist_w - bw) // 2, dist_py + int(13 * scale)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.29 * scale, text_col, 1, cv2.LINE_AA)

        # =========================================================================
        # 4. ЖИВОЙ ДАТЧИК РАССТОЯНИЯ (LIVE INTER-FINGER SENSOR)
        # =========================================================================
        live_y = layout["live_y"]
        live_h = layout["live_h"]

        cv2.putText(panel, "ЖИВОЙ ЗАМЕР РАССТОЯНИЯ:", (track_x1, live_y - int(6 * scale)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.30 * scale, self.COLOR_GRAY, 1, cv2.LINE_AA)

        # Корпус индикатора
        cv2.rectangle(panel, (track_x1, live_y), (track_x2, live_y + live_h), (12, 14, 18), -1)
        cv2.rectangle(panel, (track_x1, live_y), (track_x2, live_y + live_h), (48, 52, 62), 1, cv2.LINE_AA)

        # Вычисляем позицию текущего расстояния руки на той же шкале
        live_clamped = max(self.dist_min, min(self.dist_max, live_dist))
        t_live = (live_clamped - self.dist_min) / (self.dist_max - self.dist_min)
        live_marker_x = track_x1 + int(t_live * track_w)

        # Позиция порога активации
        th_marker_x = knob_dist_x

        # Проверка срабатывания клика
        is_active_click = is_touching or (live_dist <= self.touch_distance)

        if is_active_click:
            # Заливка зеленым свечением до маркера
            cv2.rectangle(panel, (track_x1 + 1, live_y + 1), (live_marker_x, live_y + live_h - 1), (50, 180, 90), -1)
            cv2.rectangle(panel, (track_x1, live_y), (track_x2, live_y + live_h), self.COLOR_EMERALD, 1, cv2.LINE_AA)
            status_text = f"✓ КЛИК / НАЖАТО ({live_dist:.2f})"
            status_color = self.COLOR_WHITE
        else:
            # Спокойная заливка
            cv2.rectangle(panel, (track_x1 + 1, live_y + 1), (live_marker_x, live_y + live_h - 1), (60, 70, 85), -1)
            status_text = f"Зазор: {live_dist:.2f} (Разжаты)"
            status_color = (180, 190, 205)

        # Риска текущего положения пальцев
        cv2.line(panel, (live_marker_x, live_y - 2), (live_marker_x, live_y + live_h + 2), (255, 255, 255), 2, cv2.LINE_AA)

        # Риска порога срабатывания (красно-белый ориентир)
        cv2.line(panel, (th_marker_x, live_y), (th_marker_x, live_y + live_h), (0, 220, 255), 2, cv2.LINE_AA)

        # Текст внутри шкалы
        sw, _ = cv2.getTextSize(status_text, cv2.FONT_HERSHEY_SIMPLEX, 0.30 * scale, 1)[0]
        cv2.putText(panel, status_text, (track_x1 + (track_w - sw) // 2, live_y + int(13 * scale)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.30 * scale, status_color, 1, cv2.LINE_AA)

        # Разделитель перед подвалом
        div_y3 = int(378 * scale)
        cv2.line(panel, (track_x1, div_y3), (track_x2, div_y3), self.COLOR_PANEL_BORDER, 1, cv2.LINE_AA)

        # =========================================================================
        # 5. ПОДВАЛ И КНОПКА СБРОСА
        # =========================================================================
        reset_y = layout["reset_y"]
        reset_h = layout["reset_h"]
        cv2.rectangle(panel, (track_x1, reset_y), (track_x2, reset_y + reset_h), (35, 38, 46), -1)
        cv2.rectangle(panel, (track_x1, reset_y), (track_x2, reset_y + reset_h), (60, 66, 78), 1, cv2.LINE_AA)

        reset_label = "⟲ Сброс по умолчанию"
        rw, _ = cv2.getTextSize(reset_label, cv2.FONT_HERSHEY_SIMPLEX, 0.32 * scale, 1)[0]
        cv2.putText(panel, reset_label, (track_x1 + (track_w - rw) // 2, reset_y + int(16 * scale)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.32 * scale, self.COLOR_WHITE, 1, cv2.LINE_AA)

        # Индикатор автосохранения
        msg_y = int(440 * scale)
        if time.time() - self.status_time < 3.0:
            cv2.putText(panel, self.status_msg, (track_x1, msg_y),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.30 * scale, self.COLOR_CYAN, 1, cv2.LINE_AA)
        else:
            cv2.putText(panel, "✓ Конфигурация сохранена", (track_x1, msg_y),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.30 * scale, (100, 160, 120), 1, cv2.LINE_AA)

        # Подсказка по горячим клавишам
        cv2.putText(panel, "Клавиши: [ ] DPI | - + Клик | P Пауза", (track_x1, int(462 * scale)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.27 * scale, (110, 115, 125), 1, cv2.LINE_AA)

        return panel
