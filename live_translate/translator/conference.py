import re
import threading
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import Signal, Qt
from PySide6.QtGui import QFont, QFontMetrics, QGuiApplication, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
    QVBoxLayout, QWidget,
)

from .models import text_blocks
from .powerpoint import export_slides, follow


class Stage(QWidget):
    def __init__(self, heading, *, captions=False):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setWindowTitle(heading)
        self.setStyleSheet("QWidget { background: #131f2d; color: #eff5fb; }")
        self.captions = captions
        layout = QVBoxLayout(self)
        layout.setContentsMargins(60, 42, 60, 42)
        header = QHBoxLayout()
        title = QLabel(heading)
        title.setStyleSheet("color: #a7bdd3; font-weight: 600; font-size: 24px;")
        header.addWidget(title)
        self.counter = QLabel()
        self.counter.setStyleSheet("color: #a7bdd3; font-size: 20px;")
        header.addStretch()
        header.addWidget(self.counter)
        layout.addLayout(header)
        rule = QFrame()
        rule.setFixedHeight(1)
        rule.setStyleSheet("background: #314356;")
        layout.addWidget(rule)
        self.body = QLabel()
        self.body.setMinimumSize(0, 0)
        self.body.setTextFormat(Qt.TextFormat.PlainText)
        self.body.setWordWrap(True)
        self.body.setAlignment(Qt.AlignmentFlag.AlignVCenter | (
            Qt.AlignmentFlag.AlignHCenter if captions else Qt.AlignmentFlag.AlignLeft))
        self.slide_image = QPixmap()
        self.preview = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.preview.hide()
        content = QHBoxLayout()
        content.setSpacing(28)
        content.addWidget(self.preview, 3)
        content.addWidget(self.body, 2)
        layout.addLayout(content, 1)

    def set_slide_image(self, path=""):
        self.slide_image = QPixmap(path)
        self.preview.setVisible(not self.slide_image.isNull())
        self.layout().activate()
        self._scale_preview()
        self.fit_text()

    def _scale_preview(self):
        if self.slide_image.isNull():
            self.preview.clear()
            return
        self.preview.setPixmap(self.slide_image.scaled(
            self.preview.contentsRect().size(), Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        ))

    def render(self, text, counter="", final=True):
        self.counter.setText(counter)
        self.body.setStyleSheet("color: #eff5fb;" if final else "color: #b7d1eb;")
        self.body.setText(text)
        self.fit_text()

    def fit_text(self):
        rect = self.body.contentsRect()
        font = QFont()
        font.setFamilies(["Microsoft YaHei UI", "Microsoft YaHei", "SimSun", "Segoe UI"])
        maximum = min(82 if self.captions else 56, max(24, self.height() // 13))
        for size in range(maximum, 11, -2):
            font.setPixelSize(size)
            bounds = QFontMetrics(font).boundingRect(
                rect, Qt.TextFlag.TextWordWrap.value, self.body.text()
            )
            if bounds.height() <= rect.height() and bounds.width() <= rect.width():
                break
        self.body.setFont(font)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._scale_preview()
        self.fit_text()

    def open_on(self, screen):
        self.hide()
        self.winId()
        self.windowHandle().setScreen(screen)
        self.setGeometry(screen.geometry())
        self.showFullScreen()


class Conference(QWidget):
    slide_result = Signal(int, int, str, bool)
    preview_result = Signal(int, int, str)
    preview_error = Signal(int)
    follow_result = Signal(int, object)
    message = Signal(int, str)
    outputs_opened = Signal()

    def __init__(self, worker, open_deck, choose_slide, operator_screen, hide_old_audience, audio_card):
        super().__init__()
        self.worker = worker
        self.choose_slide = choose_slide
        self.operator_screen = operator_screen
        self.hide_old_audience = hide_old_audience
        self.slide_stage = Stage("演示文稿")
        self.speech_stage = Stage("实时字幕", captions=True)
        for window in (self.slide_stage, self.speech_stage):
            QShortcut(QKeySequence("Esc"), window, activated=self.hide_outputs)
        QShortcut(QKeySequence(Qt.Key.Key_Left), self.slide_stage, activated=lambda: self.previous.click())
        QShortcut(QKeySequence(Qt.Key.Key_Right), self.slide_stage, activated=lambda: self.next.click())
        self.path = None
        self.deck = ()
        self.index = -1
        self.revision = 0
        self.generation = 0
        self.live = False
        self.speech_live = False
        self.closed = False
        self.prepared = {}
        self.slide_images = {}
        self.preview_stop = None
        self.preview_directory = None
        self.tracking = None
        self.follow_id = 0
        self.slide_result.connect(self._receive_slide)
        self.preview_result.connect(self._receive_preview)
        self.preview_error.connect(self._preview_failed)
        self.follow_result.connect(self._receive_follow)
        self.message.connect(self._message)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 14, 0, 0)
        layout.setSpacing(14)
        header = QHBoxLayout()
        header.addWidget(QLabel("Конференция", objectName="pageTitle"))
        header.addStretch()
        self.presentation_button = QPushButton("Только презентация")
        self.presentation_button.clicked.connect(lambda: self.open_outputs(presentation_only=True))
        header.addWidget(self.presentation_button)
        self.outputs_button = QPushButton("Открыть экраны")
        self.outputs_button.clicked.connect(self._toggle_outputs)
        header.addWidget(self.outputs_button)
        layout.addLayout(header)

        displays = QFrame(objectName="card")
        grid = QGridLayout(displays)
        grid.setContentsMargins(16, 13, 16, 13)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(4)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        self.slide_screen = QComboBox(objectName="screenSelect")
        self.speech_screen = QComboBox(objectName="screenSelect")
        self.slide_screen.setAccessibleName("Экран перевода презентации")
        self.speech_screen.setAccessibleName("Экран перевода речи")
        for combo in (self.slide_screen, self.speech_screen):
            combo.setPlaceholderText("Выберите дисплей")
            combo.currentIndexChanged.connect(
                lambda index, box=combo: box.setToolTip(box.itemData(index, Qt.ItemDataRole.ToolTipRole) or "")
            )
        grid.addWidget(QLabel("Перевод слайдов", objectName="sub"), 0, 0)
        grid.addWidget(QLabel("Субтитры", objectName="sub"), 0, 1)
        grid.addWidget(self.slide_screen, 1, 0)
        grid.addWidget(self.speech_screen, 1, 1)
        self.screen_state = QLabel("●  Экраны скрыты", objectName="indicator")
        grid.addWidget(self.screen_state, 1, 2)
        self.display_status = QLabel(objectName="sub")
        self.display_status.setWordWrap(True)
        self.display_status.setTextFormat(Qt.TextFormat.PlainText)
        self.display_status.hide()
        grid.addWidget(self.display_status, 2, 0, 1, 3)
        layout.addWidget(displays)

        cards = QHBoxLayout()
        cards.setSpacing(14)
        cards.addWidget(self._presentation_card(open_deck), 1)
        cards.addWidget(audio_card, 1)
        layout.addLayout(cards)
        self.follow_status = QLabel("Ручное переключение слайдов", objectName="sub")
        self.follow_status.setWordWrap(True)
        layout.addWidget(self.follow_status)
        layout.addStretch()
        self._navigation()
        self.slide_stage.render("等待演示开始")
        self.speech_stage.render("等待发言")
        app = QGuiApplication.instance()
        app.screenAdded.connect(self._monitors_changed)
        app.screenRemoved.connect(self._monitors_changed)
        self.refresh_monitors()

    def _presentation_card(self, open_deck):
        card = QFrame(objectName="card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 13, 16, 13)
        layout.setSpacing(8)
        layout.addWidget(QLabel("Презентация", objectName="cardTitle"))
        self.deck_label = QLabel("Выберите файл презентации")
        self.deck_label.setWordWrap(True)
        self.deck_label.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.deck_label)
        self.prep_status = QLabel(objectName="sub")
        self.prep_status.setWordWrap(True)
        self.prep_status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.prep_status)
        self.preview_status = QLabel(objectName="sub")
        self.preview_status.setWordWrap(True)
        self.preview_status.hide()
        layout.addWidget(self.preview_status)
        self.preview_button = QPushButton("Загрузить PNG слайдов")
        self.preview_button.clicked.connect(self._choose_previews)
        self.preview_button.hide()
        layout.addWidget(self.preview_button, alignment=Qt.AlignmentFlag.AlignLeft)
        deck_bar = QHBoxLayout()
        file_button = QPushButton("Открыть PPTX")
        file_button.clicked.connect(open_deck)
        deck_bar.addWidget(file_button)
        self.prepare = QPushButton("Подготовить перевод")
        self.prepare.setEnabled(False)
        self.prepare.clicked.connect(self.pretranslate)
        deck_bar.addWidget(self.prepare)
        deck_bar.addStretch()
        layout.addLayout(deck_bar)
        self.follow = QCheckBox("Следовать за PowerPoint")
        self.follow.setEnabled(False)
        self.follow.toggled.connect(self._toggle_follow)
        layout.addWidget(self.follow)
        layout.addStretch()
        nav = QHBoxLayout()
        self.previous = QPushButton("← Назад")
        self.previous.clicked.connect(lambda: self.choose_slide(self.index - 1))
        self.next = QPushButton("Далее →")
        self.next.clicked.connect(lambda: self.choose_slide(self.index + 1))
        self.counter = QLabel("—", objectName="slideCounter")
        self.counter.setAlignment(Qt.AlignmentFlag.AlignCenter)
        nav.addWidget(self.previous)
        nav.addWidget(self.counter, 1)
        nav.addWidget(self.next)
        layout.addLayout(nav)
        return card

    def refresh_monitors(self):
        screens = QGuiApplication.screens()
        operator = self.operator_screen()
        preferred = [screen for screen in screens if screen != operator]
        for position, combo in enumerate((self.slide_screen, self.speech_screen)):
            previous = combo.currentData()
            combo.clear()
            for index, screen in enumerate(screens, 1):
                size = screen.size()
                name = screen.model() or screen.name()
                combo.addItem(f"Дисплей {index}", screen)
                combo.setItemData(index - 1, f"{name} · {size.width()}×{size.height()}", Qt.ItemDataRole.ToolTipRole)
            selected = previous if previous in screens else (
                preferred[position] if position < len(preferred) else None)
            if selected is None and position == 0 and len(screens) == 1:
                selected = screens[0]
            combo.setCurrentIndex(combo.findData(selected) if selected else -1)

    def _monitors_changed(self, _screen):
        was_visible = self.slide_stage.isVisible() or self.speech_stage.isVisible()
        self.hide_outputs()
        self.refresh_monitors()
        if was_visible:
            self.display_message("Состав дисплеев изменился. Проверьте назначения и откройте экраны снова.")

    def _toggle_outputs(self):
        if self.live:
            self.hide_outputs()
        else:
            self.open_outputs()

    def display_message(self, message=""):
        self.display_status.setText(message)
        self.display_status.setVisible(bool(message))

    def _set_live(self, live, *, subtitles=False):
        self.live = live
        self.speech_live = subtitles
        button_text, state = "Открыть экраны", "Экраны скрыты"
        if subtitles:
            button_text, state = "Скрыть экраны", "Экраны открыты"
        elif live:
            button_text, state = "Скрыть экран", "Презентация открыта"
        self.outputs_button.setText(button_text)
        self.screen_state.setText(f"●  {state}")
        for control in (self.slide_screen, self.speech_screen, self.presentation_button):
            control.setEnabled(not live)
        self.display_message()

    def open_outputs(self, *, presentation_only=False):
        screens = QGuiApplication.screens()
        slides, speech = self.slide_screen.currentData(), self.speech_screen.currentData()
        selected = (slides,) if presentation_only else (slides, speech)
        if any(screen not in screens for screen in selected) or (not presentation_only and slides == speech):
            self.display_message("Выберите дисплей для перевода слайдов." if presentation_only else
                                 "Выберите два разных дисплея в режиме «Расширить».")
            return
        operator = self.operator_screen()
        if not presentation_only and operator in selected:
            self.display_message("Оставьте дисплей оператора свободным и выберите два дополнительных.")
            return
        self.hide_old_audience()
        on_operator_screen = slides == operator
        self.slide_stage.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, not on_operator_screen)
        self.slide_stage.open_on(slides)
        if on_operator_screen:
            self.slide_stage.activateWindow()
        if not presentation_only:
            self.speech_stage.open_on(speech)
        self._set_live(True, subtitles=not presentation_only)
        self.show_slide(self.index)
        if self.speech_live:
            self.outputs_opened.emit()

    def hide_outputs(self):
        self._set_live(False)
        self.slide_stage.hide()
        self.speech_stage.hide()

    def caption(self, text="", final=True):
        self.speech_stage.render(text or "等待发言", final=final)

    def load_deck(self, path, slides):
        self.follow.setChecked(False)
        self.revision += 1
        self.path, self.deck = path, tuple(slides)
        self.index = -1
        self.prepared.clear()
        self.slide_images.clear()
        self._load_previews(path if slides else None)
        self._navigation()
        self.prepare.setEnabled(bool(slides))
        self.follow.setEnabled(bool(slides))
        self.deck_label.setText(path.name if path else "Выберите файл презентации")
        self.prep_status.setText("Перевод не подготовлен" if slides else "")
        self.follow_status.setText("Ручное переключение слайдов")
        self.show_slide(0 if slides else -1)

    def _load_previews(self, path):
        if self.preview_stop is not None:
            self.preview_stop.set()
        self.preview_directory = None
        self.preview_status.setVisible(bool(path))
        self.preview_button.setVisible(bool(path))
        if not path:
            return
        self.preview_status.setText("Подготовка изображений слайдов…")
        self.preview_directory = directory = TemporaryDirectory(prefix="live-translate-slides-")
        self.preview_stop = stop = threading.Event()
        revision = self.revision

        def load():
            try:
                export_slides(path, Path(directory.name), stop,
                              lambda index, image: self.preview_result.emit(revision, index, image))
            except Exception:
                if not stop.is_set():
                    self.preview_error.emit(revision)

        threading.Thread(target=load, daemon=True).start()

    def _receive_preview(self, revision, index, image):
        if revision != self.revision or self.closed or self.preview_stop.is_set():
            return
        self.slide_images[index] = image
        if self.index == index:
            self.slide_stage.set_slide_image(image)
        if len(self.slide_images) == len(self.deck):
            self.preview_status.hide()
            self.preview_button.hide()

    def _preview_failed(self, revision):
        if revision == self.revision and not self.closed and not self.preview_stop.is_set():
            self.preview_status.setText("Не удалось подготовить изображения слайдов через PowerPoint.")

    def _choose_previews(self):
        folder = QFileDialog.getExistingDirectory(self, "Папка с PNG всех слайдов", str(self.path.parent))
        if not folder:
            return
        paths = {}
        count = 0
        try:
            for path in Path(folder).iterdir():
                number = re.search(r"(\d+)$", path.stem)
                if path.suffix.lower() == ".png" and number and path.is_file():
                    paths[int(number.group()) - 1] = str(path)
                    count += 1
        except OSError:
            self.preview_status.setText("Не удалось прочитать папку с изображениями.")
            return
        if count != len(self.deck) or paths.keys() != set(range(len(self.deck))):
            self.preview_status.setText("Выберите папку с пронумерованными PNG всех слайдов.")
            return
        self.preview_stop.set()
        self.preview_directory = None
        self.slide_images = paths
        self.preview_status.hide()
        self.preview_button.hide()
        self.slide_stage.set_slide_image(paths.get(self.index, ""))

    def pretranslate(self):
        if not self.deck:
            return
        revision = self.revision
        deck = self.deck
        self.prepare.setEnabled(False)
        self.prep_status.setText(f"Подготовлено слайдов: {len(self.prepared)} / {len(deck)}")

        def steps():
            for index, text in enumerate(deck):
                yield from self._slide_steps(revision, index, text, True)

        self.worker.submit(3, lambda: not self.closed and self.revision == revision,
                           steps(), lambda exc: self.message.emit(revision, str(exc)))

    def _slide_steps(self, stamp, index, text, prepare):
        blocks = []
        for block in text_blocks(text):
            def translate(model, _wait, source=block):
                blocks.append(model.translate(source, "zh"))
            yield translate
        yield lambda *_: self.slide_result.emit(stamp, index, "\n\n".join(blocks), prepare)

    def show_slide(self, index):
        self.index = index
        self.slide_stage.set_slide_image(self.slide_images.get(index, ""))
        self._navigation()
        self.generation += 1
        if not 0 <= index < len(self.deck):
            self.slide_stage.render("等待演示开始")
        elif index in self.prepared:
            self._render_slide(index, self.prepared[index])
        elif self.live:
            self.slide_stage.render("正在翻译…", self.counter.text())
            generation, revision = self.generation, self.revision
            self.worker.submit(2, lambda: not self.closed and generation == self.generation,
                               self._slide_steps(generation, index, self.deck[index], False),
                               lambda exc: self.message.emit(revision, str(exc)))

    def _render_slide(self, index, text):
        if index == self.index:
            self.slide_stage.render(text or "本页无可翻译的文本", self.counter.text())

    def _receive_slide(self, stamp, index, text, prepared):
        if prepared:
            if stamp != self.revision:
                return
            self.prepared[index] = text
            count, total = len(self.prepared), len(self.deck)
            ready = count == total
            status = "Перевод подготовлен" if ready else "Подготовлено слайдов"
            self.prep_status.setText(f"{status} · {count} / {total}")
            self.prepare.setEnabled(ready)
        elif stamp != self.generation:
            return
        else:
            self.prepared[index] = text
        self._render_slide(index, text)

    def _navigation(self):
        follow = self.follow.isChecked()
        self.previous.setEnabled(self.index > 0 and not follow)
        self.next.setEnabled(0 <= self.index < len(self.deck) - 1 and not follow)
        self.counter.setText(f"{self.index + 1:02d} / {len(self.deck):02d}" if self.index >= 0 else "—")

    def _toggle_follow(self, enabled):
        self.follow_id += 1
        self._navigation()
        if not enabled:
            if self.tracking:
                self.tracking.set()
                self.tracking = None
            self.follow_status.setText("Ручное переключение слайдов")
            return
        self.follow_status.setText("Ожидание показа выбранного файла в PowerPoint…")
        self.tracking = stop = threading.Event()
        follow_id, path = self.follow_id, self.path

        def track():
            try:
                follow(path, stop, lambda index: self.follow_result.emit(follow_id, index))
            except Exception:
                self.follow_result.emit(follow_id, -1)

        threading.Thread(target=track, daemon=True).start()

    def _receive_follow(self, follow_id, index):
        if follow_id != self.follow_id:
            return
        if index == -1:
            self.follow.setChecked(False)
            self.follow_status.setText("Связь с PowerPoint недоступна. Переключайте слайды вручную.")
        elif index is None:
            self.follow_status.setText("Ожидание показа выбранного файла в PowerPoint…")
        elif 0 <= index < len(self.deck):
            self.follow_status.setText("Слайды синхронизированы с PowerPoint")
            self.choose_slide(index)

    def _message(self, revision, message):
        if revision == self.revision:
            self.prepare.setEnabled(bool(self.deck))
            self.prep_status.setText(message)

    def shutdown(self):
        self.closed = True
        if self.preview_stop is not None:
            self.preview_stop.set()
        self.preview_directory = None
        self.follow.setChecked(False)
        self.hide_outputs()
