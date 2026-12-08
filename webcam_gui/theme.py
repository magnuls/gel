from pathlib import Path

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QAbstractButton, QSlider, QWidget

DARK = {
    "CARD": "#2b2b2b", "RAISED": "#363636", "WELL": "#1d1d1d", "LINE": "#6a6a6a", "FIELD": "#242424",
    "HOVER": "#474747", "INK": "#ededed", "SOFT": "#b8b8b8", "PAPER": "#1a1a1a", "HANDLE": "#4a4a4a",
    "OFF": "#8a8a8a", "TALLY": "#d0212e",
}
LIGHT = {
    "CARD": "#b9b9b9", "RAISED": "#cdcdcd", "WELL": "#a3a3a3", "LINE": "#8c8c8c", "FIELD": "#dedede",
    "HOVER": "#d9d9d9", "INK": "#1a1a1a", "SOFT": "#434343", "PAPER": "#ffffff", "HANDLE": "#f2f2f2",
    "OFF": "#6f6f6f", "TALLY": "#b3121d",
}
colors = dict(DARK)
ARROW = Path(__file__).with_name("arrow.svg").as_posix()

STYLE = """
* {{ font-family: "Avenir Next"; font-size: 13px; color: {INK}; }}
QMainWindow, QDialog, #root {{ background: {CARD}; }}
QScrollArea, #page, #scroll {{ background: transparent; border: none; }}
#inspector {{ background: {RAISED}; }}
QLabel#title {{ font-size: 19px; font-weight: 600; }}
QLabel#section {{ font-size: 14px; font-weight: 600; padding-top: 10px; }}
QLabel#hint {{ color: {SOFT}; font-size: 12px; }}
QLabel#value {{ color: {SOFT}; }}
QPushButton {{ background: {CARD}; border: 1px solid {LINE}; border-radius: 6px; padding: 6px 12px; }}
QPushButton:hover {{ background: {HOVER}; }}
QPushButton:pressed, QPushButton:checked {{ background: {INK}; border-color: {INK}; color: {PAPER}; }}
QPushButton:focus, QComboBox:focus, QLineEdit:focus, QPlainTextEdit:focus, QListWidget:focus {{ border: 2px solid {INK}; }}
QPushButton:disabled {{ color: {OFF}; border-color: {LINE}; }}
QPushButton#record {{ font-weight: 600; padding: 8px 18px; }}
QPushButton#record:checked, QPushButton#live:checked {{ background: {TALLY}; border-color: {TALLY}; color: #ffffff; }}
QPushButton#rail {{ background: transparent; border: none; border-radius: 0; text-align: left; padding: 9px 14px; font-weight: 500; }}
QPushButton#rail:hover {{ background: {CARD}; }}
QPushButton#rail:checked {{ background: {RAISED}; color: {INK}; font-weight: 700; }}
QPushButton#rail:focus {{ border: 2px solid {INK}; }}
QPushButton#scene {{ border-radius: 14px; padding: 5px 14px; }}
QComboBox, QLineEdit, QPlainTextEdit, QSpinBox {{ background: {FIELD}; border: 1px solid {LINE}; border-radius: 5px; padding: 5px 8px; selection-background-color: {INK}; selection-color: {PAPER}; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox::down-arrow {{ image: url("{ARROW}"); width: 12px; height: 12px; }}
QComboBox QAbstractItemView, QMenu {{ background: {FIELD}; color: {INK}; selection-background-color: {INK}; selection-color: {PAPER}; }}
QMenu::item {{ padding: 5px 18px; }}
QMenu::item:selected {{ background: {INK}; color: {PAPER}; }}
QListWidget {{ background: {FIELD}; border: 1px solid {LINE}; border-radius: 5px; }}
QListWidget::item {{ padding: 6px; }}
QListWidget::item:selected {{ background: {INK}; color: {PAPER}; }}
QCheckBox {{ spacing: 8px; padding: 3px 0; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {SOFT}; border-radius: 4px; background: {FIELD}; }}
QCheckBox::indicator:checked {{ background: {INK}; border: 4px solid {FIELD}; width: 10px; height: 10px; }}
QCheckBox:focus {{ text-decoration: underline; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: {LINE}; border-radius: 5px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 8px; }}
QScrollBar::handle:horizontal {{ background: {LINE}; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QToolTip {{ background: {INK}; color: {PAPER}; border: none; padding: 4px; }}
"""


def use(app, light):
    colors.update(LIGHT if light else DARK)
    app.styleHints().setColorScheme(Qt.ColorScheme.Light if light else Qt.ColorScheme.Dark)
    app.setStyleSheet(STYLE.format(ARROW=ARROW, **colors))


TRACKS = {
    "exposure": ("#2b2b2b", "#f4f4f4"), "brightness": ("#2b2b2b", "#f4f4f4"),
    "gain": ("#2b2b2b", "#f4f4f4"), "exposure-time-abs": ("#2b2b2b", "#f4f4f4"),
    "gamma": ("#2b2b2b", "#f4f4f4"), "backlight-compensation": ("#2b2b2b", "#f4f4f4"),
    "highlights": ("#8c8c8c", "#ffffff"), "shadows": ("#161616", "#8c8c8c"),
    "contrast": ("#9c9c9c", "#7c7c7c", "#1a1a1a"),
    "warmth": ("#4d82c4", "#d8d8d8", "#e39a2d"), "white-balance-temp": ("#e39a2d", "#d8d8d8", "#4d82c4"),
    "tint": ("#4f9f57", "#d8d8d8", "#bb58a6"),
    "saturation": ("#8a8a8a", "#a8797b", "#cf3f45"), "vibrance": ("#8a8a8a", "#7393a8", "#2e93d1"),
    "hue": ("#d14b4b", "#c9b03a", "#4fa556", "#3f9fb5", "#5560c4", "#b44fae", "#d14b4b"),
    "spotlight": ("#6d6d6d", "#fff3cf"),
}


class GelSlider(QSlider):
    def __init__(self, name="", parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.colors = TRACKS.get(name)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumHeight(24)

    def sizeHint(self):
        return QSize(150, 24)

    def wheelEvent(self, event):
        event.ignore()

    def spot(self):
        span = max(1, self.maximum() - self.minimum())
        return 8 + (self.value() - self.minimum()) / span * (self.width() - 16)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setOpacity(1 if self.isEnabled() else 0.35)
        mid = self.height() / 2
        track = QRectF(8, mid - 4, self.width() - 16, 8)
        x = self.spot()
        p.setPen(Qt.PenStyle.NoPen)
        if self.colors:
            fill = QLinearGradient(track.topLeft(), track.topRight())
            for i, color in enumerate(self.colors):
                fill.setColorAt(i / (len(self.colors) - 1), QColor(color))
            p.setBrush(fill)
            p.setPen(QPen(QColor(colors["LINE"]), 0.8))
            p.drawRoundedRect(track, 4, 4)
        else:
            p.setBrush(QColor(colors["WELL"]))
            p.drawRoundedRect(track, 4, 4)
            zero = max(self.minimum(), min(0, self.maximum()))
            span = max(1, self.maximum() - self.minimum())
            start = 8 + (zero - self.minimum()) / span * (self.width() - 16)
            p.setBrush(QColor(colors["SOFT"]))
            p.drawRect(QRectF(min(start, x), mid - 4, abs(x - start), 8))
        p.setBrush(QColor(colors["HANDLE"]))
        p.setPen(QPen(QColor(colors["INK"]), 3 if self.hasFocus() else 1.5))
        p.drawRoundedRect(QRectF(x - 5, mid - 10, 10, 20), 3, 3)

    def _to_value(self, x):
        part = min(1, max(0, (x - 8) / max(1, self.width() - 16)))
        return round(self.minimum() + part * (self.maximum() - self.minimum()))

    def mousePressEvent(self, event):
        self.setSliderDown(True)
        self.setValue(self._to_value(event.position().x()))

    def mouseMoveEvent(self, event):
        if self.isSliderDown():
            self.setValue(self._to_value(event.position().x()))

    def mouseReleaseEvent(self, event):
        self.setSliderDown(False)


class Swatch(QAbstractButton):
    def __init__(self, name, parent=None):
        super().__init__(parent)
        self.name, self.image = name, None
        self.setCheckable(True)
        self.setToolTip(name)
        self.setAccessibleName(f"{name} filter")
        self.setFixedSize(76, 128)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def show_image(self, rgb):
        h, w, _ = rgb.shape
        self.image = QImage(rgb.data, w, h, w * 3, QImage.Format.Format_RGB888).copy()
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        lift = 0 if self.isChecked() else 10
        gel = QRectF(2, 2 + lift, 72, 96)
        shape = QPainterPath()
        shape.addRoundedRect(gel, 3, 3)
        hole = QPainterPath()
        hole.addEllipse(QPointF(gel.center().x(), gel.top() + 9), 3.5, 3.5)
        shape -= hole
        p.save()
        p.setClipPath(shape)
        if self.image:
            p.drawImage(gel, self.image)
        else:
            p.fillRect(gel, QColor(colors["WELL"]))
        p.restore()
        focused = self.hasFocus() or self.isChecked()
        p.setPen(QPen(QColor(colors["INK"]), 2.5 if focused else 0.8))
        p.drawPath(shape)
        font = p.font()
        font.setPixelSize(11)
        font.setBold(self.isChecked())
        p.setFont(font)
        p.setPen(QColor(colors["INK"]))
        text = p.fontMetrics().elidedText(self.name, Qt.TextElideMode.ElideRight, 74)
        p.drawText(QRectF(0, 108, 76, 18), Qt.AlignmentFlag.AlignCenter, text)


class Meter(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.level = 0.0
        self.setFixedHeight(8)

    def show_level(self, level):
        self.level = level
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(colors["WELL"]))
        color = colors["TALLY"] if self.level > 0.95 else colors["INK"]
        p.fillRect(0, 0, int(min(1, self.level ** 0.5) * self.width()), self.height(), QColor(color))
