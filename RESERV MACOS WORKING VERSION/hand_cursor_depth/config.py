"""
Конфигурация приложения управления курсором жестами рук (Air Mouse Pro).
Оптимизирована для эталонной стабильности распознавания руки и нажатий пальцев на 30 FPS.
"""

import os

# Устанавливаем кэш matplotlib во временную директорию для быстрого старта
os.environ["MPLCONFIGDIR"] = "/tmp/matplotlib_cache"


class Config:
    # --- НАСТРОЙКИ КАМЕРЫ ---
    CAMERA_INDEX = 0             # Индекс камеры (0 - встроенная камера Mac)
    CAM_WIDTH = 640              # 640x480 — идеальный баланс четкости и минимальной задержки
    CAM_HEIGHT = 480
    TARGET_FPS = 30              # Стандартная частота 30 FPS
    FLIP_HORIZONTAL = True       # Зеркальное отображение

    # --- НЕЙРОСЕТЬ MEDIAPIPE (ПОВЫШЕННАЯ ТОЧНОСТЬ) ---
    # model_complexity=1: полная высокоточная модель MediaPipe Hands.
    # Обеспечивает в 2 раза меньшую погрешность детекции кончиков пальцев при сложных ракурсах.
    MODEL_COMPLEXITY = 1
    MAX_NUM_HANDS = 1            # 1 рука для стабильного отслеживания без путаницы
    MIN_DETECTION_CONFIDENCE = 0.65  # Высокий порог первичного обнаружения руки
    MIN_TRACKING_CONFIDENCE = 0.65   # Высокий порог удержания трекинга

    # --- СТАБИЛИЗАЦИЯ И ФИЛЬТРАЦИЯ ТОЧЕК РУКИ (LANDMARK SMOOTHING) ---
    LANDMARK_SMOOTHING = 0.65        # Сглаживание сырых 3D координат суставов (устраняет дрожание скелета)
    HAND_LOST_GRACE_FRAMES = 3       # Буфер удержания при кратковременном смазе движения (3 кадра)

    # --- ЗОНА ВЗАИМОДЕЙСТВИЯ (ACTIVE SCREEN BOX) ---
    BOX_LEFT = 0.15              # Отступ слева (15%)
    BOX_RIGHT = 0.85             # Отступ справа (85%)
    BOX_TOP = 0.15               # Отступ сверху (15%)
    BOX_BOTTOM = 0.85            # Отступ снизу (85%)

    # --- ФИЛЬТР КУРСOPA (1-EURO FILTER) ---
    ONE_EURO_MIN_CUTOFF = 1.0    # Фильтрация покоя (минимальная частота среза)
    ONE_EURO_BETA = 0.05         # Быстрота отклика при ускорении кисти
    ONE_EURO_D_CUTOFF = 1.0
    DEADZONE_RADIUS = 2.0        # Мертвая зона микро-движений

    # --- ДВУХПОРОГОВАЯ СИСТЕМА КАСАНИЙ (ГИСТЕРЕЗИС / SCHMITT TRIGGER) ---
    # Исключает дребезг контактов: касание начинается при значении ENTER,
    # а завершается только при размыкании выше EXIT.
    # [1. Большой + Указательный: ЛКМ / Захват]
    INDEX_TOUCH_ENTER = 0.35
    INDEX_TOUCH_EXIT = 0.44

    # [2. Большой + Средний: ПКМ]
    MIDDLE_TOUCH_ENTER = 0.35
    MIDDLE_TOUCH_EXIT = 0.44

    # [3. Большой + Безымянный: Скролл]
    RING_TOUCH_ENTER = 0.37
    RING_TOUCH_EXIT = 0.46

    # [4. Большой + Мизинец: Зум]
    PINKY_TOUCH_ENTER = 0.39
    PINKY_TOUCH_EXIT = 0.48

    # --- ВРЕМЕННЫЕ ПОРОГИ ДЛЯ КЛИКА И ЗАХВАТА ---
    DRAG_HOLD_DELAY_SEC = 0.26   # Время удержания для Захвата (Drag & Drop)
    CLICK_COOLDOWN_SEC = 0.28    # Интервал между повторными кликами
    FREEZE_ON_CLICK_MS = 100     # Временная фиксация курсора в момент клика
    TOUCH_CONFIRM_FRAMES = 2     # Дебаунс: подтверждение касания в течение 2 кадров

    # --- НАСТРОЙКИ СКРОЛЛА ---
    SCROLL_SPEED_MULTIPLIER = 16.0
    SCROLL_DEADZONE = 0.010
    NATURAL_SCROLLING = True     # Естественный скролл macOS

    # --- НАСТРОЙКИ ЗУМА ---
    ZOOM_SPEED = 1.0
    ZOOM_COOLDOWN_SEC = 0.20
    ZOOM_HAND_DELTA_THRESHOLD = 0.02
    ZOOM_TWO_HAND_THRESHOLD = 0.04

    # --- 3D-ГЛУБИНА И МАТРИЦА ПРОСТРАНСТВА (DEPTH ENGINE) ---
    REFERENCE_DEPTH_CM = 50.0        # Базовое расстояние до камеры для калибровки 1.0x DPI (50 см)
    DEPTH_OPTIMAL_MIN = 32.0         # Минимальная оптимальная дистанция (см)
    DEPTH_OPTIMAL_MAX = 78.0         # Максимальная оптимальная дистанция (см)
    Z_PUSH_VELOCITY_TH = -40.0       # Порог скорости движения вперед для жеста Z-Push клика (см/с)
    SHOW_DEPTH_RADAR = True          # Отображать 3D-голографический радар глубины
    SHOW_DEPTH_MATRIX = True         # Пространственная матрица глубины
    AUTO_DPI_DEPTH_COMP = True       # Автокомпенсация чувствительности по удалению руки
    Z_PUSH_CLICK_ENABLED = True      # Включен ли воздушный клик "нажатие вглубь"

    # --- ВИЗУАЛИЗАЦИЯ И HUD ---
    SHOW_HUD = True
    SHOW_LANDMARKS = True
    SHOW_ACTIVE_ZONE = True
    HUD_SCALE = 1.0
