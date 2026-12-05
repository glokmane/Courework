

import math
from typing import List, Tuple, Optional, Dict, Any
import cv2
import mediapipe as mp
from config import Config


class HandData:
    """Контейнер с вычисленными параметрами для одной руки."""
    def __init__(self,
                 landmarks_px: List[Tuple[int, int]],
                 landmarks_norm: List[Tuple[float, float, float]],
                 handedness: str):
        self.landmarks_px = landmarks_px          # [(x, y), ...] в пикселях кадра
        self.landmarks_norm = landmarks_norm      # [(x, y, z), ...] нормализованные
        self.handedness = handedness              # "Right" или "Left"

        # 1. Составной масштаб ладони: комбинация высоты ладони (0-9) и ширины (5-17)
        # Это предотвращает искажение масштаба при наклоне руки от/к камере!
        p0 = landmarks_px[0]
        p9 = landmarks_px[9]
        p5 = landmarks_px[5]
        p17 = landmarks_px[17]

        height_scale = math.hypot(p9[0] - p0[0], p9[1] - p0[1])
        width_scale = math.hypot(p17[0] - p5[0], p17[1] - p5[1])
        self.palm_scale = max(5.0, 0.60 * height_scale + 0.40 * width_scale)

        # 2. Анатомический центроид ладони по 5 пястным суставам (0, 5, 9, 13, 17)
        # Эти 5 костных точек не двигаются при сгибании или щипках пальцев!
        mcp_indices = [0, 5, 9, 13, 17]
        cx_px = int(sum(landmarks_px[i][0] for i in mcp_indices) / 5.0)
        cy_px = int(sum(landmarks_px[i][1] for i in mcp_indices) / 5.0)
        self.palm_center = (cx_px, cy_px)

        cx_norm = sum(landmarks_norm[i][0] for i in mcp_indices) / 5.0
        cy_norm = sum(landmarks_norm[i][1] for i in mcp_indices) / 5.0
        self.palm_center_norm = (cx_norm, cy_norm)

        # 3. Состояние разогнутости пальцев
        self.fingers_up = self._detect_fingers_up()

        # 4. Bounding box ладони
        xs = [p[0] for p in landmarks_px]
        ys = [p[1] for p in landmarks_px]
        self.bbox = (min(xs), min(ys), max(xs), max(ys))

    def get_norm_distance(self, idx1: int, idx2: int) -> float:
        """
        3D-взвешенное нормализованное расстояние между кончиками пальцев.
        Учитывает разницу глубин (z-axis), предотвращая ложные срабатывания
        когда один палец находится позади другого в перспективе.
        """
        p1 = self.landmarks_px[idx1]
        p2 = self.landmarks_px[idx2]
        dx = p1[0] - p2[0]
        dy = p1[1] - p2[1]

        # Разница по глубине (z нормализован относительно размера ладони)
        z1 = self.landmarks_norm[idx1][2]
        z2 = self.landmarks_norm[idx2][2]
        dz = (z1 - z2) * self.palm_scale * 1.2

        dist_3d = math.sqrt(dx * dx + dy * dy + dz * dz)
        return dist_3d / self.palm_scale

    def _detect_fingers_up(self) -> List[bool]:
        """
        Определяет, какие пальцы вытянуты.
        Использует радиальное расстояние от запястья (0) к кончику (TIP)
        относительно сустава (PIP). Инвариантно к наклону кисти.
        """
        w0 = self.landmarks_px[0]
        up = []

        # Большой палец
        dist_thumb_tip_pinky = math.hypot(self.landmarks_px[4][0] - self.landmarks_px[17][0],
                                          self.landmarks_px[4][1] - self.landmarks_px[17][1])
        dist_thumb_ip_pinky = math.hypot(self.landmarks_px[3][0] - self.landmarks_px[17][0],
                                         self.landmarks_px[3][1] - self.landmarks_px[17][1])
        up.append(dist_thumb_tip_pinky > dist_thumb_ip_pinky * 1.1)

        # 4 остальных пальца
        tips = [8, 12, 16, 20]
        pips = [6, 10, 14, 18]
        for tip_idx, pip_idx in zip(tips, pips):
            dist_tip = math.hypot(self.landmarks_px[tip_idx][0] - w0[0], self.landmarks_px[tip_idx][1] - w0[1])
            dist_pip = math.hypot(self.landmarks_px[pip_idx][0] - w0[0], self.landmarks_px[pip_idx][1] - w0[1])
            up.append(dist_tip > dist_pip * 1.08)

        return up


class HandDetector:
    """Детектор рук с фильтрацией суставов и буфером удержания трекинга."""
    def __init__(self,
                 max_hands: int = 1,
                 model_complexity: int = Config.MODEL_COMPLEXITY,
                 detection_conf: float = Config.MIN_DETECTION_CONFIDENCE,
                 tracking_conf: float = Config.MIN_TRACKING_CONFIDENCE):
        self.mp_hands = mp.solutions.hands
        self.hands = self.mp_hands.Hands(
            static_image_mode=False,
            max_num_hands=max_hands,
            model_complexity=model_complexity,
            min_detection_confidence=detection_conf,
            min_tracking_confidence=tracking_conf
        )
        self.mp_draw = mp.solutions.drawing_utils

        # Фильтр предыдущих координат суставов (устранение микро-дрожания нейросети)
        self.prev_landmarks_px: Optional[List[Tuple[float, float]]] = None
        self.prev_landmarks_norm: Optional[List[Tuple[float, float, float]]] = None

        # Буфер сохранения руки при временной потере (смаз движения)
        self.last_valid_hand: Optional[HandData] = None
        self.lost_frames_count = 0

    def process_frame(self, frame_bgr) -> List[HandData]:
        img_h, img_w, _ = frame_bgr.shape
        frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)

        frame_rgb.flags.writeable = False
        results = self.hands.process(frame_rgb)
        frame_rgb.flags.writeable = True

        detected_hands = []

        if results.multi_hand_landmarks:
            self.lost_frames_count = 0
            for i, hand_lms in enumerate(results.multi_hand_landmarks):
                handedness = "Right"
                if results.multi_handedness and i < len(results.multi_handedness):
                    handedness = results.multi_handedness[i].classification[0].label

                curr_lms_px = []
                curr_lms_norm = []
                for lm in hand_lms.landmark:
                    px = lm.x * img_w
                    py = lm.y * img_h
                    curr_lms_px.append((px, py))
                    curr_lms_norm.append((lm.x, lm.y, lm.z))

                # Временное сглаживание точек суставов (Landmark Temporal Filter)
                alpha = Config.LANDMARK_SMOOTHING
                if self.prev_landmarks_px is not None and len(self.prev_landmarks_px) == 21:
                    smooth_px = []
                    smooth_norm = []
                    for (cx, cy), (px, py) in zip(curr_lms_px, self.prev_landmarks_px):
                        sx = alpha * cx + (1.0 - alpha) * px
                        sy = alpha * cy + (1.0 - alpha) * py
                        smooth_px.append((int(sx), int(sy)))

                    for (cx, cy, cz), (px, py, pz) in zip(curr_lms_norm, self.prev_landmarks_norm):
                        sx = alpha * cx + (1.0 - alpha) * px
                        sy = alpha * cy + (1.0 - alpha) * py
                        sz = alpha * cz + (1.0 - alpha) * pz
                        smooth_norm.append((sx, sy, sz))

                    self.prev_landmarks_px = [(p[0], p[1]) for p in smooth_px]
                    self.prev_landmarks_norm = smooth_norm
                    hand_data = HandData(smooth_px, smooth_norm, handedness)
                else:
                    self.prev_landmarks_px = [(p[0], p[1]) for p in curr_lms_px]
                    self.prev_landmarks_norm = curr_lms_norm
                    int_px = [(int(p[0]), int(p[1])) for p in curr_lms_px]
                    hand_data = HandData(int_px, curr_lms_norm, handedness)

                self.last_valid_hand = hand_data
                detected_hands.append(hand_data)
        else:
            # Рука не обнаружена в текущем кадре: проверка буфера кратковременной потери
            self.lost_frames_count += 1
            if self.last_valid_hand is not None and self.lost_frames_count <= Config.HAND_LOST_GRACE_FRAMES:
                # Удерживаем руку в течение 1-3 кадров смаза движения
                detected_hands.append(self.last_valid_hand)
            else:
                self.prev_landmarks_px = None
                self.prev_landmarks_norm = None
                self.last_valid_hand = None

        return detected_hands

    def draw_hand_skeleton(self, frame_bgr, hand_data: HandData, active_color=(0, 255, 128)):
        connections = self.mp_hands.HAND_CONNECTIONS
        lms = hand_data.landmarks_px

        # Линии связей
        for conn in connections:
            p1 = lms[conn[0]]
            p2 = lms[conn[1]]
            cv2.line(frame_bgr, p1, p2, (80, 80, 90), 2, cv2.LINE_AA)

        # Узловые точки
        for idx, pt in enumerate(lms):
            if idx in (4, 8, 12, 16, 20):
                cv2.circle(frame_bgr, pt, 6, active_color, -1, cv2.LINE_AA)
                cv2.circle(frame_bgr, pt, 8, (255, 255, 255), 1, cv2.LINE_AA)
            else:
                cv2.circle(frame_bgr, pt, 3, (180, 180, 200), -1, cv2.LINE_AA)

    def close(self):
        self.hands.close()
