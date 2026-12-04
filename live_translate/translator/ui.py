import os
import threading
from importlib.util import find_spec
from pathlib import Path
from time import monotonic

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QKeySequence, QPalette, QShortcut
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
    QLabel, QMainWindow, QPlainTextEdit, QProgressBar, QPushButton, QTabWidget,
    QVBoxLayout, QWidget,
)

from .audio import (
    LevelCheck, SpeechSession, input_format, microphone, microphone_devices,
    peak_dbfs, timing_for, usb_input_rank, web_vad,
)
from .conference import Conference
from .engine import SpeechTranslation, TranslationWorker
from .models import Translator, build_asr, load_glossary, text_blocks
from .slides import read_slides

LANGUAGE = {"en": "English", "zh": "简体中文"}

STYLE = """
QMainWindow { background: palette(window); }
QFrame#operatorHeader { background: palette(base); border-bottom: 1px solid #dce5ee; }
QLabel#title { font-size: 16px; font-weight: 700; }
QLabel#pageTitle { font-size: 25px; font-weight: 700; }
QLabel#cardTitle { font-size: 18px; font-weight: 700; }
QLabel#slideCounter { font-weight: 700; }
QLabel#sub { color: #526579; }
QLabel#indicator { color: #355976; font-weight: 600; }
QFrame#card { background: palette(base); border: 1px solid #dce5ee; border-radius: 12px; }
QPushButton, QComboBox {
  background: palette(button); border: 1px solid #bacadb; border-radius: 7px; padding: 7px 11px;
}
QComboBox { padding-right: 28px; }
QComboBox::drop-down {
  subcontrol-origin: padding; subcontrol-position: top right; width: 24px; border: 0;
}
QComboBox#screenSelect { background: #eef4fa; }
QPushButton:hover, QComboBox:hover, QComboBox#screenSelect:hover {
  border-color: #7e9ab4; background: #e5eef7;
}
QPushButton:pressed { background: #d6e5f3; }
QPushButton:focus, QComboBox:focus, QPlainTextEdit:focus { border-color: #355f83; }
QPushButton#primary {
  background: #345f86; border-color: #345f86; color: #ffffff; font-weight: 600;
}
QPushButton#primary:hover { background: #294d6e; }
QPushButton#primary:pressed { background: #203d59; }
QPushButton#primary:focus { border: 2px solid #a5c4e0; padding: 6px 10px; }
QPushButton:disabled, QPushButton#primary:disabled, QComboBox:disabled, QComboBox#screenSelect:disabled {
  color: #596c7f; background: #edf2f7; border-color: #d6e1ec;
}
QComboBox QAbstractItemView { background: palette(base); border: 1px solid #bacadb; }
QPlainTextEdit { background: palette(base); border: 1px solid #bacadb; border-radius: 7px; padding: 8px; }
QTabWidget::pane { border: 0; }
QTabBar::tab { padding: 8px 14px; margin-right: 5px; border-radius: 6px; color: #526579; }
QTabBar::tab:hover { background: #e5eef7; }
QTabBar::tab:selected { background: #dce9f6; color: #254768; font-weight: 600; }
QProgressBar { background: #e1ecf7; border: 0; border-radius: 3px; max-height: 7px; }
QProgressBar::chunk { background: #345f86; border-radius: 3px; }
"""


class Events(QObject):
    ready = Signal(int)
    closed = Signal(int)
    problem = Signal(str, int, str)
    text = Signal(int, str, str)
    speech = Signal(int, object)
    caption = Signal(int, object, str, str)
    slides = Signal(int, object)
    check_done = Signal(str)


def interface_font(size, chinese=False):
    font = QFont()
    families = ["Microsoft YaHei UI", "Microsoft YaHei", "SimSun", "Segoe UI"]
    font.setFamilies(families if chinese else ["Segoe UI", "Microsoft YaHei UI", "Arial"])
    font.setPointSize(size)
    return font


def setup_appearance(app):
    fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    installed = QFontDatabase.families()
    if "Segoe UI" not in installed:
        for name in ("segoeui.ttf", "segoeuib.ttf"):
            QFontDatabase.addApplicationFont(str(fonts / name))
    if "Microsoft YaHei UI" not in installed:
        QFontDatabase.addApplicationFont(str(fonts / "msyh.ttc"))
    app.setStyle("Fusion")
    palette = app.style().standardPalette()
    role = QPalette.ColorRole
    colors = {
        role.Window: "#f1f6fa",
        role.WindowText: "#172a3d",
        role.Base: "#fcfdff",
        role.AlternateBase: "#e5eef7",
        role.Text: "#172a3d",
        role.Button: "#fcfdff",
        role.ButtonText: "#172a3d",
        role.Highlight: "#345f86",
        role.HighlightedText: "#ffffff",
        role.PlaceholderText: "#596c7f",
    }
    for color_role, color in colors.items():
        palette.setColor(color_role, QColor(color))
    for color_role in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, color_role, QColor("#596c7f"))
    app.setPalette(palette)
    app.setFont(interface_font(11))
    app.setStyleSheet(STYLE)


def card(title, placeholder="", editable=False):
    frame = QFrame(objectName="card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(15, 13, 15, 15)
    layout.addWidget(QLabel(title))
    field = QPlainTextEdit()
    field.setPlaceholderText(placeholder)
    field.setReadOnly(not editable)
    field.setFont(interface_font(13, title == "简体中文"))
    layout.addWidget(field)
    return frame, field


class Audience(QWidget):
    def __init__(self):
        super().__init__(None, Qt.WindowType.Window)
        self.setWindowTitle("Окно аудитории")
        self.setStyleSheet("QWidget { background: #131f2d; color: #eff5fb; }")
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(32, 24, 32, 24)
        self.layout.addStretch()
        self.labels = {}
        for target in LANGUAGE:
            label = QLabel()
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setFont(interface_font(27, target == "zh"))
            self.labels[target] = label
            self.layout.addWidget(label)
            label.hide()
        self.layout.addStretch()
        QShortcut(QKeySequence("Esc"), self, activated=self.hide)
        self.resize(900, 245)

    def update_captions(self, captions):
        for target, label in self.labels.items():
            text, final = captions.get(target, ("", True))
            label.setStyleSheet("color: #eff5fb;" if final else "color: #b7d1eb;")
            label.setText(text)
            label.setVisible(bool(text))


class Window(QMainWindow):
    def __init__(self, args):
        super().__init__()
        self.args = args
        self.glossary = load_glossary(args.glossary)
        self.events = Events(self)
        self.events.ready.connect(self._speech_ready)
        self.events.closed.connect(self._speech_closed)
        self.events.problem.connect(self._problem)
        self.events.text.connect(self._text_result)
        self.events.speech.connect(self._speech_result)
        self.events.caption.connect(self._caption)
        self.events.slides.connect(self._slides_ready)
        self.events.check_done.connect(self._check_done)
        self.worker = TranslationWorker(
            lambda: Translator(args.nllb, args.mt_device, args.mt_threads, self.glossary)
        )
        self.audience = Audience()
        self.text_request = self.session_id = self.deck_id = 0
        self.latest = None
        self.captions = {}
        self.final_rows = {}
        self.deck = []
        self._slide_index = -1
        self.asr = {}
        self.session = None
        self.stop_event = None
        self.check_stop = None
        self.level_check = None
        self.speech_targets = ()
        self.closing = False
        self.setWindowTitle("Живой перевод")
        self.resize(960, 580)
        self.setMinimumSize(720, 550)
        self._build()
        if getattr(args, "conference", False):
            self.tabs.setCurrentWidget(self.conference)
        self._devices()
        self.level_timer = QTimer(self, interval=80)
        self.level_timer.timeout.connect(self._level)
        self.level_timer.start()
        self._warm()

    def _build(self):
        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        header_frame = QFrame(objectName="operatorHeader")
        header = QHBoxLayout(header_frame)
        header.setContentsMargins(22, 11, 22, 11)
        header.addWidget(QLabel("●", objectName="indicator"))
        header.addWidget(QLabel("Живой перевод", objectName="title"))
        header.addStretch()
        self.direction = QLabel(objectName="sub")
        header.addWidget(self.direction)
        layout.addWidget(header_frame)

        body = QVBoxLayout()
        body.setContentsMargins(22, 13, 22, 12)
        body.setSpacing(10)
        layout.addLayout(body, 1)

        self.selectors = QWidget()
        selectors = QHBoxLayout(self.selectors)
        selectors.setContentsMargins(0, 0, 0, 0)
        self.languages = {}
        for target, title in LANGUAGE.items():
            toggle = QCheckBox(title)
            toggle.setChecked(True)
            toggle.toggled.connect(self._targets_changed)
            self.languages[target] = toggle
            selectors.addWidget(toggle)
        selectors.addStretch()
        self.audience_screen = QComboBox()
        self.audience_screen.setAccessibleName("Монитор для аудитории")
        for index, screen in enumerate(QGuiApplication.screens(), 1):
            self.audience_screen.addItem(f"Экран {index} · {screen.name()}", screen)
        selectors.addWidget(self.audience_screen)
        audience_button = QPushButton("Окно аудитории")
        audience_button.clicked.connect(self._show_audience)
        selectors.addWidget(audience_button)
        body.addWidget(self.selectors)

        self.tabs = QTabWidget()
        speech_tab = self._speech_tab()
        self.conference = Conference(
            self.worker, self._open_deck, self._choose_slide, lambda: self.screen(), self.audience.hide,
            self._conference_audio_card(),
        )
        self.conference.outputs_opened.connect(self._conference_opened)
        QShortcut(QKeySequence("Esc"), self, activated=self.conference.hide_outputs)
        self.tabs.addTab(self.conference, "Конференция")
        self.tabs.addTab(speech_tab, "Микрофон")
        self.tabs.addTab(self._text_tab(), "Перевод текста")
        self.tabs.currentChanged.connect(self._tab_changed)
        body.addWidget(self.tabs, 1)
        self.status = QLabel("Подготовка моделей…", objectName="sub")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        body.addWidget(self.status)
        self._tab_changed()

    def _tab_changed(self):
        conference = self.tabs.currentWidget() is self.conference
        self.selectors.setVisible(not conference)
        self.direction.setText("Русский → 简体中文" if conference else "Русский → English / 简体中文")

    def _text_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        toolbar = QHBoxLayout()
        open_button = QPushButton("Открыть PPTX")
        open_button.clicked.connect(self._open_deck)
        toolbar.addWidget(open_button)
        self.slide = QComboBox()
        self.slide.setAccessibleName("Слайд")
        self.slide.setPlaceholderText("Слайд")
        self.slide.setEnabled(False)
        self.slide.currentIndexChanged.connect(self._select_slide)
        toolbar.addWidget(self.slide)
        toolbar.addStretch()
        self.translate_button = QPushButton("Перевести", objectName="primary")
        self.translate_button.clicked.connect(self._translate_text)
        toolbar.addWidget(self.translate_button)
        layout.addLayout(toolbar)
        source, self.input = card("Русский текст", "Введите текст или откройте презентацию", True)
        self.input.textChanged.connect(self._invalidate_text)
        layout.addWidget(source, 1)
        outputs, self.text_fields = self._outputs()
        layout.addLayout(outputs, 2)
        QShortcut(QKeySequence("Ctrl+Return"), page, activated=self._translate_text,
                  context=Qt.ShortcutContext.WidgetWithChildrenShortcut)
        return page

    def _speech_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        toolbar = QHBoxLayout()
        self.devices = QComboBox()
        self.devices.setAccessibleName("Микрофон")
        self.devices.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.devices.setMinimumContentsLength(12)
        toolbar.addWidget(self.devices, 1)
        self.refresh = QPushButton("Обновить")
        self.refresh.clicked.connect(self._devices)
        toolbar.addWidget(self.refresh)
        self.profile = QComboBox()
        self.profile.setAccessibleName("Профиль распознавания")
        vosk_path = self.args.vosk
        if vosk_path is None:
            local = Path(__file__).resolve().parents[1] / "models" / "vosk-model-small-ru-0.22"
            if local.is_dir() and find_spec("vosk"):
                vosk_path = local
        if vosk_path:
            self.profile.addItem("Быстро · Vosk", str(vosk_path))
        self.profile.addItem("Точно · Whisper", "")
        toolbar.addWidget(self.profile)
        self.start_button = QPushButton("Начать", objectName="primary")
        self.start_button.clicked.connect(lambda: self._toggle_speech())
        toolbar.addWidget(self.start_button)
        self.export = QPushButton("Экспорт SRT")
        self.export.setEnabled(False)
        self.export.clicked.connect(self._export)
        toolbar.addWidget(self.export)
        layout.addLayout(toolbar)
        self.meter = QProgressBar()
        self.meter.setAccessibleName("Уровень микрофона")
        self.meter.setRange(0, 100)
        self.meter.setTextVisible(False)
        routing = QHBoxLayout()
        self.channel = QComboBox()
        self.channel.setAccessibleName("Канал аудиовхода")
        for label, value in (("Оба / моно", None), ("Левый · L", 0), ("Правый · R", 1)):
            self.channel.addItem(label, value)
        routing.addWidget(QLabel("Входной канал"))
        routing.addWidget(self.channel)
        self.check_button = QPushButton("Проверить звук")
        self.check_button.clicked.connect(self._toggle_check)
        routing.addWidget(self.check_button)
        self.peak = QLabel("— dBFS")
        routing.addWidget(self.peak)
        routing.addStretch()
        layout.addLayout(routing)
        layout.addWidget(self.meter)
        source, self.source = card("Русская речь", "Здесь появится распознанная реплика")
        layout.addWidget(source, 1)
        outputs, self.speech_fields = self._outputs()
        layout.addLayout(outputs, 2)
        return page

    def _conference_audio_card(self):
        card = QFrame(objectName="card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 13, 16, 13)
        layout.setSpacing(8)
        layout.addWidget(QLabel("Микрофон", objectName="cardTitle"))
        self.audio_input = QLabel()
        self.audio_input.setTextFormat(Qt.TextFormat.PlainText)
        self.audio_input.setWordWrap(True)
        layout.addWidget(self.audio_input)
        self.audio_meter = QProgressBar()
        self.audio_meter.setAccessibleName("Уровень микрофона")
        self.audio_meter.setRange(0, 100)
        self.audio_meter.setValue(0)
        self.audio_meter.setTextVisible(False)
        layout.addWidget(self.audio_meter)
        self.audio_peak = QLabel("Микрофон выключен", objectName="sub")
        layout.addWidget(self.audio_peak)
        layout.addStretch()
        buttons = QHBoxLayout()
        self.audio_check = QPushButton("Проверить звук")
        self.audio_check.clicked.connect(self._toggle_check)
        self.audio_start = QPushButton("Начать", objectName="primary")
        self.audio_start.clicked.connect(lambda: self._toggle_speech(conference=True))
        buttons.addWidget(self.audio_check)
        buttons.addStretch()
        buttons.addWidget(self.audio_start)
        layout.addLayout(buttons)
        self.devices.currentIndexChanged.connect(self._audio_input_changed)
        self.channel.currentIndexChanged.connect(self._audio_input_changed)
        self._audio_input_changed()
        return card

    def _audio_input_changed(self):
        device = self.devices.currentText()
        text = f"{device} · {self.channel.currentText()}" if device else "Выберите вход во вкладке «Микрофон»"
        self.audio_input.setText(text)

    def _outputs(self):
        grid = QGridLayout()
        fields = {}
        for column, (target, title) in enumerate(LANGUAGE.items()):
            frame, fields[target] = card(title)
            grid.addWidget(frame, 0, column)
        return grid, fields

    def _targets(self):
        return tuple(target for target, box in self.languages.items() if box.isChecked())

    def _conference_opened(self):
        if self.stop_event and "zh" not in self.speech_targets:
            self.conference.display_message(
                "Текущий сеанс переводит на другой язык. Остановите его и снова нажмите «Начать»."
            )

    def _targets_changed(self):
        self._invalidate_text()

    def _invalidate_text(self):
        self.text_request += 1
        for field in getattr(self, "text_fields", {}).values():
            field.clear()

    def _warm(self):
        def warm_step(target):
            return lambda model, _: model.translate("Перевод готов.", target)

        def ready(model, waited):
            self.events.problem.emit("status", 0, "Переводчик готов")

        steps = [warm_step(target) for target in LANGUAGE] + [ready]
        self.worker.submit(2, lambda: not self.closing, steps,
                           lambda exc: self.events.problem.emit("status", 0, str(exc)))

    def _translate_text(self):
        targets = self._targets()
        blocks = list(text_blocks(self.input.toPlainText()))
        if not blocks or not targets:
            self.status.setText("Введите текст и выберите язык перевода")
            return
        self._invalidate_text()
        request = self.text_request
        self.status.setText("Перевод текста…")
        valid = lambda: not self.closing and request == self.text_request
        results = {target: [] for target in targets}

        def steps():
            for block in blocks:
                for target in targets:
                    def translate(model, queued, text=block, language=target):
                        value = model.translate(text, language)
                        results[language].append(value)
                        self.events.text.emit(request, language, "\n".join(results[language]))
                    yield translate
            yield lambda model, queued: self.events.text.emit(request, "", "")

        self.worker.submit(2, valid, steps(), lambda exc: self.events.problem.emit("text", request, str(exc)))

    def _text_result(self, request, target, result):
        if request == self.text_request:
            if target:
                self.text_fields[target].setPlainText(result)
            else:
                self.status.setText("Перевод готов")

    def _devices(self):
        selected = self.devices.currentData()
        self.devices.clear()
        try:
            for index, name in microphone_devices():
                self.devices.addItem(name, index)
            index = self.devices.findData(selected)
            if index >= 0:
                self.devices.setCurrentIndex(index)
            elif self.devices.count():
                best = max(range(self.devices.count()), key=lambda i: usb_input_rank(self.devices.itemText(i)))
                if usb_input_rank(self.devices.itemText(best)):
                    self.devices.setCurrentIndex(best)
        except Exception as exc:
            self.status.setText(f"Микрофон: {exc}")

    def _toggle_speech(self, *, conference=False):
        if self.stop_event is not None:
            self.stop_event.set()
            self._sync_audio_controls()
            self.status.setText("Завершение реплики…")
            return
        if self.check_stop is not None:
            return
        conference = conference or self.conference.speech_live
        targets = ("zh",) if conference else self._targets()
        device, channel = self.devices.currentData(), self.channel.currentData()
        if not targets or device is None:
            self.status.setText("Выберите микрофон и язык перевода")
            return
        self.session_id += 1
        run = self.session_id
        self.latest = None
        self.captions = {}
        self.final_rows = {}
        self.speech_targets = targets
        self.export.setEnabled(False)
        self.source.clear()
        for field in self.speech_fields.values():
            field.clear()
        self.audience.update_captions({})
        self.conference.caption()
        self.stop_event = stop = threading.Event()
        self._sync_audio_controls()
        self.status.setText("Подготовка микрофона…")
        profile = self.profile.currentData()
        threading.Thread(target=self._speech_job,
                         args=(run, device, channel, targets, profile, stop, conference),
                         daemon=True).start()

    def _speech_job(self, run, device, channel, targets, profile, stop, conference):
        session = None
        problem = lambda exc: self.events.problem.emit("speech", run, str(exc))
        valid = lambda: not self.closing and run == self.session_id
        translation = SpeechTranslation(
            self.worker, targets, valid,
            lambda segment, language, result, *_: self.events.caption.emit(run, segment, language, result),
            problem,
        )

        def recognized(segment):
            self.events.speech.emit(run, segment)
            if segment.text:
                translation.submit(segment)

        try:
            if profile not in self.asr:
                self.asr[profile] = build_asr(self.args, self.glossary, Path(profile) if profile else None)
            if stop.is_set():
                return
            session = SpeechSession(self.asr[profile], web_vad(), recognized, problem,
                                    native=input_format(device, channel, prefer_native=conference),
                                    timing=timing_for(self.args, bool(profile)), channel=channel)
            self.session = session
            with microphone(device, session) as stream:
                self.events.ready.emit(run)
                while not stop.wait(0.08) and not session.stopped.is_set():
                    if not stream.active:
                        raise RuntimeError("Поток микрофона прерван.")
        except Exception as exc:
            problem(exc)
        finally:
            if session:
                session.finish()
                session.wait()
                if session.dropped:
                    problem(f"Пропущено аудиоблоков: {session.dropped}")
                translation.latest = None
                flushed = threading.Event()
                self.worker.submit(1, valid, [lambda *_: flushed.set()], lambda exc: flushed.set())
                while not self.closing and not flushed.wait(0.1):
                    continue
            self.session = None
            self.events.closed.emit(run)

    def _sync_audio_controls(self):
        speech, check = self.stop_event, self.check_stop
        for widget in (self.devices, self.refresh, self.channel):
            widget.setEnabled(speech is None and check is None)
        for widget in (self.profile, *self.languages.values()):
            widget.setEnabled(speech is None)
        for button in (self.start_button, self.audio_start):
            button.setText("Остановить" if speech else "Начать")
            button.setEnabled(check is None and (speech is None or not speech.is_set()))
        for button in (self.check_button, self.audio_check):
            button.setText("Завершить проверку" if check else "Проверить звук")
            button.setEnabled(speech is None and (check is None or not check.is_set()))

    def _speech_ready(self, run):
        if run == self.session_id and self.stop_event and not self.stop_event.is_set():
            self.status.setText("Микрофон включён")

    def _speech_closed(self, run):
        if run == self.session_id:
            self.stop_event = None
            self.speech_targets = ()
            self._sync_audio_controls()
            if self.status.text() in ("Микрофон включён", "Завершение реплики…", "Подготовка микрофона…"):
                self.status.setText("Микрофон остановлен")

    def _speech_result(self, run, segment):
        if run != self.session_id:
            return
        if self.latest is None or self.latest.id != segment.id:
            self.captions = {}
            for field in self.speech_fields.values():
                field.clear()
        self.latest = segment
        self.source.setPlainText(segment.text)

    def _caption(self, run, segment, language, result):
        if run != self.session_id:
            return
        if segment.final:
            self.final_rows.setdefault(language, []).append((segment, result))
            self.export.setEnabled(True)
        if self.latest and (segment.id, segment.revision) == (self.latest.id, self.latest.revision):
            self.captions[language] = result, segment.final
            self.speech_fields[language].setPlainText(result)
            self.audience.update_captions(self.captions)
            if language == "zh":
                self.conference.caption(result, segment.final)

    def _level(self):
        monitor = self.session or self.level_check
        level = monitor.level if monitor else 0
        db = peak_dbfs(level)
        value = round((db + 60) * 100 / 60)
        self.meter.setValue(value)
        self.audio_meter.setValue(value)
        reading = ("≤ −60" if db == -60 else str(db)) + " dBFS"
        self.peak.setText((reading + " · близко к перегрузке" if db >= -1 else reading)
                          if monitor else "— dBFS")
        if monitor:
            signal = "Близко к перегрузке" if db >= -1 else "Сигнал есть" if level else "Нет сигнала"
            self.audio_peak.setText(f"{reading} · {signal}")
        else:
            self.audio_peak.setText("— dBFS" if self.stop_event or self.check_stop else "Микрофон выключен")

    def _toggle_check(self):
        if self.check_stop is not None:
            self.check_stop.set()
            self._sync_audio_controls()
            return
        if self.stop_event is not None:
            return
        device, channel = self.devices.currentData(), self.channel.currentData()
        if device is None:
            self.status.setText("Выберите вход Windows")
            return
        self.check_stop = stop = threading.Event()
        self._sync_audio_controls()
        self.status.setText("Проверка входного сигнала…")

        def listen():
            message = "Проверка звука завершена"
            try:
                self.level_check = LevelCheck(input_format(device, channel, prefer_native=True), channel)
                with microphone(device, self.level_check) as stream:
                    while not stop.wait(0.08):
                        if not stream.active:
                            raise RuntimeError("Входной аудиопоток прерван.")
            except Exception as exc:
                message = f"Проверка входа: {exc}"
            finally:
                self.level_check = None
                self.events.check_done.emit(message)

        threading.Thread(target=listen, daemon=True).start()

    def _check_done(self, message):
        self.check_stop = None
        self._sync_audio_controls()
        self.status.setText(message)

    def _problem(self, category, request, message):
        current = {"text": self.text_request, "speech": self.session_id, "deck": self.deck_id, "status": 0}
        if request == current[category]:
            self.status.setText(message)

    def _show_audience(self):
        self.conference.hide_outputs()
        screen = self.audience_screen.currentData()
        if screen not in QGuiApplication.screens():
            screen = QGuiApplication.primaryScreen()
        if screen:
            rect = screen.availableGeometry()
            self.audience.setGeometry(rect.x() + 16, rect.bottom() - 230, rect.width() - 32, 210)
        self.audience.show()
        self.audience.raise_()

    def _open_deck(self):
        path, _ = QFileDialog.getOpenFileName(self, "Открыть PowerPoint", "", "PowerPoint (*.pptx)")
        if not path:
            return
        self.deck_id += 1
        revision = self.deck_id

        def load():
            try:
                self.events.slides.emit(revision, (Path(path), read_slides(path)))
            except Exception as exc:
                self.events.problem.emit("deck", revision, str(exc))

        threading.Thread(target=load, daemon=True).start()

    def _slides_ready(self, revision, result):
        if revision != self.deck_id:
            return
        path, slides = result
        self.deck = slides
        self.conference.load_deck(path, slides)
        self.slide.blockSignals(True)
        self.slide.clear()
        self.slide.addItems([f"Слайд {i}" for i in range(1, len(slides) + 1)])
        self.slide.setEnabled(bool(slides))
        self.slide.blockSignals(False)
        if slides:
            self.slide.blockSignals(True)
            self.slide.setCurrentIndex(0)
            self.slide.blockSignals(False)
            self._select_slide(0)
        else:
            self.status.setText("В презентации нет доступных слайдов")

    def _select_slide(self, index):
        if not 0 <= index < len(self.deck):
            return
        self._slide_index = index
        self.input.setPlainText(self.deck[index])
        self.conference.show_slide(index)
        if self.tabs.currentWidget() is self.conference or self.conference.live:
            return
        if self.deck[index].strip() and self._targets():
            self._translate_text()
        revision, targets = self.deck_id, self._targets()

        def prepare():
            for text in self.deck[index + 1:index + 3]:
                for block in text_blocks(text):
                    for target in targets:
                        yield lambda model, queued, s=block, t=target: model.translate(s, t)

        self.worker.submit(
            3, lambda: not self.closing and revision == self.deck_id and index == self._slide_index,
            prepare(), lambda exc: None,
        )

    def _choose_slide(self, index):
        if 0 <= index < len(self.deck):
            self.slide.setCurrentIndex(index)

    def _export(self):
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт субтитров", "speech.srt", "SRT (*.srt)")
        if not path or not self.final_rows:
            return
        destination = Path(path)
        rows = {}
        for language, entries in self.final_rows.items():
            for segment, result in entries:
                rows.setdefault(segment.id, (segment, {}))[1][language] = result
        first = min(seg.started for seg, _ in rows.values())
        lines = []
        end = 0
        for index, (segment, translations) in enumerate((rows[i] for i in sorted(rows)), 1):
            start = max(end, round((segment.started - first) * 1000))
            end = max(start + 1, round((segment.ended - first) * 1000))
            text = "\n".join(translations[key] for key in LANGUAGE if key in translations)
            lines.append(f"{index}\n{_timestamp(start)} --> {_timestamp(end)}\n{text}\n")
        try:
            destination.write_text("\n".join(lines), encoding="utf-8-sig")
            self.status.setText("Субтитры сохранены")
        except OSError as exc:
            self.status.setText(str(exc))

    def closeEvent(self, event):
        self.closing = True
        if self.stop_event:
            self.stop_event.set()
        if self.check_stop:
            self.check_stop.set()
        self.conference.shutdown()
        self.worker.close()
        self.audience.close()
        super().closeEvent(event)


def _timestamp(ms):
    seconds, remainder = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02},{remainder:03}"


def run(args):
    app = QApplication([])
    setup_appearance(app)
    window = Window(args)
    window.show()
    return app.exec()
