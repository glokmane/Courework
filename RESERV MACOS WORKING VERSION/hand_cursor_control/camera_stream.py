"""
Асинхронный многопоточный захват видеопотока с веб-камеры (ThreadedCamera).
Устраняет блокировки ввода-вывода (I/O), исключает пропуски кадров сенсора macOS
и обеспечивает максимальный FPS (30 - 60 FPS) с минимальной задержкой.
"""

import threading
import time
from typing import Optional, Tuple
import cv2
import numpy as np


class ThreadedCamera:
    """Многопоточный захват видео с камеры для нулевой задержки и высокого FPS."""
    def __init__(self, camera_index: int = 0, width: int = 640, height: 480 = 480, target_fps: int = 30):
        self.camera_index = camera_index
        self.width = width
        self.height = height
        self.target_fps = target_fps

        # На macOS пробуем нативный бэкенд CAP_AVFOUNDATION
        self.cap = cv2.VideoCapture(self.camera_index, cv2.CAP_AVFOUNDATION)
        if not self.cap.isOpened():
            # Резервный вызов
            self.cap = cv2.VideoCapture(self.camera_index)

        if self.cap.isOpened():
            # Настройка параметров камеры
            self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
            self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
            self.cap.set(cv2.CAP_PROP_FPS, self.target_fps)
            # Отключаем буферизацию для нулевой задержки
            self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

        self.latest_frame: Optional[np.ndarray] = None
        self.ret: bool = False
        self.running: bool = False
        self.lock = threading.Lock()
        self.thread: Optional[threading.Thread] = None

    def is_opened(self) -> bool:
        return self.cap.isOpened()

    def start(self) -> "ThreadedCamera":
        """Запускает фоновый поток непрерывного чтения кадров."""
        if not self.cap.isOpened():
            return self

        self.running = True
        # Читаем первый кадр синхронно для разогрева
        ret, frame = self.cap.read()
        if ret and frame is not None:
            self.latest_frame = frame
            self.ret = True

        self.thread = threading.Thread(target=self._capture_worker, daemon=True)
        self.thread.start()
        return self

    def _capture_worker(self):
        """Фоновый цикл непрерывного считывания с аппаратного датчика камеры."""
        while self.running:
            if not self.cap.isOpened():
                time.sleep(0.05)
                continue

            ret, frame = self.cap.read()
            if ret and frame is not None:
                with self.lock:
                    self.latest_frame = frame
                    self.ret = True
            else:
                time.sleep(0.005)

    def read(self) -> Tuple[bool, Optional[np.ndarray]]:
        """Мгновенно возвращает самый свежий доступный кадр (0 мс задержки)."""
        with self.lock:
            if self.latest_frame is not None:
                return self.ret, self.latest_frame.copy()
            return False, None

    def release(self):
        """Останавливает поток и освобождает камеру."""
        self.running = False
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=0.5)
        if self.cap and self.cap.isOpened():
            self.cap.release()
