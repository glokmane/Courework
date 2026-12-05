"""
Модуль вычисления глубины (расстояния до руки) и 3D-матрицы пространства (Depth Engine).
Использует:
1. Матрицу внутренних параметров камеры (Camera Intrinsic Matrix K) и модель Pinhole
2. Алгоритм Perspective-n-Point (cv2.solvePnP) по 5 анатомическим суставам кисти
3. Геометрическое масштабирование ладони с фильтром 1-Euro для подавления шумов
4. Детектор воздушного жеста нажатия вглубь (Z-Push Click)
5. 3D-голографический радар и пространственную матрицу глубины (Spatial Depth Matrix)
"""

import math
import time
from typing import List, Tuple, Optional, Dict, Any
import cv2
import numpy as np


class OneEuroFilter1D:
    """Одномерный фильтр 1-Euro для сглаживания значения глубины Z."""
    def __init__(self, min_cutoff: float = 1.2, beta: float = 0.04, d_cutoff: float = 1.0):
        self.min_cutoff = min_cutoff
        self.beta = beta
        self.d_cutoff = d_cutoff
        self.x_prev: Optional[float] = None
        self.dx_prev: Optional[float] = None
        self.last_time: Optional[float] = None

    @staticmethod
    def _compute_alpha(rate: float, cutoff: float) -> float:
        tau = 1.0 / (2.0 * math.pi * cutoff)
        te = 1.0 / rate if rate > 0 else 0.001
        return 1.0 / (1.0 + tau / te)

    def filter(self, x: float, timestamp: float) -> float:
        if self.last_time is None:
            self.last_time = timestamp
            self.x_prev = x
            self.dx_prev = 0.0
            return x

        dt = timestamp - self.last_time
        self.last_time = timestamp
        if dt <= 0.0:
            dt = 1e-4

        rate = 1.0 / dt
        dx = (x - self.x_prev) * rate
        edx = self._compute_alpha(rate, self.d_cutoff) * dx + (1.0 - self._compute_alpha(rate, self.d_cutoff)) * self.dx_prev
        self.dx_prev = edx

        cutoff = self.min_cutoff + self.beta * abs(edx)
        alpha = self._compute_alpha(rate, cutoff)
        hat_x = alpha * x + (1.0 - alpha) * self.x_prev
        self.x_prev = hat_x
        return hat_x

    def reset(self):
        self.x_prev = None
        self.dx_prev = None
        self.last_time = None


class HandDepthData:
    """Контейнер пространственных данных глубины руки."""
    def __init__(self,
                 z_cm: float,
                 x_cm: float,
                 y_cm: float,
                 z_velocity: float,
                 is_z_push: bool,
                 depth_zone: str,
                 z_comp_multiplier: float,
                 rvec: Optional[np.ndarray] = None,
                 tvec: Optional[np.ndarray] = None):
        self.z_cm = z_cm                      # Дистанция до камеры в сантиметрах
        self.x_cm = x_cm                      # Горизонтальное смещение в см относительно центра камеры
        self.y_cm = y_cm                      # Вертикальное смещение в см
        self.z_velocity = z_velocity          # Скорость движения по оси Z (см/сек)
        self.is_z_push = is_z_push            # Жест нажатия вглубь (Z-Push)
        self.depth_zone = depth_zone          # 'close' (<30cm), 'optimal' (30-75cm), 'far' (>75cm)
        self.z_comp_multiplier = z_comp_multiplier  # Множитель компенсации DPI по глубине
        self.rvec = rvec                      # Вектор вращения кисти
        self.tvec = tvec                      # Вектор трансляции


class DepthEngine:
    def __init__(self, frame_w: int = 640, frame_h: int = 480):
        self.frame_w = frame_w
        self.frame_h = frame_h

        # Базовое эталонное расстояние (комфортная работа за столом — 50 см)
        self.REFERENCE_DEPTH_CM = 50.0

        # Анатомическая 3D-модель ладони (в сантиметрах):
        # Точки: Запястье (0), Основания пальцев: Указат (5), Средний (9), Безым (13), Мизинец (17)
        self.model_points_3d = np.array([
            [0.0, 0.0, 0.0],       # 0: Wrist
            [-3.5, 9.5, 0.0],      # 5: Index MCP
            [-1.2, 10.2, 0.0],     # 9: Middle MCP
            [1.2, 9.6, 0.0],       # 13: Ring MCP
            [3.4, 8.5, 0.0]        # 17: Pinky MCP
        ], dtype=np.float64)

        # Индексы ключевых анатомических точек
        self.mcp_indices = [0, 5, 9, 13, 17]

        # Матрица внутренних параметров камеры K
        self.camera_matrix, self.dist_coeffs = self._init_camera_matrix(frame_w, frame_h)

        # Фильтры 1-Euro для 3D координат
        self.filter_z = OneEuroFilter1D(min_cutoff=1.0, beta=0.03)
        self.filter_x = OneEuroFilter1D(min_cutoff=1.0, beta=0.03)
        self.filter_y = OneEuroFilter1D(min_cutoff=1.0, beta=0.03)

        # Детекция жеста Z-Push (быстрое движение руки вперед к экрану)
        self.prev_z = 50.0
        self.prev_time = time.time()
        self.z_velocity = 0.0
        self.z_push_cooldown_until = 0.0
        self.Z_PUSH_VEL_THRESHOLD = -40.0   # см/сек (отрицательная скорость = сближение с камерой)

        # Настройки
        self.auto_dpi_depth_comp = True
        self.z_push_enabled = True

        # Пространственная матрица глубины (разрешение сетки радара)
        self.grid_rows = 12
        self.grid_cols = 16

    def _init_camera_matrix(self, w: int, h: int) -> Tuple[np.ndarray, np.ndarray]:
        """Инициализирует калибровочную матрицу камеры Pinhole."""
        # Стандартный угол обзора веб-камеры ~65 градусов
        fx = 0.82 * w
        fy = 0.82 * w
        cx = w / 2.0
        cy = h / 2.0

        camera_matrix = np.array([
            [fx, 0.0, cx],
            [0.0, fy, cy],
            [0.0, 0.0, 1.0]
        ], dtype=np.float64)

        dist_coeffs = np.zeros((4, 1), dtype=np.float64)
        return camera_matrix, dist_coeffs

    def estimate(self, landmarks_px: List[Tuple[int, int]], palm_scale: float) -> HandDepthData:
        """
        Оценивает расстояние от камеры до руки (глубину Z) и 3D-положение в пространстве.
        """
        now = time.time()
        dt = max(0.001, now - self.prev_time)
        self.prev_time = now

        fx = self.camera_matrix[0, 0]
        fy = self.camera_matrix[1, 1]
        cx = self.camera_matrix[0, 2]
        cy = self.camera_matrix[1, 2]

        # 1. Аналитическое вычисление расстояния по закону подобия (Pinhole scale)
        # Реальный средний анатомический размер ладони S_real ~ 9.28 см
        real_palm_cm = 9.28
        z_geom = (fx * real_palm_cm) / max(10.0, float(palm_scale))

        # 2. Вычисление 3D-позы через cv2.solvePnP с матрицей камеры
        z_pnp = z_geom
        x_cm = 0.0
        y_cm = 0.0
        rvec = None
        tvec = None

        if len(landmarks_px) >= 21:
            try:
                img_pts = np.array([landmarks_px[i] for i in self.mcp_indices], dtype=np.float64)
                success, r_vec, t_vec = cv2.solvePnP(
                    self.model_points_3d,
                    img_pts,
                    self.camera_matrix,
                    self.dist_coeffs,
                    flags=cv2.SOLVEPNP_ITERATIVE
                )
                if success:
                    raw_z = float(t_vec[2, 0])
                    # Проверка адекватности решения PnP (от 15 до 180 см)
                    if 15.0 <= raw_z <= 180.0:
                        z_pnp = raw_z
                        x_cm = float(t_vec[0, 0])
                        y_cm = float(t_vec[1, 0])
                        rvec = r_vec
                        tvec = t_vec
            except Exception:
                pass

        # 3. Взвешенное объединение PnP и геометрической модели
        z_raw = 0.75 * z_pnp + 0.25 * z_geom
        z_clamped = max(18.0, min(140.0, z_raw))

        # Сглаживание координат 1-Euro фильтром
        smooth_z = self.filter_z.filter(z_clamped, now)

        # Вычисление X и Y в пространстве камеры
        wrist_px = landmarks_px[0]
        calc_x = ((wrist_px[0] - cx) * smooth_z) / fx
        calc_y = ((wrist_px[1] - cy) * smooth_z) / fy
        smooth_x = self.filter_x.filter(calc_x, now)
        smooth_y = self.filter_y.filter(calc_y, now)

        # 4. Вычисление скорости перемещения по оси Z (глубине)
        raw_vel = (smooth_z - self.prev_z) / dt
        self.z_velocity = 0.80 * self.z_velocity + 0.20 * raw_vel
        self.prev_z = smooth_z

        # 5. Детекция воздушного клика Z-Push (нажатие вглубь к камере)
        is_z_push = False
        if self.z_push_enabled and (now > self.z_push_cooldown_until):
            if self.z_velocity <= self.Z_PUSH_VEL_THRESHOLD:
                is_z_push = True
                self.z_push_cooldown_until = now + 0.35

        # 6. Определение зоны глубины
        if smooth_z < 32.0:
            depth_zone = "close"       # Слишком близко (< 32 см)
        elif smooth_z <= 78.0:
            depth_zone = "optimal"     # Идеальная рабочая зона (32 - 78 см)
        else:
            depth_zone = "far"         # Дальняя зона (> 78 см)

        # 7. Множитель автокомпенсации чувствительности по глубине
        # Если рука дальше — угловое перемещение меньше, поэтому DPI увеличивается
        if self.auto_dpi_depth_comp:
            z_comp_multiplier = max(0.65, min(1.65, smooth_z / self.REFERENCE_DEPTH_CM))
        else:
            z_comp_multiplier = 1.0

        return HandDepthData(
            z_cm=smooth_z,
            x_cm=smooth_x,
            y_cm=smooth_y,
            z_velocity=self.z_velocity,
            is_z_push=is_z_push,
            depth_zone=depth_zone,
            z_comp_multiplier=z_comp_multiplier,
            rvec=rvec,
            tvec=tvec
        )

    def generate_depth_matrix(self, depth_data: Optional[HandDepthData], landmarks_px: Optional[List[Tuple[int, int]]]) -> np.ndarray:
        """
        Генерирует двумерную матрицу поля глубины (Depth Map Grid) для визуализации сканера.
        """
        depth_matrix = np.full((self.grid_rows, self.grid_cols), 100.0, dtype=np.float32)

        if depth_data is None or not landmarks_px:
            return depth_matrix

        z_val = depth_data.z_cm
        hand_cx = sum(p[0] for p in landmarks_px) / len(landmarks_px)
        hand_cy = sum(p[1] for p in landmarks_px) / len(landmarks_px)

        col_c = int((hand_cx / float(self.frame_w)) * self.grid_cols)
        row_c = int((hand_cy / float(self.frame_h)) * self.grid_rows)

        # Заполнение матрицы гауссовым градиентом глубины вокруг руки
        for r in range(self.grid_rows):
            for c in range(self.grid_cols):
                dist_cells = math.hypot(r - row_c, c - col_c)
                # Локальное влияние глубины руки
                weight = math.exp(-0.4 * (dist_cells ** 2))
                depth_matrix[r, c] = 100.0 * (1.0 - weight) + z_val * weight

        return depth_matrix

    def render_3d_radar(self, depth_data: Optional[HandDepthData], w: int = 210, h: int = 95) -> np.ndarray:
        """
        Отрисовывает футуристический 3D-радар глубины (Wireframe Matrix Frustum)
        с изометрической проекцией движения руки в глубину.
        """
        radar = np.full((h, w, 3), (16, 18, 22), dtype=np.uint8)

        # Рамка радара
        cv2.rectangle(radar, (0, 0), (w - 1, h - 1), (45, 52, 65), 1, cv2.LINE_AA)

        # Точки изометрического тоннеля пространства (3D Frustum)
        # Ближняя плоскость (Z = 20 см)
        p_near_bl = (18, h - 10)
        p_near_br = (w - 18, h - 10)
        p_near_tl = (18, 20)
        p_near_tr = (w - 18, 20)

        # Дальняя плоскость (Z = 100 см)
        p_far_bl = (48, h - 28)
        p_far_br = (w - 48, h - 28)
        p_far_tl = (48, 32)
        p_far_tr = (w - 48, 32)

        # Ребра изометрического объема матрицы
        grid_col = (45, 55, 70)
        cv2.line(radar, p_near_bl, p_far_bl, grid_col, 1, cv2.LINE_AA)
        cv2.line(radar, p_near_br, p_far_br, grid_col, 1, cv2.LINE_AA)
        cv2.line(radar, p_near_tl, p_far_tl, grid_col, 1, cv2.LINE_AA)
        cv2.line(radar, p_near_tr, p_far_tr, grid_col, 1, cv2.LINE_AA)

        # Плоскости расстояний: 35 см, 50 см, 75 см, 100 см
        depth_planes = [
            (35, "35cm", (60, 75, 95)),
            (50, "50cm", (80, 110, 80)),
            (75, "75cm", (60, 75, 95))
        ]

        for z_plane, label, col in depth_planes:
            t = (z_plane - 20.0) / 80.0
            t = max(0.0, min(1.0, t))
            y_floor = int(p_near_bl[1] * (1.0 - t) + p_far_bl[1] * t)
            x_left = int(p_near_bl[0] * (1.0 - t) + p_far_bl[0] * t)
            x_right = int(p_near_br[0] * (1.0 - t) + p_far_br[0] * t)

            # Линия на полу матрицы
            cv2.line(radar, (x_left, y_floor), (x_right, y_floor), col, 1, cv2.LINE_AA)

        # Задняя стенка (100 см)
        cv2.rectangle(radar, p_far_tl, p_far_br, (38, 44, 56), 1, cv2.LINE_AA)

        # Отрисовка руки в 3D пространстве радара
        if depth_data is not None:
            z = depth_data.z_cm
            x = depth_data.x_cm

            # Нормализация Z [20, 100]
            t_z = max(0.0, min(1.0, (z - 20.0) / 80.0))
            # Нормализация X [-25, +25]
            t_x = max(0.0, min(1.0, (x + 25.0) / 50.0))

            # Позиция на полу
            floor_y = int(p_near_bl[1] * (1.0 - t_z) + p_far_bl[1] * t_z)
            left_x = int(p_near_bl[0] * (1.0 - t_z) + p_far_bl[0] * t_z)
            right_x = int(p_near_br[0] * (1.0 - t_z) + p_far_br[0] * t_z)
            hand_floor_x = int(left_x + t_x * (right_x - left_x))

            # Подъем руки над полом
            hand_screen_y = floor_y - int(24 * (1.0 - 0.4 * t_z))
            hand_screen_x = hand_floor_x

            # Выбор цвета по зоне
            if depth_data.depth_zone == "close":
                accent_col = (255, 200, 0)      # Циан (близко)
            elif depth_data.depth_zone == "optimal":
                accent_col = (80, 230, 120)     # Изумрудный (оптимально)
            else:
                accent_col = (40, 140, 255)     # Оранжевый (далеко)

            # Тень на полу матрицы
            cv2.ellipse(radar, (hand_floor_x, floor_y), (8, 3), 0, 0, 360, (20, 25, 32), -1, cv2.LINE_AA)
            cv2.line(radar, (hand_floor_x, floor_y), (hand_screen_x, hand_screen_y), (60, 70, 85), 1, cv2.LINE_AA)

            # Сфера руки с эффектом глубины
            radius = int(8 * (1.0 - 0.45 * t_z))
            cv2.circle(radar, (hand_screen_x, hand_screen_y), radius + 2, (30, 35, 45), -1, cv2.LINE_AA)
            cv2.circle(radar, (hand_screen_x, hand_screen_y), radius, accent_col, -1, cv2.LINE_AA)
            cv2.circle(radar, (hand_screen_x, hand_screen_y), 2, (255, 255, 255), -1, cv2.LINE_AA)

            # Если активен Z-Push — вспышка волны
            if depth_data.is_z_push:
                cv2.circle(radar, (hand_screen_x, hand_screen_y), radius + 6, (0, 240, 255), 2, cv2.LINE_AA)

        # Текстовые подписи осей
        cv2.putText(radar, "3D MATRIX RADAR", (6, 12),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.28, (140, 150, 165), 1, cv2.LINE_AA)
        cv2.putText(radar, "20cm", (p_near_bl[0], p_near_bl[1] + 8),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.24, (100, 110, 120), 1, cv2.LINE_AA)
        cv2.putText(radar, "100cm", (p_far_br[0] - 14, p_far_br[1] + 8),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.24, (100, 110, 120), 1, cv2.LINE_AA)

        return radar
