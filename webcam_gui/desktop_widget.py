import objc
import Quartz
from PyQt6.QtCore import QPoint, QRectF, Qt
from PyQt6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath
from PyQt6.QtWidgets import QHBoxLayout, QMenu, QPushButton, QVBoxLayout, QWidget

from . import theme
from .looks import FILTERS


class DesktopWidget(QWidget):
    def __init__(self, studio):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.studio, self.store = studio, studio.store
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setWindowTitle("Webcam Control widget")
        self.setFixedSize(320, 262)
        self.image, self.grab, self.count = None, None, 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.addStretch()
        self.scene = QPushButton()
        self.filter = QPushButton()
        self.watch = QPushButton("Show me")
        self.record = QPushButton("Record", objectName="record")
        self.pause = QPushButton("Pause")
        self.open = QPushButton("Open")
        for button in (self.watch, self.record, self.pause):
            button.setCheckable(True)
        self.watch.setToolTip("Turn the camera on for this widget")
        first, second = QHBoxLayout(), QHBoxLayout()
        for button in (self.scene, self.filter):
            first.addWidget(button, 1)
        for button in (self.watch, self.record, self.pause, self.open):
            button.setStyleSheet("padding: 5px 7px;")
            second.addWidget(button, 1)
        layout.addLayout(first)
        layout.addLayout(second)
        self.scene.clicked.connect(self.scene_menu)
        self.filter.clicked.connect(self.filter_menu)
        self.watch.clicked.connect(self.toggle_watch)
        self.record.clicked.connect(studio.toggle_record)
        self.pause.clicked.connect(studio.toggle_pause)
        self.open.clicked.connect(studio.show_window)
        studio.engine.preview.connect(self.show_frame)
        studio.state.connect(self.refresh)
        studio.count.connect(self.show_count)
        self.store.changed.connect(lambda path: self.refresh())
        self.refresh()

    def place(self):
        saved = self.store.data["widget"]
        area = QGuiApplication.primaryScreen().availableGeometry()
        spot = QPoint(area.right() - 344, area.top() + 24)
        if saved["x"] is not None:
            wanted = QPoint(saved["x"], saved["y"])
            if QGuiApplication.screenAt(wanted + QPoint(160, 100)):
                spot = wanted
        self.move(spot)
        self.show()
        window = objc.objc_object(c_void_p=int(self.winId())).window()
        window.setLevel_(Quartz.CGWindowLevelForKey(Quartz.kCGDesktopIconWindowLevelKey) + 1)
        window.setCollectionBehavior_(1 | 16 | 64)
        window.setHidesOnDeactivate_(False)

    def toggle_watch(self, on):
        self.studio.engine.want("widget", on)
        if not on:
            self.image = None
        self.refresh()

    def show_count(self, n):
        self.count = n
        self.update()

    def show_frame(self, image):
        if self.isVisible() and self.studio.engine.wants - {"window"}:
            self.image = image
            self.update()

    def refresh(self):
        if not self.studio.engine.wants - {"window"}:
            self.image = None
        self.scene.setText(self.fontMetrics().elidedText(self.store.scene["name"], Qt.TextElideMode.ElideRight, 100))
        self.filter.setText("Filter: " + self.store.data["look"]["filter"] if self.store.data["look"]["filter"] == "None" else self.store.data["look"]["filter"])
        self.record.setChecked(bool(self.studio.recording or self.studio.counting))
        self.record.setText(self.studio.elapsed() or "Record")
        self.pause.setChecked(self.studio.engine.paused)
        self.watch.setChecked("widget" in self.studio.engine.wants)
        self.update()

    def scene_menu(self):
        menu = QMenu(self)
        for i, scene in enumerate(self.store.data["scenes"]):
            menu.addAction(scene["name"], lambda i=i: self.studio.pick_scene(i))
        menu.exec(self.scene.mapToGlobal(QPoint(0, self.scene.height())))

    def filter_menu(self):
        from pathlib import Path
        menu = QMenu(self)
        for name in [*FILTERS, *(Path(p).stem for p in self.store.data["luts"])]:
            menu.addAction(name, lambda n=name: self.store.set("look.filter", n))
        menu.exec(self.filter.mapToGlobal(QPoint(0, self.filter.height())))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.CARD))
        p.drawRoundedRect(QRectF(self.rect()), 18, 18)
        view = QRectF(12, 12, 296, 166)
        clip = QPainterPath()
        clip.addRoundedRect(view, 8, 8)
        p.setClipPath(clip)
        p.fillRect(view, QColor(theme.WELL))
        p.setPen(QColor(theme.INK))
        if self.image:
            scale = min(view.width() / self.image.width(), view.height() / self.image.height())
            w, h = self.image.width() * scale, self.image.height() * scale
            p.drawImage(QRectF(view.center().x() - w / 2, view.center().y() - h / 2, w, h), self.image)
        else:
            p.drawText(view, Qt.AlignmentFlag.AlignCenter, "Camera is off")
        if self.count:
            font = p.font()
            font.setPixelSize(72)
            font.setBold(True)
            p.setFont(font)
            p.setPen(QColor("white"))
            p.drawText(view, Qt.AlignmentFlag.AlignCenter, str(self.count))

    def mousePressEvent(self, event):
        self.grab = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event):
        if self.grab is not None:
            self.move(event.globalPosition().toPoint() - self.grab)

    def mouseReleaseEvent(self, event):
        if self.grab is not None:
            self.store.set("widget.x", self.x())
            self.store.set("widget.y", self.y())
        self.grab = None
