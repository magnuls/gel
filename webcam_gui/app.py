import sys
import traceback
from pathlib import Path

import AVFoundation
import numpy as np
from PyQt6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer, qCritical
from PyQt6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtMultimedia import QMediaDevices
from PyQt6.QtWidgets import (
    QApplication, QButtonGroup, QComboBox, QFileDialog, QHBoxLayout, QLabel,
    QLineEdit, QMainWindow, QMenu, QPushButton, QScrollArea, QSpinBox, QStackedWidget, QSystemTrayIcon, QVBoxLayout,
    QWidget,
)

from . import looks, theme
from .camera_preview import cameras
from .desktop_widget import DesktopWidget
from .panels import Backdrop, FormDialog, Framing, Picture, Recordings, Scenes, Share, Sound, clear
from .pipeline import fill, render
from .remote import HotKeys, Remote, command_line, send
from .scene import rect
from .store import Store, new_track
from .studio import Studio
from .theme import Swatch


class Preview(QWidget):
    def __init__(self, studio, scenes):
        super().__init__()
        self.studio, self.store, self.scenes = studio, studio.store, scenes
        self.image, self.count, self.drag, self.guides = None, 0, None, []
        self.note = "Starting the camera"
        self.setMinimumSize(480, 270)
        self.setMouseTracking(True)
        studio.engine.preview.connect(self.show_frame)
        studio.count.connect(self.show_count)
        scenes.selected_changed.connect(lambda _: self.update())

    def show_frame(self, image):
        self.image = image
        if self.isVisible():
            self.update()

    def show_count(self, n):
        self.count = n
        self.update()

    def view(self):
        p = self.store.profile
        scale = min(self.width() / p["width"], self.height() / p["height"])
        w, h = p["width"] * scale, p["height"] * scale
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        view = self.view()
        p.fillRect(view, QColor(theme.colors["WELL"]))
        if self.image:
            p.drawImage(view, self.image)
        else:
            p.drawText(view, Qt.AlignmentFlag.AlignCenter, self.note)
        layer = self.scenes.layer()
        if layer and self.scenes.isVisible():
            area = rect(layer, view.width(), view.height()).translated(view.topLeft())
            p.setPen(QPen(QColor("white"), 3))
            p.drawRect(area)
            p.setPen(QPen(QColor("black"), 1))
            p.drawRect(area)
            p.setBrush(QColor("white"))
            p.drawRect(QRectF(area.right() - 6, area.bottom() - 6, 12, 12))
            for axis, at in self.guides:
                p.setPen(QPen(QColor("white"), 1))
                if axis == "x":
                    p.drawLine(QPointF(view.x() + at * view.width(), view.top()), QPointF(view.x() + at * view.width(), view.bottom()))
                else:
                    p.drawLine(QPointF(view.left(), view.y() + at * view.height()), QPointF(view.right(), view.y() + at * view.height()))
        if self.count:
            font = p.font()
            font.setPixelSize(int(view.height() / 2.5))
            font.setBold(True)
            p.setFont(font)
            p.setPen(QColor("white"))
            p.drawText(view, Qt.AlignmentFlag.AlignCenter, str(self.count))
        if self.studio.recording or self.studio.live:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(theme.colors["TALLY"]), 4))
            p.drawRect(view.adjusted(2, 2, -2, -2))

    def part(self, event):
        view, at = self.view(), event.position()
        return (at.x() - view.x()) / view.width(), (at.y() - view.y()) / view.height()

    def mousePressEvent(self, event):
        x, y = self.part(event)
        if self.scenes.isVisible():
            view, layer = self.view(), self.scenes.layer()
            if layer:
                corner = rect(layer, view.width(), view.height()).translated(view.topLeft()).bottomRight()
                if (event.position() - corner).manhattanLength() < 18:
                    self.drag = ("size", x, y, {layer["id"]: (layer["w"], layer["h"])})
                    return
            hit = [l for l in self.store.scene["layers"] if not l["hidden"] and abs(x - l["x"]) < l["w"] / 2 and abs(y - l["y"]) < l["h"] / 2]
            self.scenes.select(hit[-1]["id"] if hit else None)
            if hit:
                group = hit[-1]["group"]
                moving = [l for l in self.store.scene["layers"] if l is hit[-1] or (group and l["group"] == group)]
                self.drag = ("move", x, y, {l["id"]: (l["x"], l["y"]) for l in moving})
                return
        framing = self.store.scene["framing"]
        self.drag = ("pan", x, y, (framing["x"], framing["y"]))

    def mouseMoveEvent(self, event):
        if not self.drag or not event.buttons():
            return
        kind, x0, y0, start = self.drag
        x, y = self.part(event)
        dx, dy = x - x0, y - y0
        scene = self.store.scene
        if kind == "pan":
            zoom = scene["framing"]["zoom"] / 100
            if zoom > 1:
                self.store.set("scene.framing.x", int(max(-100, min(100, start[0] - dx * 200 / zoom))))
                self.store.set("scene.framing.y", int(max(-100, min(100, start[1] - dy * 200 / zoom))))
            return
        self.guides = []
        if kind == "move":
            main = self.scenes.layer()
            if not main or main["id"] not in start:
                self.drag = None
                return
            ox, oy = start[main["id"]]
            for axis, origin, size in (("x", ox, main["w"]), ("y", oy, main["h"])):
                delta = dx if axis == "x" else dy
                for line, spot in ((0.5, 0.5), (0, size / 2), (1, 1 - size / 2)):
                    if abs(origin + delta - spot) < 0.012:
                        delta = spot - origin
                        self.guides.append((axis, line))
                        break
                if axis == "x":
                    dx = delta
                else:
                    dy = delta
        self.store.remember("scene." + kind)
        for layer in scene["layers"]:
            if layer["id"] in start:
                a, b = start[layer["id"]]
                if kind == "move":
                    layer["x"], layer["y"] = a + dx, b + dy
                else:
                    layer["w"], layer["h"] = max(0.02, a + dx * 2), max(0.02, b + dy * 2)
        self.store.touch("scene.layers")

    def mouseReleaseEvent(self, event):
        if self.drag and self.drag[0] == "size":
            self.scenes.build_editor()
        self.drag, self.guides = None, []
        self.update()

    def wheelEvent(self, event):
        zoom = self.store.get("scene.framing.zoom") + event.angleDelta().y() // 8
        self.store.set("scene.framing.zoom", max(100, min(400, zoom)))


class MainWindow(QMainWindow):
    def __init__(self, studio):
        super().__init__()
        self.studio, self.store = studio, studio.store
        self.setWindowTitle("Gel")
        self.setAcceptDrops(True)
        root = QWidget(objectName="root")
        self.setCentralWidget(root)
        columns = QHBoxLayout(root)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(0)

        pages = [Picture(studio), Backdrop(studio), Framing(studio), Scenes(studio), Sound(studio), Share(studio), Recordings(studio)]
        self.preview = Preview(studio, pages[3])
        left = QVBoxLayout()
        left.setContentsMargins(20, 16, 20, 16)
        left.setSpacing(12)
        columns.addLayout(left, 1)

        top = QHBoxLayout()
        self.camera = QComboBox()
        self.camera.setAccessibleName("Camera")
        self.camera.setMinimumWidth(190)
        self.profile = QComboBox()
        self.profile.setAccessibleName("Size and frame rate")
        self.profile.setMinimumWidth(160)
        top.addWidget(self.camera)
        top.addWidget(self.profile)
        top.addStretch()
        self.rate = QLabel(objectName="hint")
        top.addWidget(self.rate)
        left.addLayout(top)
        left.addWidget(self.preview, 1)

        self.scene_row = QHBoxLayout()
        self.scene_row.setSpacing(6)
        left.addLayout(self.scene_row)

        self.filters = QPushButton()
        self.filters.clicked.connect(lambda: self.store.set("filters_open", not self.store.data["filters_open"]))
        left.addWidget(self.filters, 0, Qt.AlignmentFlag.AlignLeft)
        self.strip = QScrollArea(objectName="scroll")
        self.strip.setWidgetResizable(True)
        self.strip.setFixedHeight(144)
        self.strip.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        holder = QWidget(objectName="page")
        self.swatch_row = QHBoxLayout(holder)
        self.swatch_row.setContentsMargins(0, 0, 0, 0)
        self.swatch_row.setSpacing(4)
        self.strip.setWidget(holder)
        left.addWidget(self.strip)
        self.swatches, self.still_in = {}, 3

        bar = QHBoxLayout()
        self.record = QPushButton("Record", objectName="record")
        self.pause = QPushButton("Pause")
        self.virtual = QPushButton("Use in other apps")
        self.live = QPushButton("Go live", objectName="live")
        self.message = QLabel(objectName="hint", wordWrap=True)
        for button, call in (
            (self.record, studio.toggle_record), (self.pause, studio.toggle_pause),
            (self.virtual, studio.toggle_virtual), (self.live, studio.toggle_live),
        ):
            button.setCheckable(True)
            button.clicked.connect(lambda _, c=call: c())
            bar.addWidget(button)
        self.virtual.setToolTip("Choose OBS Virtual Camera in Zoom, Meet, FaceTime and others")
        bar.addWidget(self.message, 1)
        left.addLayout(bar)

        rail = QVBoxLayout()
        rail.setContentsMargins(0, 16, 0, 0)
        rail.setSpacing(0)
        self.stack = QStackedWidget(objectName="inspector")
        self.stack.setFixedWidth(372)
        group = QButtonGroup(self)
        for i, page in enumerate(pages):
            scroll = QScrollArea(objectName="scroll")
            scroll.setWidget(page)
            scroll.setWidgetResizable(True)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.viewport().setAutoFillBackground(False)
            self.stack.addWidget(scroll)
            button = QPushButton(type(page).__name__.replace("Scenes", "Scene"), objectName="rail")
            button.setCheckable(True)
            button.setChecked(i == 0)
            button.clicked.connect(lambda _, n=i: (self.stack.setCurrentIndex(n), self.preview.update()))
            group.addButton(button, i)
            rail.addWidget(button)
        rail.addStretch()
        self.rail = group
        columns.addLayout(rail)
        columns.addWidget(self.stack)

        self.camera.activated.connect(lambda _: self.store.set("camera", self.camera.currentText()))
        self.profile.activated.connect(self.pick_profile)
        self.store.changed.connect(self.refresh)
        studio.state.connect(self.refresh_state)
        studio.message.connect(self.say)
        self.timer = QTimer(self, interval=700)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        self.refresh("")
        self.refresh_state()

    def say(self, text):
        self.message.setText(text)
        if not self.preview.image and text:
            self.preview.note = text
            self.preview.update()

    def tick(self):
        if not self.isVisible():
            return
        self.rate.setText(f"{self.studio.engine.rate:.0f} fps")
        names = cameras()
        chosen = self.store.data["camera"]
        if chosen not in names:
            names.insert(0, chosen)
        if [self.camera.itemText(i) for i in range(self.camera.count())] != names:
            self.camera.clear()
            self.camera.addItems(names)
        self.camera.setCurrentText(chosen)
        capture = self.studio.engine.captures.get(chosen)
        frame = capture.latest if capture else None
        if not self.store.data["filters_open"] or not self.still_in or frame is None:
            return
        self.still_in -= 1
        if not self.still_in:
            base = render(fill(frame, 72, 96), 72, 96)[..., 2::-1].astype(np.float32) / 255
            for name, swatch in self.swatches.items():
                picture = np.clip(looks.resolve(name, self.store.data["luts"])(base), 0, 1)
                swatch.show_image(np.ascontiguousarray(picture * 255, np.uint8))

    def pick_profile(self):
        if self.profile.currentIndex() < len(self.store.data["profiles"]):
            self.store.set("profile", self.profile.currentText())
            return
        if self.profile.currentText() == "Delete this size":
            if len(self.store.data["profiles"]) > 1:
                self.store.data["profiles"].remove(self.store.profile)
                self.store.data["profile"] = self.store.data["profiles"][0]["name"]
        else:
            name, w, h, fps = QLineEdit("My size"), QSpinBox(), QSpinBox(), QSpinBox()
            for box, high, start in ((w, 3840, 1920), (h, 3840, 1080), (fps, 60, 30)):
                box.setRange(5 if box is fps else 240, high)
                box.setValue(start)
            if FormDialog(self, "Add size", (("Name", name), ("Width", w), ("Height", h), ("Frames a second", fps))).exec():
                taken = [p["name"] for p in self.store.data["profiles"]]
                title = name.text().strip() or "My size"
                while title in taken:
                    title += " 2"
                self.store.data["profiles"].append({"name": title, "width": w.value() // 2 * 2, "height": h.value() // 2 * 2, "fps": fps.value()})
                self.store.data["profile"] = title
        self.store.touch("profiles")

    def refresh(self, path):
        data = self.store.data
        if path in ("", "profile", "profiles"):
            self.profile.clear()
            self.profile.addItems([p["name"] for p in data["profiles"]])
            self.profile.insertSeparator(self.profile.count())
            self.profile.addItems(["Add a size", "Delete this size"])
            self.profile.setCurrentText(self.store.profile["name"])
        if path in ("", "scene", "scenes", "scene.name"):
            clear(self.scene_row)
            for i, scene in enumerate(data["scenes"]):
                button = QPushButton(scene["name"], objectName="scene")
                button.setCheckable(True)
                button.setChecked(i == data["scene"])
                button.clicked.connect(lambda _, n=i: (self.studio.pick_scene(n), self.refresh("scene")))
                self.scene_row.addWidget(button)
            self.scene_row.addStretch()
        if path in ("", "luts"):
            clear(self.swatch_row)
            self.swatches = {}
            for name, lut in zip(looks.filter_names(data["luts"]), [None] * len(looks.FILTERS) + data["luts"]):
                swatch = Swatch(name)
                if lut:
                    remove = QAction("Remove", swatch)
                    remove.triggered.connect(lambda _, p=lut: self.remove_lut(p))
                    swatch.addAction(remove)
                    swatch.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
                swatch.clicked.connect(lambda _, n=name: self.store.set("look.filter", n) or self.mark())
                self.swatches[name] = swatch
                self.swatch_row.addWidget(swatch)
            add = QPushButton("Add LUT")
            add.clicked.connect(self.add_lut)
            self.swatch_row.addWidget(add)
            self.swatch_row.addStretch()
        if path in ("", "filters_open"):
            self.strip.setVisible(data["filters_open"])
            self.filters.setText("Hide filters" if data["filters_open"] else "Show filters")
        if path == "camera":
            self.still_in = 3
        elif path in ("luts", "filters_open"):
            self.still_in = 1
            self.tick()
        self.mark()

    def mark(self):
        for name, swatch in self.swatches.items():
            swatch.setChecked(name == self.store.data["look"]["filter"])

    def refresh_state(self):
        s = self.studio
        self.record.setChecked(bool(s.recording or s.counting))
        self.record.setText(f"Stop  {s.elapsed()}" if s.recording else "Cancel" if s.counting else "Record")
        self.pause.setChecked(s.engine.paused)
        self.pause.setText("Resume" if s.engine.paused else "Pause")
        self.virtual.setChecked(s.virtual)
        self.live.setChecked(bool(s.live))
        self.live.setText("End stream" if s.live else "Go live")

    def add_lut(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Add LUT", "", "LUTs (*.cube *.3dl *.lut)")
        self.load_luts(paths)

    def load_luts(self, paths):
        for path in paths:
            try:
                looks.load_lut(path)
            except (ValueError, OSError) as e:
                self.say(f"Could not add that LUT. {e}")
                continue
            luts, name = self.store.data["luts"], Path(path).stem
            looks.forget(path)
            luts[:] = [p for p in luts if p != path and (Path(p).stem != name or Path(p).exists())] + [path]
            self.store.touch("luts")

    def remove_lut(self, path):
        self.store.data["luts"].remove(path)
        looks.forget(path)
        if self.store.data["look"]["filter"] == Path(path).stem:
            self.store.set("look.filter", "None")
        self.store.touch("luts")

    def dragEnterEvent(self, event):
        if any(u.toLocalFile().lower().endswith((".cube", ".3dl", ".lut")) for u in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.load_luts([u.toLocalFile() for u in event.mimeData().urls()])

    def showEvent(self, event):
        self.studio.engine.want("window", True)

    def hideEvent(self, event):
        self.studio.engine.want("window", False)


class Reopen(QObject):
    def __init__(self, window, widget):
        super().__init__()
        self.window, self.widget = window, widget

    def eventFilter(self, target, event):
        if (
            event.type() == QEvent.Type.ApplicationActivate
            and not self.window.isVisible() and not self.widget.underMouse()
        ):
            QTimer.singleShot(0, self.window.show)
        return False


ASK, ALLOWED = 0, 3


def permission(kind):
    return AVFoundation.AVCaptureDevice.authorizationStatusForMediaType_(kind)


def tray_icon():
    image = QPixmap(44, 44)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("black"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(4, 11, 26, 22, 5, 5)
    p.drawPolygon([QPointF(32, 20), QPointF(41, 13), QPointF(41, 31), QPointF(32, 24)])
    p.end()
    icon = QIcon(image)
    icon.setIsMask(True)
    return icon


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "ctl":
        return command_line(sys.argv[2:])
    app = QApplication(sys.argv)
    app.setApplicationName("Gel")
    app.setStyle("Fusion")
    app.setQuitOnLastWindowClosed(False)
    if send(["show"]) is not None:
        return 0
    store = Store()
    if not store.path.exists():
        name = QMediaDevices.defaultAudioInput().description()
        if name:
            store.data["audio"]["tracks"].append(new_track("microphone", name))
            store.touch("audio")
    theme.use(app, store.data["light"])
    studio = Studio(store)

    def caught(kind, error, trace):
        qCritical("".join(traceback.format_exception(kind, error, trace)).encode())
        studio.message.emit(f"Something went wrong, but the app is still running. {kind.__name__}: {error}")

    sys.excepthook = caught
    window = MainWindow(studio)
    window.resize(1240, 860)
    widget = DesktopWidget(studio)

    def reveal():
        window.show()
        window.raise_()
        window.activateWindow()

    def follow(path):
        if path == "light":
            theme.use(app, store.data["light"])
        elif path == "widget.shown":
            widget.place() if store.data["widget"]["shown"] else widget.hide()

    studio.show_window.connect(reveal)
    store.changed.connect(follow)
    studio.remote = Remote(studio.command)
    keys = HotKeys([(15, studio.toggle_record), (35, studio.toggle_pause), (9, studio.toggle_virtual), (13, reveal)])
    if keys.failed:
        studio.message.emit("Another app already uses some of the keyboard shortcuts.")

    tray = QSystemTrayIcon(tray_icon())
    menu = QMenu()
    for text, call in (
        ("Open Gel", reveal), ("Record or stop", studio.toggle_record), ("Pause or resume", studio.toggle_pause),
        ("Use in other apps", studio.toggle_virtual),
        ("Show or hide the widget", lambda: store.set("widget.shown", not store.data["widget"]["shown"])), ("Quit", app.quit),
    ):
        menu.addAction(text, call)
    tray.setContextMenu(menu)
    tray.show()
    app.aboutToQuit.connect(studio.shutdown)
    reopen = Reopen(window, widget)
    app.installEventFilter(reopen)

    def ask(kind):
        if permission(kind) == ASK:
            AVFoundation.AVCaptureDevice.requestAccessForMediaType_completionHandler_(kind, lambda granted: None)

    def wait_for_camera():
        now = permission(AVFoundation.AVMediaTypeVideo)
        if now == ASK:
            studio.message.emit("Allow camera access in the box macOS is showing.")
            return
        if now == ALLOWED:
            waiting.stop()
            studio.message.emit("")
            studio.sources.sync()
            studio.engine.start()
            ask(AVFoundation.AVMediaTypeAudio)
        else:
            studio.message.emit("Camera access is off. Turn on Gel in System Settings, Privacy & Security, Camera.")

    waiting = QTimer(interval=500)
    waiting.timeout.connect(wait_for_camera)

    if store.data["widget"]["shown"]:
        widget.place()
    if "--quiet" not in sys.argv:
        reveal()
    ask(AVFoundation.AVMediaTypeVideo)
    waiting.start()
    return app.exec()
