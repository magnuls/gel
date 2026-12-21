import AppKit
import objc
import Quartz
from PyQt6.QtCore import QPoint, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QGuiApplication, QPainter, QPainterPath, QPen, QTransform
from PyQt6.QtWidgets import QHBoxLayout, QMenu, QPushButton, QVBoxLayout, QWidget

from . import theme
from .looks import filter_names

OVER = {"Desktop": "Only the desktop", "Everything": "Everything", "Some apps": "Some apps"}
SHAPES = ["Wide", "Square", "Circle"]
SMALLEST, LARGEST = 120, 900


def level_key(widget, front):
    if widget["over"] == "Everything":
        return Quartz.kCGStatusWindowLevelKey
    if widget["over"] == "Some apps" and front in widget["apps"]:
        return Quartz.kCGFloatingWindowLevelKey
    return Quartz.kCGDesktopIconWindowLevelKey


def measure(widget, width=None):
    buttons = widget["buttons"]
    width = max(320 if buttons else SMALLEST, min(LARGEST, int(width or widget["width"])))
    edge = 12 if buttons else 0
    across = width - 2 * edge
    tall = across * 9 // 16 if widget["shape"] == "Wide" else across
    return width, tall + (96 if buttons else 0), QRectF(edge, edge, across, tall)


def stay_inactive(widget):
    window = objc.objc_object(c_void_p=int(widget.winId())).window()
    window.setStyleMask_(window.styleMask() | AppKit.NSWindowStyleMaskNonactivatingPanel)
    if window.respondsToSelector_("_setPreventsActivation:"):
        window._setPreventsActivation_(True)
    return window


def pop_up(menu, spot):
    for each in (menu, *menu.findChildren(QMenu)):
        stay_inactive(each)
    menu.exec(spot)


class DesktopWidget(QWidget):
    def __init__(self, studio):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.studio, self.store = studio, studio.store
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setWindowTitle("Gel widget")
        self.setMouseTracking(True)
        self.image, self.held, self.pull, self.wide, self.count = None, None, None, None, 0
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
        self.store.changed.connect(self.follow)
        workspace = AppKit.NSWorkspace.sharedWorkspace()
        self.front = ""
        self.switched(workspace.frontmostApplication())
        self.watcher = workspace.notificationCenter().addObserverForName_object_queue_usingBlock_(
            AppKit.NSWorkspaceDidActivateApplicationNotification, None, AppKit.NSOperationQueue.mainQueue(),
            lambda note: self.switched(note.userInfo()[AppKit.NSWorkspaceApplicationKey]),
        )
        self.refresh()

    def place(self):
        saved = self.store.data["widget"]
        area = QGuiApplication.primaryScreen().availableGeometry()
        spot = QPoint(area.right() - self.width() - 24, area.top() + 24)
        if saved["x"] is not None:
            wanted = QPoint(saved["x"], saved["y"])
            if QGuiApplication.screenAt(wanted + self.rect().center()):
                spot = wanted
        self.move(spot)
        self.show()
        self.settle()

    def settle(self):
        if not self.isVisible():
            return
        widget = self.store.data["widget"]
        key = level_key(widget, self.front)
        desktop = key == Quartz.kCGDesktopIconWindowLevelKey
        window = stay_inactive(self)
        window.setLevel_(Quartz.CGWindowLevelForKey(key) + desktop)
        window.setCollectionBehavior_(1 | 64 | (16 if desktop else 256))
        window.setHidesOnDeactivate_(False)
        window.setHasShadow_(False)
        window.setSharingType_(AppKit.NSWindowSharingNone if widget["private"] else AppKit.NSWindowSharingReadOnly)
        if not desktop:
            window.orderFrontRegardless()

    def switched(self, app):
        if app is None or app.processIdentifier() == AppKit.NSProcessInfo.processInfo().processIdentifier():
            return
        self.front = str(app.bundleIdentifier() or "")
        self.settle()

    def follow(self, path):
        self.refresh()
        if path.startswith("widget."):
            self.settle()

    def pick_app(self, bundle, name, on):
        apps = {k: v for k, v in self.store.data["widget"]["apps"].items() if k != bundle}
        self.store.set("widget.apps", {**apps, bundle: name} if on else apps)
        self.store.set("widget.over", "Some apps")

    def contextMenuEvent(self, event):
        widget = self.store.data["widget"]
        menu = QMenu(self)

        def tick(into, text, on, call):
            action = into.addAction(text)
            action.setCheckable(True)
            action.setChecked(on)
            action.triggered.connect(call)

        tick(menu, "Show me", self.watch.isChecked(), self.toggle_watch)
        tick(menu, "Show buttons", widget["buttons"], lambda on: self.store.set("widget.buttons", on))
        tick(menu, "Hide from screen capture", widget["private"], lambda on: self.store.set("widget.private", on))
        tick(menu, "Black border", widget["border"], lambda on: self.store.set("widget.border", on))
        shapes = menu.addMenu("Shape")
        for shape in SHAPES:
            tick(shapes, shape, widget["shape"] == shape, lambda _, s=shape: self.store.set("widget.shape", s))
        over = menu.addMenu("Show over")
        for mode, text in OVER.items():
            tick(over, text, widget["over"] == mode, lambda _, m=mode: self.store.set("widget.over", m))
        running = {
            str(a.bundleIdentifier()): str(a.localizedName())
            for a in AppKit.NSWorkspace.sharedWorkspace().runningApplications()
            if a.activationPolicy() == 0 and a.bundleIdentifier()
            and a.processIdentifier() != AppKit.NSProcessInfo.processInfo().processIdentifier()
        }
        apps = menu.addMenu("Choose apps")
        for bundle, name in sorted({**widget["apps"], **running}.items(), key=lambda pair: pair[1].lower()):
            tick(apps, name, bundle in widget["apps"], lambda on, b=bundle, n=name: self.pick_app(b, n, on))
        menu.addSeparator()
        menu.addAction("Open Gel", self.studio.show_window.emit)
        pop_up(menu, event.globalPos())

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
        buttons = self.store.data["widget"]["buttons"]
        for button in (self.scene, self.filter, self.watch, self.record, self.pause, self.open):
            button.setVisible(buttons)
        width, height, _ = measure(self.store.data["widget"], self.wide)
        if (width, height) != (self.width(), self.height()):
            self.setFixedSize(width, height)
            if self.isVisible() and self.pull is None:
                area = self.screen().availableGeometry()
                self.move(
                    max(area.left(), min(self.x(), area.right() - width)),
                    max(area.top(), min(self.y(), area.bottom() - height)),
                )
        if not self.studio.engine.wants - {"window"}:
            self.image = None
        self.scene.setText(self.fontMetrics().elidedText(self.store.scene["name"], Qt.TextElideMode.ElideRight, 100))
        name = self.store.data["look"]["filter"]
        self.filter.setText("No filter" if name == "None" else name)
        self.record.setChecked(bool(self.studio.recording or self.studio.counting))
        self.record.setText(self.studio.elapsed() or "Record")
        self.pause.setChecked(self.studio.engine.paused)
        self.watch.setChecked("widget" in self.studio.engine.wants)
        self.update()

    def scene_menu(self):
        menu = QMenu(self)
        for i, scene in enumerate(self.store.data["scenes"]):
            menu.addAction(scene["name"], lambda i=i: self.studio.pick_scene(i))
        pop_up(menu, self.scene.mapToGlobal(QPoint(0, self.scene.height())))

    def filter_menu(self):
        menu = QMenu(self)
        for name in filter_names(self.store.data["luts"]):
            menu.addAction(name, lambda n=name: self.store.set("look.filter", n))
        pop_up(menu, self.filter.mapToGlobal(QPoint(0, self.filter.height())))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setPen(Qt.PenStyle.NoPen)
        widget = self.store.data["widget"]
        buttons = widget["buttons"]
        view = measure(widget, self.wide)[2]
        if buttons:
            p.setBrush(QColor(theme.colors["CARD"]))
            p.drawRoundedRect(QRectF(self.rect()), 18, 18)
        line = max(3, view.width() / 50) if widget["border"] else 0
        inner = view.adjusted(line / 2, line / 2, -line / 2, -line / 2)
        outline = QPainterPath()
        if widget["shape"] == "Circle":
            outline.addEllipse(inner)
        else:
            outline.addRoundedRect(inner, 8 if buttons else 18, 8 if buttons else 18)
        p.fillPath(outline, QColor(theme.colors["WELL"]))
        p.setPen(QColor(theme.colors["INK"]))
        if self.image:
            across, down = view.width() / self.image.width(), view.height() / self.image.height()
            scale = min(across, down) if widget["shape"] == "Wide" else max(across, down)
            w, h = self.image.width() * scale, self.image.height() * scale
            spot = QRectF(view.center().x() - w / 2, view.center().y() - h / 2, w, h)
            brush = QBrush(self.image)
            brush.setTransform(QTransform.fromTranslate(spot.x(), spot.y()).scale(scale, scale))
            shown = outline
            if not spot.adjusted(-1, -1, 1, 1).contains(view):
                box = QPainterPath()
                box.addRect(spot)
                shown = outline.intersected(box)
            p.fillPath(shown, brush)
        else:
            text = "Camera is off" if buttons else "Camera is off\nRight-click, then Show me"
            p.drawText(view.adjusted(12, 12, -12, -12), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, text)
        if line:
            p.strokePath(outline, QPen(QColor("black"), line))
        if self.count:
            font = p.font()
            font.setPixelSize(72)
            font.setBold(True)
            p.setFont(font)
            p.setPen(QColor("white"))
            p.drawText(view, Qt.AlignmentFlag.AlignCenter, str(self.count))

    def corner(self, spot):
        widget = self.store.data["widget"]
        inset = self.width() * 0.146 if widget["shape"] == "Circle" and not widget["buttons"] else 0
        right, down = spot.x() > self.width() / 2, spot.y() > self.height() / 2
        x = self.width() - inset if right else inset
        y = self.height() - inset if down else inset
        if abs(spot.x() - x) + abs(spot.y() - y) < min(44, self.width() / 4):
            return right, down
        return None

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        spot = event.globalPosition().toPoint()
        corner = self.corner(event.position())
        if corner:
            right, down = corner
            fixed = self.pos() + QPoint(0 if right else self.width(), 0 if down else self.height())
            self.pull = spot, self.width(), fixed, right, down
        else:
            self.held = spot - self.pos()

    def mouseMoveEvent(self, event):
        spot = event.globalPosition().toPoint()
        if self.pull:
            start, width, fixed, right, down = self.pull
            slope = 9 / 16 if self.store.data["widget"]["shape"] == "Wide" else 1
            across = (spot.x() - start.x()) * (1 if right else -1)
            along = (spot.y() - start.y()) * (1 if down else -1)
            self.wide = measure(self.store.data["widget"], width + (across + along * slope) / (1 + slope * slope))[0]
            self.refresh()
            self.move(fixed - QPoint(0 if right else self.width(), 0 if down else self.height()))
        elif self.held is not None:
            self.move(spot - self.held)
        else:
            corner = self.corner(event.position())
            if corner is None:
                self.setCursor(Qt.CursorShape.ArrowCursor)
            else:
                self.setCursor(Qt.CursorShape.SizeFDiagCursor if corner[0] == corner[1] else Qt.CursorShape.SizeBDiagCursor)

    def mouseReleaseEvent(self, event):
        if self.wide:
            self.store.set("widget.width", self.wide)
        if self.pull or self.held is not None:
            self.store.set("widget.x", self.x())
            self.store.set("widget.y", self.y())
        self.pull = self.held = self.wide = None
