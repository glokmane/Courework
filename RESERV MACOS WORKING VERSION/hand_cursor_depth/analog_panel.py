"""
Модуль аналоговой панели управления с поддержкой 3D-глубины (Analog 3D Depth Panel).
Предоставляет:
1. Аналоговый регулятор DPI / Чувствительности
2. Аналоговый регулятор межпальцевого расстояния активации кнопки (с живым датчиком)
3. Блок 3D-Глубины и голографический радар пространства (с переключателями Авто-DPI и Z-Push)
4. Пресеты, сброс, поддержку мыши и горячих клавиш, автосохранение в JSON
"""

import os
import json
import time
import math
from typing import Tuple, Optional, Dict, Any
import cv2
import numpy as np


class AnalogControlPanel:
    def __init__(self, panel_w: int = 280):
        self.panel_w = panel_w
        self.settings_file = os.path.join(os.path.dirname(__file__), "user_settings.json")

        # --- НАСТРОЙКИ DPI ---
        self.dpi_min = 0.30
        self.dpi_max = 3.00
        self.dpi_default = 1.00
        self.dpi = self.dpi_default

        # --- НАСТРОЙКИ ДИСТАНЦИИ КЛИКА (нормализованное расстояние) ---
        self.dist_min = 0.15
        self.dist_max = 0.65
        self.dist_default = 0.35
        self.touch_distance = self.dist_default

        # --- НАСТРОЙКИ 3D-ГЛУБИНЫ ---
        self.auto_dpi_depth = True
        self.z_push_click = True

        # --- СОСТОЯНИЯ ИНТЕРФЕЙСА ---
        self.active_slider: Optional[str] = None  # 'dpi' или 'dist'
        self.mouse_pos: Tuple[int, int] = (-1, -1)
        self.is_dragging = False

        # Статусные сообщения
        self.status_msg = "3D-система активна"
        self.status_time = time.time()

        # Цветовая палитра BGR
        self.COLOR_BG = (22, 24, 28)
        self.COLOR_PANEL_BORDER = (45, 50, 60)
        self.COLOR_CYAN = (255, 200, 0)
        self.COLOR_EMERALD = (80, 230, 120)
        self.COLOR_ORANGE = (30, 140, 255)
        self.COLOR_WHITE = (245, 245, 248)
        self.COLOR_GRAY = (140, 145, 155)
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
                    if "auto_dpi_depth" in data:
                        self.auto_dpi_depth = bool(data["auto_dpi_depth"])
                    if "z_push_click" in data:
                        self.z_push_click = bool(data["z_push_click"])
                    self.status_msg = "Настройки загружены"
                    self.status_time = time.time()
            except Exception as e:
                print(f"⚠️ Ошибка загрузки настроек: {e}")

    def save_settings(self):
        """Сохраняет параметры в JSON-файл."""
        try:
            data = {
                "dpi": round(self.dpi, 2),
                "touch_distance": round(self.touch_distance, 2),
                "auto_dpi_depth": self.auto_dpi_depth,
                "z_push_click": self.z_push_click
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
        self.auto_dpi_depth = True
        self.z_push_click = True
        self.save_settings()
        self.status_msg = "Сброс к умолчанию"
        self.status_time = time.time()

    def adjust_dpi(self, delta: float):
        """Плавное изменение DPI."""
        self.dpi = max(self.dpi_min, min(self.dpi_max, round(self.dpi + delta, 2)))
        self.save_settings()

    def adjust_touch_distance(self, delta: float):
        """Плавное изменение дистанции касания."""
        self.touch_distance = max(self.dist_min, min(self.dist_max, round(self.touch_distance + delta, 2)))
        self.save_settings()

    def toggle_auto_dpi_depth(self) -> bool:
        self.auto_dpi_depth = not self.auto_dpi_depth
        self.save_settings()
        return self.auto_dpi_depth

    def toggle_z_push_click(self) -> bool:
        self.z_push_click = not self.z_push_click
        self.save_settings()
        return self.z_push_click

    def _get_layout(self, height: int):
        """Вычисляет координаты элементов интерфейса."""
        scale = max(0.85, height / 480.0)
        track_x1 = 28
        track_w = self.panel_w - 56
        track_x2 = track_x1 + track_w

        return {
            "scale": scale,
            "track_x1": track_x1,
            "track_w": track_w,
            "track_x2": track_x2,
            # DPI
            "dpi_y": int(68 * scale),
            "dpi_track_h": int(8 * scale),
            "dpi_ticks_y": int(90 * scale),
            "dpi_presets_y": int(114 * scale),
            # Dist
            "dist_y": int(172 * scale),
            "dist_track_h": int(8 * scale),
            "dist_ticks_y": int(194 * scale),
            "dist_presets_y": int(216 * scale),
            # Live gauge
            "live_y": int(250 * scale),
            "live_h": int(14 * scale),
            # Depth & Radar
            "depth_title_y": int(288 * scale),
            "radar_y": int(312 * scale),
            "radar_h": int(72 * scale),
            "toggles_y": int(392 * scale),
            # Reset & Footer
            "reset_y": int(424 * scale),
            "reset_h": int(22 * scale)
        }

    def handle_mouse_event(self, event: int, x: int, y: int, flags: int) -> bool:
        """Обработка событий мыши в координатах правой панели."""
        self.mouse_pos = (x, y)
        layout = self._get_layout(480)
        track_x1 = layout["track_x1"]
        track_w = layout["track_w"]
        changed = False

        if event == cv2.EVENT_MOUSEMOVE:
            if self.is_dragging and self.active_slider:
                rel_x = max(0.0, min(1.0, (x - track_x1) / float(track_w)))
                if self.active_slider == "dpi":
                    self.dpi = round(self.dpi_min + rel_x * (self.dpi_max - self.dpi_min), 2)
                    changed = True
                elif self.active_slider == "dist":
                    self.touch_distance = round(self.dist_min + rel_x * (self.dist_max - self.dist_min), 2)
                    changed = True

        elif event == cv2.EVENT_LBUTTONDOWN:
            # Клик по DPI
            dpi_y = layout["dpi_y"]
            if (dpi_y - 10) <= y <= (dpi_y + 16) and (track_x1 - 10) <= x <= (track_x1 + track_w + 10):
                self.active_slider = "dpi"
                self.is_dragging = True
                rel_x = max(0.0, min(1.0, (x - track_x1) / float(track_w)))
                self.dpi = round(self.dpi_min + rel_x * (self.dpi_max - self.dpi_min), 2)
                changed = True

            # Клик по Дистанции
            dist_y = layout["dist_y"]
            if (dist_y - 10) <= y <= (dist_y + 16) and (track_x1 - 10) <= x <= (track_x1 + track_w + 10):
                self.active_slider = "dist"
                self.is_dragging = True
                rel_x = max(0.0, min(1.0, (x - track_x1) / float(track_w)))
                self.touch_distance = round(self.dist_min + rel_x * (self.dist_max - self.dist_min), 2)
                changed = True

            # Пресеты DPI
            dpi_py = layout["dpi_presets_y"]
            if dpi_py <= y <= (dpi_py + 18):
                chip_w = (track_w - 18) // 4
                for i, (label, val) in enumerate(self.dpi_presets):
                    bx = track_x1 + i * (chip_w + 6)
                    if bx <= x <= (bx + chip_w):
                        self.dpi = val
                        changed = True
                        self.save_settings()
                        break

            # Пресеты Дистанции
            dist_py = layout["dist_presets_y"]
            if dist_py <= y <= (dist_py + 18):
                chip_w = (track_w - 12) // 3
                for i, (label, val) in enumerate(self.dist_presets):
                    bx = track_x1 + i * (chip_w + 6)
                    if bx <= x <= (bx + chip_w):
                        self.touch_distance = val
                        changed = True
                        self.save_settings()
                        break

            # Переключатели 3D-Глубины (Авто-DPI и Z-Push)
            toggles_y = layout["toggles_y"]
            if toggles_y <= y <= (toggles_y + 20):
                toggle_w = (track_w - 8) // 2
                # Левый переключатель: Авто-DPI
                if track_x1 <= x <= (track_x1 + toggle_w):
                    self.toggle_auto_dpi_depth()
                    changed = True
                # Правый переключатель: Z-Push
                elif (track_x1 + toggle_w + 8) <= x <= (track_x1 + track_w):
                    self.toggle_z_push_click()
                    changed = True

            # Кнопка Сброс
            reset_y = layout["reset_y"]
            reset_h = layout["reset_h"]
            if reset_y <= y <= (reset_y + reset_h) and track_x1 <= x <= (track_x1 + track_w):
                self.reset_defaults()
                changed = True

        elif event == cv2.EVENT_LBUTTONUP:
            if self.is_dragging:
                self.is_dragging = False
                self.active_slider = None
                self.save_settings()
                changed = True

        elif event == cv2.EVENT_MOUSEWHEEL:
            delta = 1 if flags > 0 else -1
            if y < layout["dist_y"] - 15:
                self.adjust_dpi(delta * 0.05)
            elif y < layout["depth_title_y"] - 15:
                self.adjust_touch_distance(delta * 0.02)
            changed = True

        return changed

    def _draw_fader_knob(self, img: np.ndarray, cx: int, cy: int, accent_color: Tuple[int, int, int], is_active: bool):
        """Отрисовывает компактный металлический бегунок фейдера."""
        kw, kh = 18, 22
        x1 = cx - kw // 2
        y1 = cy - kh // 2
        x2 = x1 + kw
        y2 = y1 + kh

        knob_color = (75, 80, 92) if not is_active else (95, 100, 115)
        cv2.rectangle(img, (x1, y1), (x2, y2), knob_color, -1)
        cv2.line(img, (x1, y1), (x2 - 1, y1), (170, 180, 195), 1, cv2.LINE_AA)
        cv2.line(img, (x1, y1), (x1, y2 - 1), (150, 160, 175), 1, cv2.LINE_AA)

        # Индикаторная центральная риска
        glow_col = (255, 255, 255) if is_active else accent_color
        cv2.line(img, (cx, y1 + 2), (cx, y2 - 3), glow_col, 2, cv2.LINE_AA)
        cv2.rectangle(img, (x1, y1), (x2, y2), accent_color if is_active else (130, 140, 155), 1, cv2.LINE_AA)

    def render(self, height: int,
               live_dist: float = 1.0,
               is_touching: bool = False,
               depth_data: Optional[Any] = None,
               radar_img: Optional[np.ndarray] = None) -> np.ndarray:
        """Генерирует графическую панель с регуляторами и 3D-радаром глубины."""
        panel = np.full((height, self.panel_w, 3), self.COLOR_BG, dtype=np.uint8)
        layout = self._get_layout(height)
        scale = layout["scale"]
        track_x1 = layout["track_x1"]
        track_w = layout["track_w"]
        track_x2 = layout["track_x2"]

        # Левая разделительная полоса
        cv2.line(panel, (0, 0), (0, height), self.COLOR_PANEL_BORDER, 2)

        # 1. ШАПКА
        cv2.putText(panel, "AIR MOUSE 3D", (track_x1, int(20 * scale)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.48 * scale, self.COLOR_CYAN, 2, cv2.LINE_AA)
        cv2.putText(panel, "DEPTH & ANALOG DECK", (track_x1, int(33 * scale)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.28 * scale, self.COLOR_GRAY, 1, cv2.LINE_AA)
        cv2.line(panel, (track_x1, int(40 * scale)), (track_x2, int(40 * scale)), self.COLOR_PANEL_BORDER, 1)

        # 2. РЕГУЛЯТОР 1: DPI
        dpi_val_str = f"{self.dpi:.2f}x"
        cv2.putText(panel, "DPI ЧУВСТВИТЕЛЬНОСТЬ", (track_x1, int(54 * scale)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.32 * scale, self.COLOR_WHITE, 1, cv2.LINE_AA)
        tw, _ = cv2.getTextSize(dpi_val_str, cv2.FONT_HERSHEY_SIMPLEX, 0.32 * scale, 1)[0]
        cv2.putText(panel, dpi_val_str, (track_x2 - tw, int(54 * scale)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.32 * scale, self.COLOR_CYAN, 1, cv2.LINE_AA)

        dpi_y = layout["dpi_y"]
        dpi_h = layout["dpi_track_h"]
        cv2.rectangle(panel, (track_x1, dpi_y), (track_x2, dpi_y + dpi_h), self.COLOR_TRACK, -1)
        cv2.rectangle(panel, (track_x1, dpi_y), (track_x2, dpi_y + dpi_h), (50, 56, 68), 1)

        t_dpi = (self.dpi - self.dpi_min) / (self.dpi_max - self.dpi_min)
        knob_dpi_x = track_x1 + int(t_dpi * track_w)
        cv2.rectangle(panel, (track_x1 + 1, dpi_y + 1), (knob_dpi_x, dpi_y + dpi_h - 1), (180, 140, 20), -1)

        ticks_dpi = [(0.4, "0.4"), (1.0, "1.0"), (1.8, "1.8"), (3.0, "3.0")]
        for val, label in ticks_dpi:
            rel = (val - self.dpi_min) / (self.dpi_max - self.dpi_min)
            tx = track_x1 + int(rel * track_w)
            cv2.line(panel, (tx, dpi_y + dpi_h + 1), (tx, dpi_y + dpi_h + 4), (110, 120, 135), 1)
            lw, _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.25 * scale, 1)[0]
            cv2.putText(panel, label, (tx - lw // 2, layout["dpi_ticks_y"]),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.25 * scale, self.COLOR_GRAY, 1, cv2.LINE_AA)

        self._draw_fader_knob(panel, knob_dpi_x, dpi_y + dpi_h // 2, self.COLOR_CYAN, self.active_slider == "dpi")

        # Пресеты DPI
        dpi_py = layout["dpi_presets_y"]
        chip_w = (track_w - 18) // 4
        chip_h = int(16 * scale)
        for i, (label, val) in enumerate(self.dpi_presets):
            bx = track_x1 + i * (chip_w + 6)
            is_sel = abs(self.dpi - val) < 0.05
            cv2.rectangle(panel, (bx, dpi_py), (bx + chip_w, dpi_py + chip_h),
                          (55, 65, 82) if is_sel else (36, 40, 50), -1)
            cv2.rectangle(panel, (bx, dpi_py), (bx + chip_w, dpi_py + chip_h),
                          self.COLOR_CYAN if is_sel else (55, 62, 74), 1)
            bw, _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.26 * scale, 1)[0]
            cv2.putText(panel, label, (bx + (chip_w - bw) // 2, dpi_py + int(11 * scale)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.26 * scale, self.COLOR_WHITE if is_sel else self.COLOR_GRAY, 1, cv2.LINE_AA)

        div_y2 = int(140 * scale)
        cv2.line(panel, (track_x1, div_y2), (track_x2, div_y2), (38, 42, 52), 1)

        # 3. РЕГУЛЯТОР 2: ДИСТАНЦИЯ КЛИКА
        dist_val_str = f"Порог: {self.touch_distance:.2f}"
        cv2.putText(panel, "ДИСТАНЦИЯ КЛИКА", (track_x1, int(156 * scale)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.32 * scale, self.COLOR_WHITE, 1, cv2.LINE_AA)
        tw2, _ = cv2.getTextSize(dist_val_str, cv2.FONT_HERSHEY_SIMPLEX, 0.32 * scale, 1)[0]
        cv2.putText(panel, dist_val_str, (track_x2 - tw2, int(156 * scale)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.32 * scale, self.COLOR_EMERALD, 1, cv2.LINE_AA)

        dist_y = layout["dist_y"]
        dist_h = layout["dist_track_h"]
        cv2.rectangle(panel, (track_x1, dist_y), (track_x2, dist_y + dist_h), self.COLOR_TRACK, -1)
        cv2.rectangle(panel, (track_x1, dist_y), (track_x2, dist_y + dist_h), (50, 56, 68), 1)

        t_dist = (self.touch_distance - self.dist_min) / (self.dist_max - self.dist_min)
        knob_dist_x = track_x1 + int(t_dist * track_w)
        cv2.rectangle(panel, (track_x1 + 1, dist_y + 1), (knob_dist_x, dist_y + dist_h - 1), (40, 140, 70), -1)

        ticks_dist = [(0.18, "0.18"), (0.35, "0.35"), (0.60, "0.60")]
        for val, label in ticks_dist:
            rel = (val - self.dist_min) / (self.dist_max - self.dist_min)
            tx = track_x1 + int(rel * track_w)
            cv2.line(panel, (tx, dist_y + dist_h + 1), (tx, dist_y + dist_h + 4), (110, 120, 135), 1)
            lw, _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.25 * scale, 1)[0]
            cv2.putText(panel, label, (tx - lw // 2, layout["dist_ticks_y"]),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.25 * scale, self.COLOR_GRAY, 1, cv2.LINE_AA)

        self._draw_fader_knob(panel, knob_dist_x, dist_y + dist_h // 2, self.COLOR_EMERALD, self.active_slider == "dist")

        # Пресеты Дистанции
        dist_py = layout["dist_presets_y"]
        chip_dist_w = (track_w - 12) // 3
        for i, (label, val) in enumerate(self.dist_presets):
            bx = track_x1 + i * (chip_dist_w + 6)
            is_sel = abs(self.touch_distance - val) < 0.04
            cv2.rectangle(panel, (bx, dist_py), (bx + chip_dist_w, dist_py + chip_h),
                          (42, 68, 52) if is_sel else (36, 40, 50), -1)
            cv2.rectangle(panel, (bx, dist_py), (bx + chip_dist_w, dist_py + chip_h),
                          self.COLOR_EMERALD if is_sel else (55, 62, 74), 1)
            bw, _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.26 * scale, 1)[0]
            cv2.putText(panel, label, (bx + (chip_dist_w - bw) // 2, dist_py + int(11 * scale)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.26 * scale, self.COLOR_WHITE if is_sel else self.COLOR_GRAY, 1, cv2.LINE_AA)

        # Живой датчик пальцев
        live_y = layout["live_y"]
        live_h = layout["live_h"]
        cv2.rectangle(panel, (track_x1, live_y), (track_x2, live_y + live_h), (12, 14, 18), -1)
        cv2.rectangle(panel, (track_x1, live_y), (track_x2, live_y + live_h), (48, 52, 62), 1)

        live_clamped = max(self.dist_min, min(self.dist_max, live_dist))
        t_live = (live_clamped - self.dist_min) / (self.dist_max - self.dist_min)
        live_marker_x = track_x1 + int(t_live * track_w)
        is_active_click = is_touching or (live_dist <= self.touch_distance)

        if is_active_click:
            cv2.rectangle(panel, (track_x1 + 1, live_y + 1), (live_marker_x, live_y + live_h - 1), (50, 180, 90), -1)
            status_text = f"✓ НАЖАТО ({live_dist:.2f})"
            st_col = self.COLOR_WHITE
        else:
            cv2.rectangle(panel, (track_x1 + 1, live_y + 1), (live_marker_x, live_y + live_h - 1), (60, 70, 85), -1)
            status_text = f"Зазор: {live_dist:.2f}"
            st_col = (180, 190, 205)

        cv2.line(panel, (live_marker_x, live_y - 1), (live_marker_x, live_y + live_h + 1), (255, 255, 255), 2)
        cv2.line(panel, (knob_dist_x, live_y), (knob_dist_x, live_y + live_h), (0, 220, 255), 2)
        sw, _ = cv2.getTextSize(status_text, cv2.FONT_HERSHEY_SIMPLEX, 0.26 * scale, 1)[0]
        cv2.putText(panel, status_text, (track_x1 + (track_w - sw) // 2, live_y + int(10 * scale)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.26 * scale, st_col, 1, cv2.LINE_AA)

        div_y3 = int(274 * scale)
        cv2.line(panel, (track_x1, div_y3), (track_x2, div_y3), (38, 42, 52), 1)

        # 4. СЕКЦИЯ 3D-ГЛУБИНЫ И РАДАР ПРОСТРАНСТВА
        depth_str = f"{depth_data.z_cm:.1f} см" if depth_data else "Поиск руки..."
        cv2.putText(panel, "3D ДИСТАНЦИЯ (DEPTH)", (track_x1, layout["depth_title_y"]),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.32 * scale, self.COLOR_WHITE, 1, cv2.LINE_AA)

        tw3, _ = cv2.getTextSize(depth_str, cv2.FONT_HERSHEY_SIMPLEX, 0.32 * scale, 1)[0]
        z_badge_col = self.COLOR_EMERALD if (depth_data and depth_data.depth_zone == 'optimal') else self.COLOR_CYAN
        cv2.putText(panel, depth_str, (track_x2 - tw3, layout["depth_title_y"]),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.32 * scale, z_badge_col, 1, cv2.LINE_AA)

        # Встроенный 3D-голографический радар
        radar_y = layout["radar_y"]
        radar_h = layout["radar_h"]
        if radar_img is not None:
            # Масштабируем радар в область панели
            radar_resized = cv2.resize(radar_img, (track_w, radar_h))
            panel[radar_y:radar_y + radar_h, track_x1:track_x2] = radar_resized
        else:
            cv2.rectangle(panel, (track_x1, radar_y), (track_x2, radar_y + radar_h), (16, 18, 22), -1)

        # Переключатели 3D-глубины (Авто-DPI и Z-Push клик)
        toggles_y = layout["toggles_y"]
        toggle_w = (track_w - 8) // 2
        toggle_h = int(18 * scale)

        # Тоггл 1: Авто-DPI
        t1_bg = (40, 65, 80) if self.auto_dpi_depth else (30, 34, 42)
        t1_border = self.COLOR_CYAN if self.auto_dpi_depth else (50, 56, 68)
        cv2.rectangle(panel, (track_x1, toggles_y), (track_x1 + toggle_w, toggles_y + toggle_h), t1_bg, -1)
        cv2.rectangle(panel, (track_x1, toggles_y), (track_x1 + toggle_w, toggles_y + toggle_h), t1_border, 1)
        t1_label = "Авто-DPI [ON]" if self.auto_dpi_depth else "Авто-DPI [OFF]"
        t1_w, _ = cv2.getTextSize(t1_label, cv2.FONT_HERSHEY_SIMPLEX, 0.25 * scale, 1)[0]
        cv2.putText(panel, t1_label, (track_x1 + (toggle_w - t1_w) // 2, toggles_y + int(12 * scale)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.25 * scale, self.COLOR_WHITE if self.auto_dpi_depth else self.COLOR_GRAY, 1, cv2.LINE_AA)

        # Тоггл 2: Z-Push Клик
        t2_x = track_x1 + toggle_w + 8
        t2_bg = (35, 70, 50) if self.z_push_click else (30, 34, 42)
        t2_border = self.COLOR_EMERALD if self.z_push_click else (50, 56, 68)
        cv2.rectangle(panel, (t2_x, toggles_y), (t2_x + toggle_w, toggles_y + toggle_h), t2_bg, -1)
        cv2.rectangle(panel, (t2_x, toggles_y), (t2_x + toggle_w, toggles_y + toggle_h), t2_border, 1)
        t2_label = "Z-Push [ON]" if self.z_push_click else "Z-Push [OFF]"
        t2_w, _ = cv2.getTextSize(t2_label, cv2.FONT_HERSHEY_SIMPLEX, 0.25 * scale, 1)[0]
        cv2.putText(panel, t2_label, (t2_x + (toggle_w - t2_w) // 2, toggles_y + int(12 * scale)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.25 * scale, self.COLOR_WHITE if self.z_push_click else self.COLOR_GRAY, 1, cv2.LINE_AA)

        div_y4 = int(416 * scale)
        cv2.line(panel, (track_x1, div_y4), (track_x2, div_y4), (38, 42, 52), 1)

        # 5. ПОДВАЛ
        reset_y = layout["reset_y"]
        reset_h = layout["reset_h"]
        cv2.rectangle(panel, (track_x1, reset_y), (track_x2, reset_y + reset_h), (35, 38, 46), -1)
        cv2.rectangle(panel, (track_x1, reset_y), (track_x2, reset_y + reset_h), (60, 66, 78), 1)
        reset_label = "⟲ Сброс по умолчанию"
        rw, _ = cv2.getTextSize(reset_label, cv2.FONT_HERSHEY_SIMPLEX, 0.28 * scale, 1)[0]
        cv2.putText(panel, reset_label, (track_x1 + (track_w - rw) // 2, reset_y + int(15 * scale)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.28 * scale, self.COLOR_WHITE, 1, cv2.LINE_AA)

        # Подсказка
        cv2.putText(panel, "[ ] DPI | - + Клик | D Авто-DPI", (track_x1, int(462 * scale)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.25 * scale, (110, 115, 125), 1, cv2.LINE_AA)

        return panel
