import copy
import subprocess
import threading
from pathlib import Path

import cv2
from PyQt6.QtCore import QProcess, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtMultimedia import QMediaDevices, QWindowCapture
from PyQt6.QtWidgets import (
    QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from .camera_preview import cameras
from .control_panel import ControlPanel
from .desktop_widget import OVER, SHAPES
from .outputs import trim
from .scene import arrange, import_obs
from .store import LOOK, new_layer, new_scene, new_track
from .studio import AGENT
from .theme import GelSlider, Meter
from .uvc_controls import UvcCamera, UvcError, find_vendor_product

IMAGES = "Images (*.png *.jpg *.jpeg *.gif *.webp *.heic *.tiff)"


def clear(layout):
    while item := layout.takeAt(0):
        if item.widget():
            item.widget().blockSignals(True)
            item.widget().hide()
            item.widget().deleteLater()
        elif item.layout():
            clear(item.layout())


class FormDialog(QDialog):
    def __init__(self, parent, title, rows):
        super().__init__(parent)
        self.setWindowTitle(title)
        form = QFormLayout(self)
        for label, widget in rows:
            form.addRow(label, widget)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        box.button(QDialogButtonBox.StandardButton.Ok).setText(title)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        form.addRow(box)


class Page(QWidget):
    def __init__(self, studio, title):
        super().__init__(objectName="page")
        self.studio, self.store = studio, studio.store
        self.bound = []
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(18, 16, 18, 18)
        self.box.setSpacing(7)
        self.box.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.box.addWidget(QLabel(title, objectName="title"))
        self.store.changed.connect(self.refresh)

    def section(self, text, box=None):
        label = QLabel(text, objectName="section")
        label.setIndent(0)
        (self.box if box is None else box).addWidget(label)

    def hint(self, text, box=None):
        label = QLabel(text, objectName="hint", wordWrap=True)
        (self.box if box is None else box).addWidget(label)
        return label

    def refresh(self, path=""):
        for load in self.bound:
            load()

    def slider(self, label, path, low, high, default=0, unit="", box=None):
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        name = QLabel(label)
        name.setFixedWidth(92)
        bar = GelSlider(path.split(".")[-1])
        bar.setRange(low, high)
        bar.setAccessibleName(label)
        value = QPushButton(objectName="value")
        value.setFlat(True)
        value.setFixedWidth(48)
        value.setStyleSheet("background: transparent; border: none; padding: 0; text-align: right;")
        value.setToolTip("Click to reset")
        value.setAccessibleName(f"Reset {label}")
        value.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        def load():
            try:
                now = int(self.store.get(path))
            except (KeyError, IndexError):
                return
            bar.blockSignals(True)
            bar.setValue(now)
            bar.blockSignals(False)
            value.setText(f"{now}{unit}")
            bar.update()

        bar.valueChanged.connect(lambda v: self.store.set(path, v))
        value.clicked.connect(lambda: self.store.set(path, default))
        for item in (name, bar, value):
            line.addWidget(item, 1 if item is bar else 0)
        (self.box if box is None else box).addWidget(row)
        self.bound.append(load)
        load()
        return row

    def check(self, label, path, box=None):
        item = QCheckBox(label)

        def load():
            item.blockSignals(True)
            item.setChecked(bool(self.store.get(path)))
            item.blockSignals(False)

        item.toggled.connect(lambda v: self.store.set(path, v))
        (self.box if box is None else box).addWidget(item)
        self.bound.append(load)
        load()
        return item

    def choice(self, label, path, options, box=None, names=None):
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        name = QLabel(label)
        name.setFixedWidth(92)
        combo = QComboBox()
        for option, shown in zip(options, names or options):
            combo.addItem(shown, option)
        combo.setAccessibleName(label)

        def load():
            combo.blockSignals(True)
            combo.setCurrentIndex(max(0, combo.findData(self.store.get(path))))
            combo.blockSignals(False)

        combo.currentIndexChanged.connect(lambda _: self.store.set(path, combo.currentData()))
        line.addWidget(name)
        line.addWidget(combo, 1)
        (self.box if box is None else box).addWidget(row)
        self.bound.append(load)
        load()
        return row

    def buttons(self, *pairs, box=None):
        line = QHBoxLayout()
        made = []
        for text, call in pairs:
            button = QPushButton(text)
            button.clicked.connect(lambda _, c=call: c())
            line.addWidget(button)
            made.append(button)
        line.addStretch()
        (self.box if box is None else box).addLayout(line)
        return made

    def ask_color(self, now):
        color = QColorDialog.getColor(QColor(now or "#808080"), self, options=QColorDialog.ColorDialogOption.ShowAlphaChannel)
        return color.name(QColor.NameFormat.HexArgb) if color.isValid() else ""

    def pick_color(self, path):
        color = self.ask_color(self.store.get(path))
        if color:
            self.store.set(path, color)


class Picture(Page):
    def __init__(self, studio):
        super().__init__(studio, "Picture")
        for label, key in (
            ("Exposure", "exposure"), ("Contrast", "contrast"), ("Highlights", "highlights"), ("Shadows", "shadows"),
            ("Warmth", "warmth"), ("Tint", "tint"), ("Saturation", "saturation"), ("Vibrance", "vibrance"),
        ):
            self.slider(label, "look." + key, -100, 100)
        self.slider("Sharpness", "look.sharpness", 0, 100)
        self.check("Brighten dim rooms", "look.lowlight")
        self.section("You")
        self.slider("Spotlight", "look.spotlight", 0, 100)
        self.slider("Soften skin", "look.retouch", 0, 100)
        self.slider("Filter", "look.strength", 0, 100, 100, "%")
        self.section("Saved looks")
        self.looks = QComboBox()
        self.box.addWidget(self.looks)
        self.looks.activated.connect(self.use_look)
        self.buttons(("Save look", self.save_look), ("Delete look", self.delete_look), ("Reset", self.reset))
        self.section("On the camera")
        self.hint("These change the webcam itself, so every app sees them.")
        self.hardware = QVBoxLayout()
        self.box.addLayout(self.hardware)
        self.camera = None
        self.refresh()

    def refresh(self, path=""):
        super().refresh(path)
        if not hasattr(self, "hardware"):
            return
        if path in ("", "looks"):
            self.looks.clear()
            self.looks.addItems(self.store.data["looks"] or ["No saved looks yet"])
        if self.camera != self.store.data["camera"]:
            self.camera = self.store.data["camera"]
            clear(self.hardware)
            try:
                found = find_vendor_product(self.camera)
                if found:
                    self.hardware.addWidget(ControlPanel(UvcCamera(found), self.studio.message.emit))
                else:
                    self.hint("This camera has no controls of its own.", self.hardware)
            except (UvcError, OSError, subprocess.TimeoutExpired) as e:
                self.hint(str(e), self.hardware)

    def use_look(self):
        look = self.store.data["looks"].get(self.looks.currentText())
        if look:
            self.store.data["look"] = {**LOOK, **look}
            self.store.touch("look")

    def save_look(self):
        name, ok = QInputDialog.getText(self, "Save look", "Name")
        if ok and name.strip():
            self.store.data["looks"][name.strip()] = dict(self.store.data["look"])
            self.store.touch("looks")
            self.looks.setCurrentText(name.strip())

    def delete_look(self):
        if self.store.data["looks"].pop(self.looks.currentText(), None) is not None:
            self.store.touch("looks")

    def reset(self):
        self.store.data["look"] = dict(LOOK)
        self.store.touch("look")


class Backdrop(Page):
    def __init__(self, studio):
        super().__init__(studio, "Backdrop")
        self.hint("What shows behind you in this scene.")
        self.choice("Style", "scene.backdrop.mode", ["As is", "Lens blur", "Privacy blur", "Replace", "Green screen"])
        self.amount = self.slider("Blur", "scene.backdrop.amount", 0, 100, 50, "%")
        self.source = QWidget()
        inner = QVBoxLayout(self.source)
        inner.setContentsMargins(0, 0, 0, 0)
        self.file = self.hint("", inner)
        self.buttons(("Choose image", self.choose), ("Choose color", self.color), box=inner)
        self.box.addWidget(self.source)
        self.key = QWidget()
        inner = QVBoxLayout(self.key)
        inner.setContentsMargins(0, 0, 0, 0)
        self.section("Screen color", inner)
        self.slider("Hue", "scene.backdrop.hue", 0, 359, 120, "°", inner)
        self.slider("Similarity", "scene.backdrop.similarity", 0, 100, 35, "", inner)
        self.slider("Min color", "scene.backdrop.min_saturation", 0, 100, 25, "", inner)
        self.slider("Min light", "scene.backdrop.min_brightness", 0, 100, 15, "", inner)
        self.box.addWidget(self.key)
        self.refresh()

    def refresh(self, path=""):
        super().refresh(path)
        if hasattr(self, "key"):
            backdrop = self.store.get("scene.backdrop")
            self.amount.setVisible("blur" in backdrop["mode"])
            self.source.setVisible(backdrop["mode"] in ("Replace", "Green screen"))
            self.key.setVisible(backdrop["mode"] == "Green screen")
            self.file.setText(Path(backdrop["image"]).name if backdrop["image"] else f"Solid color {backdrop['color']}")

    def choose(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose image", "", IMAGES)
        if path:
            self.store.set("scene.backdrop.image", path)

    def color(self):
        self.pick_color("scene.backdrop.color")
        self.store.set("scene.backdrop.image", "")


class Framing(Page):
    def __init__(self, studio):
        super().__init__(studio, "Framing")
        self.choice("Keep me in", "scene.framing.auto", ["Off", "Follow", "Follow and zoom"])
        self.slider("Zoom", "scene.framing.zoom", 100, 400, 100, "%")
        self.slider("Left, right", "scene.framing.x", -100, 100)
        self.slider("Up, down", "scene.framing.y", -100, 100)
        self.hint("You can also scroll on the picture to zoom, then drag to move.")
        self.check("Mirror", "scene.framing.mirror")
        self.check("Steady a shaky picture", "scene.framing.stabilize")
        self.buttons(("Turn 90°", lambda: self.store.set("scene.framing.rotate", (self.store.get("scene.framing.rotate") + 90) % 360)))
        self.section("Reactions")
        self.check("Show an emoji for hand signs", "gestures")
        self.hint("Thumbs up, peace, open hand, pointing up, or horns.")


class Scenes(Page):
    selected_changed = pyqtSignal(object)
    KINDS = (
        ("Text", "text"), ("Image or GIF", "image"), ("Video", "video"), ("Color or gradient", "color"),
        ("Screen", "screen"), ("Window", "window"), ("Camera", "camera"), ("Web page", "web"),
    )

    def __init__(self, studio):
        super().__init__(studio, "Scene")
        self.selected, self.index = None, None
        self.name = QLineEdit()
        self.name.setAccessibleName("Scene name")
        self.name.editingFinished.connect(lambda: self.store.set("scene.name", self.name.text().strip() or "Scene"))
        self.box.addWidget(self.name)
        self.choice("Start from", "scene.base", ["camera", "color"], names=["My camera", "A plain color"])
        self.plain = self.buttons(("Choose color", lambda: self.pick_color("scene.color")))[0]
        self.choice("Transition", "transition", ["Fade", "Slide", "Cut"])
        self.buttons(("New", self.add_scene), ("Duplicate", self.copy_scene), ("Delete", self.delete_scene))
        self.buttons(("Undo", lambda: self.store.step(True)), ("Redo", lambda: self.store.step(False)), ("Import from OBS", self.obs))
        self.section("Layers")
        self.list = QListWidget()
        self.list.setFixedHeight(150)
        self.list.setDragDropMode(QListWidget.DragDropMode.InternalMove)
        self.list.setAccessibleName("Layers, front first")
        self.list.model().rowsMoved.connect(self.reorder)
        self.list.currentItemChanged.connect(lambda now, _: self.select(now.data(256) if now else None))
        self.box.addWidget(self.list)
        self.add = QPushButton("Add layer")
        menu = QMenu(self.add)
        for label, kind in self.KINDS:
            menu.addAction(label, lambda k=kind: self.add_layer(k))
        self.add.setMenu(menu)
        self.box.addWidget(self.add)
        self.editor = QVBoxLayout()
        self.box.addLayout(self.editor)
        self.base_bound = len(self.bound)
        self.refresh()

    def layer(self):
        return next((l for l in self.store.scene["layers"] if l["id"] == self.selected), None)

    def position(self):
        return next((i for i, l in enumerate(self.store.scene["layers"]) if l["id"] == self.selected), None)

    def edit(self, key, value):
        layer = self.layer()
        if layer and layer[key] != value:
            self.store.remember(f"{layer['id']}.{key}")
            layer[key] = value
            self.store.touch("scene.layers")

    def refresh(self, path=""):
        if path and not path.startswith(("scene", "transition")):
            return
        if self.selected and not self.layer():
            self.select(None)
        elif path in ("scene", "scenes") or self.position() != self.index:
            self.build_editor()
        super().refresh(path)
        self.plain.setVisible(self.store.scene["base"] == "color")
        if not self.name.hasFocus():
            self.name.setText(self.store.scene["name"])
        layers = self.store.scene["layers"]
        shown = [(self.list.item(i).data(256), self.list.item(i).text()) for i in range(self.list.count())]
        wanted = [(l["id"], l["name"] + ("  (hidden)" if l["hidden"] else "")) for l in reversed(layers)]
        if shown != wanted:
            self.list.blockSignals(True)
            self.list.clear()
            for key, text in wanted:
                item = QListWidgetItem(text)
                item.setData(256, key)
                self.list.addItem(item)
                if key == self.selected:
                    self.list.setCurrentItem(item)
            self.list.blockSignals(False)

    def reorder(self):
        order = [self.list.item(i).data(256) for i in range(self.list.count())][::-1]
        self.store.remember("scene.order")
        self.store.scene["layers"].sort(key=lambda l: order.index(l["id"]))
        self.store.touch("scene.layers")

    def select(self, key):
        focus = self.focusWidget()
        if focus and self.layer():
            focus.clearFocus()
        self.selected = key
        for i in range(self.list.count()):
            if self.list.item(i).data(256) == key:
                self.list.blockSignals(True)
                self.list.setCurrentRow(i)
                self.list.blockSignals(False)
        self.build_editor()
        self.selected_changed.emit(key)

    def build_editor(self):
        clear(self.editor)
        del self.bound[self.base_bound:]
        layer, index = self.layer(), self.position()
        self.index = index
        if not layer:
            return
        kind = layer["kind"]
        self.section("Edit " + layer["name"], self.editor)
        name = QLineEdit(layer["name"])
        name.setAccessibleName("Layer name")
        name.editingFinished.connect(lambda: self.edit("name", name.text().strip() or kind))
        self.editor.addWidget(name)
        if kind == "text":
            text = QPlainTextEdit(layer["text"])
            text.setFixedHeight(64)
            text.setAccessibleName("Text")
            text.textChanged.connect(lambda: self.edit("text", text.toPlainText()))
            self.editor.addWidget(text)
            self.hint("{time}, {date}, {scene} and {camera} fill themselves in.", self.editor)
        if kind in ("text", "color"):
            pairs = [("Color", lambda: self.color("color"))]
            if kind == "color":
                pairs += [("Fade to", lambda: self.color("color2")), ("No fade", lambda: self.edit("color2", ""))]
            self.buttons(*pairs, box=self.editor)
        if kind in ("image", "video"):
            self.hint(Path(layer["path"]).name or "No file chosen", self.editor)
            self.buttons(("Choose file", self.choose_file), box=self.editor)
        if kind == "web":
            url = QLineEdit(layer["path"])
            url.setPlaceholderText("Web address")
            url.editingFinished.connect(lambda: self.edit("path", url.text().strip()))
            self.editor.addWidget(url)
        if kind in ("camera", "window"):
            combo = QComboBox()
            names = cameras() if kind == "camera" else [w.description() for w in QWindowCapture.capturableWindows() if w.description()]
            combo.addItem("Main camera" if kind == "camera" else "Choose a window", "")
            for item in names:
                combo.addItem(item[:48], item)
            combo.setCurrentIndex(max(0, combo.findData(layer["path"])))
            combo.activated.connect(lambda _: self.edit("path", combo.currentData()))
            self.editor.addWidget(combo)
        for label, key in (("Width", "w"), ("Height", "h")):
            self.percent(label, layer, key)
        self.slider("Opacity", f"scene.layers.{index}.opacity", 0, 100, 100, "%", self.editor)
        self.choice("Shape", f"scene.layers.{index}.shape", ["Square", "Rounded", "Circle"], self.editor)
        others = [l for l in self.store.scene["layers"] if l is not layer]
        mask = QComboBox()
        mask.addItem("No mask", "")
        for other in others:
            mask.addItem("Masked by " + other["name"], other["id"])
        mask.setCurrentIndex(max(0, mask.findData(layer["mask"])))
        mask.activated.connect(lambda _: self.edit("mask", mask.currentData()))
        self.editor.addWidget(mask)
        self.check("Behind me", f"scene.layers.{index}.behind", self.editor)
        self.check("Hidden", f"scene.layers.{index}.hidden", self.editor)
        group = QLineEdit(layer["group"])
        group.setPlaceholderText("Group name, to move layers together")
        group.editingFinished.connect(lambda: self.edit("group", group.text().strip()))
        self.editor.addWidget(group)
        self.buttons(("Stack in a row", lambda: self.stack(True)), ("In a column", lambda: self.stack(False)), box=self.editor)
        self.buttons(("Center", self.center), ("Fill", self.fill), ("Delete layer", self.delete_layer), box=self.editor)

    def percent(self, label, layer, key):
        row = QHBoxLayout()
        name = QLabel(label)
        name.setFixedWidth(92)
        bar = GelSlider()
        bar.setRange(2, 200)
        bar.setAccessibleName(label)
        bar.setValue(round(layer[key] * 100))
        bar.valueChanged.connect(lambda v: self.edit(key, v / 100))
        row.addWidget(name)
        row.addWidget(bar, 1)
        self.editor.addLayout(row)

    def color(self, key):
        color = self.ask_color(self.layer()[key])
        if color:
            self.edit(key, color)

    def center(self):
        self.edit("x", 0.5)
        self.edit("y", 0.5)

    def fill(self):
        for key, value in (("x", 0.5), ("y", 0.5), ("w", 1.0), ("h", 1.0)):
            self.edit(key, value)
        self.build_editor()

    def stack(self, across):
        layer = self.layer()
        self.store.remember("scene.stack")
        if arrange(self.store.scene["layers"], layer["group"], across):
            self.store.touch("scene.layers")
        else:
            self.studio.message.emit("Give two or more layers the same group name first.")

    def choose_file(self):
        kind = self.layer()["kind"]
        path, _ = QFileDialog.getOpenFileName(self, "Choose file", "", IMAGES if kind == "image" else "Videos (*.mp4 *.mov *.m4v *.mkv *.webm)")
        if path:
            self.edit("path", path)
            self.build_editor()

    def add_layer(self, kind):
        extra = {
            "text": {"text": "Text"}, "color": {"color": "#3c6e8f"}, "screen": {"w": 1.0, "h": 1.0},
            "window": {"w": 0.7, "h": 0.7}, "camera": {"x": 0.85, "y": 0.8, "w": 0.24, "h": 0.32, "shape": "Rounded"},
            "web": {"h": 0.4}, "image": {"h": 0.4}, "video": {"h": 0.4},
        }[kind]
        layer = new_layer(kind, **extra)
        self.store.remember("scene.add")
        self.store.scene["layers"].append(layer)
        self.store.touch("scene.layers")
        self.select(layer["id"])
        if kind in ("image", "video"):
            self.choose_file()

    def delete_layer(self):
        self.store.remember("scene.delete")
        self.store.scene["layers"].remove(self.layer())
        self.select(None)
        self.store.touch("scene.layers")

    def append(self, scenes):
        self.store.remember("scene.new")
        self.store.data["scenes"].extend(scenes)
        self.store.data["scene"] = len(self.store.data["scenes"]) - 1
        self.select(None)
        self.store.touch("scene")

    def add_scene(self):
        self.append([new_scene("New scene")])

    def copy_scene(self):
        scene = copy.deepcopy(self.store.scene)
        scene["name"] += " copy"
        self.append([scene])

    def delete_scene(self):
        if len(self.store.data["scenes"]) == 1:
            self.studio.message.emit("Keep at least one scene.")
            return
        self.store.remember("scene.remove")
        self.store.data["scenes"].remove(self.store.scene)
        self.store.data["scene"] = max(0, self.store.data["scene"] - 1)
        self.select(None)
        self.store.touch("scene")

    def obs(self):
        start = str(Path.home() / "Library/Application Support/obs-studio/basic/scenes")
        path, _ = QFileDialog.getOpenFileName(self, "Import from OBS", start, "OBS scenes (*.json)")
        if not path:
            return
        try:
            scenes, skipped = import_obs(path)
        except (ValueError, KeyError, OSError) as e:
            self.studio.message.emit(f"Could not import. {e}")
            return
        if scenes:
            self.append(scenes)
        self.studio.message.emit(f"Imported {len(scenes)} scenes." + " Web pages and screens start hidden." + (f" Skipped: {', '.join(skipped)}." if skipped else ""))


class Sound(Page):
    def __init__(self, studio):
        super().__init__(studio, "Sound")
        self.add = QPushButton("Add sound")
        self.menu = QMenu(self.add)
        self.menu.aboutToShow.connect(self.fill_menu)
        self.add.setMenu(self.menu)
        self.box.addWidget(self.add)
        self.rows = QVBoxLayout()
        self.box.addLayout(self.rows)
        self.section("Everything together")
        self.total = Meter()
        self.box.addWidget(self.total)
        for i, name in enumerate(("Low", "Low mid", "High mid", "High")):
            self.slider(name, f"audio.eq.{i}", -12, 12, 0, " dB")
        self.check("Stop loud peaks", "audio.limiter")
        self.section("Send the mix to")
        self.output = QComboBox()
        self.output.activated.connect(lambda _: self.store.set("audio.monitor", self.output.currentData()))
        self.box.addWidget(self.output)
        self.hint("Pick headphones to listen, or a loopback device such as BlackHole to use this mix as a microphone in other apps.")
        self.meters, self.shape = [], None
        self.timer = QTimer(self, interval=60)
        self.timer.timeout.connect(self.measure)
        self.timer.start()
        self.refresh()

    def fill_menu(self):
        self.menu.clear()
        for device in QMediaDevices.audioInputs():
            self.menu.addAction(device.description(), lambda n=device.description(): self.append("microphone", n))
        self.menu.addSeparator()
        self.menu.addAction("Everything on this Mac", lambda: self.append("system", "Everything on this Mac"))
        from AppKit import NSWorkspace
        names = sorted(str(a.localizedName()) for a in NSWorkspace.sharedWorkspace().runningApplications() if a.activationPolicy() == 0)
        one = self.menu.addMenu("One app")
        for name in names:
            one.addAction(name, lambda n=name: self.append("app", n))

    def append(self, kind, name):
        tracks = self.store.data["audio"]["tracks"]
        if any((t["kind"], t["name"]) == (kind, name) for t in tracks):
            return
        tracks.append(new_track(kind, name))
        self.store.touch("audio.tracks")

    def remove(self, index):
        del self.store.data["audio"]["tracks"][index]
        self.store.touch("audio.tracks")

    def refresh(self, path=""):
        if path and not path.startswith("audio"):
            return
        if not hasattr(self, "shape"):
            super().refresh(path)
            return
        tracks = self.store.data["audio"]["tracks"]
        shape = [(t["kind"], t["name"]) for t in tracks]
        if shape != self.shape:
            if self.shape is None:
                self.fixed = len(self.bound)
            self.shape = shape
            del self.bound[self.fixed:]
            clear(self.rows)
            self.meters = []
            for i, track in enumerate(tracks):
                self.section(track["name"], self.rows)
                meter = Meter()
                self.rows.addWidget(meter)
                note = self.hint("", self.rows)
                self.meters.append((shape[i], meter, note))
                self.slider("Volume", f"audio.tracks.{i}.volume", 0, 200, 100, "%", self.rows)
                self.slider("Delay", f"audio.tracks.{i}.delay", 0, 500, 0, " ms", self.rows)
                self.check("Mute", f"audio.tracks.{i}.mute", self.rows)
                if track["kind"] == "microphone":
                    self.check("Reduce background noise", f"audio.tracks.{i}.denoise", self.rows)
                self.buttons(("Remove", lambda i=i: self.remove(i)), box=self.rows)
            if not tracks:
                self.hint("No sound yet. Add a microphone to include your voice in recordings.", self.rows)
            self.output.clear()
            self.output.addItem("Nowhere", "")
            for device in QMediaDevices.audioOutputs():
                self.output.addItem(device.description(), device.description())
            self.output.setCurrentIndex(max(0, self.output.findData(self.store.data["audio"]["monitor"])))
        super().refresh(path)

    def showEvent(self, event):
        self.studio.mixer.listen(True)

    def hideEvent(self, event):
        self.studio.mixer.listen(False)

    def measure(self):
        if not self.isVisible():
            return
        self.total.show_level(self.studio.mixer.level)
        for key, meter, note in self.meters:
            track = self.studio.mixer.tracks.get(key)
            meter.show_level(track.level if track else 0)
            text = track.error if track else ""
            note.setText(text)
            note.setVisible(bool(text))


class Share(Page):
    def __init__(self, studio):
        super().__init__(studio, "Share")
        self.section("Recording")
        self.check("Count down from 3", "record.countdown")
        self.check("Also save a vertical copy", "record.vertical")
        self.check("Also save the plain camera and each sound", "record.separate")
        self.folder = self.hint("")
        self.buttons(("Change folder", self.choose))
        self.section("Live")
        self.streams = QListWidget()
        self.streams.setFixedHeight(96)
        self.streams.itemChanged.connect(self.toggle)
        self.box.addWidget(self.streams)
        self.buttons(("Add", self.add), ("Remove", self.remove))
        self.hint("Tick the places to stream to. Keys are saved on this Mac in a file only you can read.")
        self.slider("Bitrate", "bitrate", 1000, 20000, 6000)
        self.section("Past streams")
        self.past = self.hint("")
        self.section("This Mac")
        self.check("Show the desktop widget", "widget.shown")
        self.choice("Show it over", "widget.over", list(OVER), names=list(OVER.values()))
        self.choice("Shape", "widget.shape", SHAPES)
        self.check("Black border on the widget", "widget.border")
        self.check("Show buttons on the widget", "widget.buttons")
        self.check("Hide the widget from screen capture", "widget.private")
        self.hint("Drag any corner of the widget to resize it. Right-click the widget to choose which apps it shows over. Hiding works for screenshots and most live capture. The Mac's own screen recorder still shows the widget.")
        self.check("Use light mode", "light")
        login = QCheckBox("Open when I log in")
        login.setChecked(AGENT.exists())
        login.toggled.connect(studio.set_login)
        self.box.addWidget(login)
        self.section("Shortcuts")
        self.hint("Hold Control, Option and Command, then press:\nR to record\nP to pause\nV for the virtual camera\nW to open this window")
        self.refresh()

    def refresh(self, path=""):
        super().refresh(path)
        if not hasattr(self, "past"):
            return
        self.folder.setText(self.store.data["record"]["folder"].replace(str(Path.home()), "~"))
        self.past.setText("\n".join(
            f"{h['date']}  {h['name']}, {h['minutes']} min" for h in self.store.data["history"][:8]
        ) or "None yet")
        if path in ("", "streams"):
            self.streams.blockSignals(True)
            self.streams.clear()
            for stream in self.store.data["streams"]:
                item = QListWidgetItem(stream["name"] + (" (vertical)" if stream.get("vertical") else ""))
                item.setCheckState(Qt.CheckState.Checked if stream["on"] else Qt.CheckState.Unchecked)
                self.streams.addItem(item)
            self.streams.blockSignals(False)

    def choose(self):
        path = QFileDialog.getExistingDirectory(self, "Change folder", self.store.data["record"]["folder"])
        if path:
            self.store.set("record.folder", path)

    def toggle(self, item):
        self.store.data["streams"][self.streams.row(item)]["on"] = item.checkState() == Qt.CheckState.Checked
        self.store.touch("streams.on")

    def add(self):
        servers = {
            "Twitch": "rtmps://live.twitch.tv:443/app", "YouTube": "rtmps://a.rtmps.youtube.com:443/live2",
            "Facebook": "rtmps://live-api-s.facebook.com:443/rtmp", "Other": "",
        }
        place = QComboBox()
        place.addItems(servers)
        url, key, vertical = QLineEdit(servers["Twitch"]), QLineEdit(), QCheckBox("Crop to vertical")
        key.setEchoMode(QLineEdit.EchoMode.Password)
        place.currentTextChanged.connect(lambda n: url.setText(servers[n]))
        dialog = FormDialog(self, "Add a stream", (("Place", place), ("Server", url), ("Stream key", key), ("", vertical)))
        if not dialog.exec():
            return
        server = url.text().strip()
        if not server.startswith(("rtmp://", "rtmps://")):
            self.studio.message.emit("The server must start with rtmps:// or rtmp://.")
            return
        if server.startswith("rtmp://") and QMessageBox.warning(
            self, "Not encrypted",
            "This server address is not encrypted, so others on the network could read your stream key. Use an rtmps:// address if you can.",
            QMessageBox.StandardButton.Ignore | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel,
        ) != QMessageBox.StandardButton.Ignore:
            return
        taken = {s["name"] for s in self.store.data["streams"]}
        name = place.currentText()
        while name in taken:
            name += " 2"
        self.store.data["streams"].append({
            "name": name, "url": server, "key": key.text().strip(), "on": True, "vertical": vertical.isChecked(),
        })
        self.store.touch("streams")

    def remove(self):
        row = self.streams.currentRow()
        if row >= 0:
            del self.store.data["streams"][row]
            self.store.touch("streams")


class Recordings(Page):
    trimmed = pyqtSignal(str)

    def __init__(self, studio):
        super().__init__(studio, "Recordings")
        self.list = QListWidget()
        self.list.setMinimumHeight(260)
        self.list.itemDoubleClicked.connect(lambda _: self.open())
        self.box.addWidget(self.list)
        self.buttons(("Play", self.open), ("Show in Finder", self.reveal))
        self.buttons(("Trim", self.cut), ("Share", self.share))
        studio.ended.connect(lambda *_: self.load())
        self.trimmed.connect(self.finished)
        self.load()

    def load(self):
        self.list.clear()
        folder = Path(self.store.data["record"]["folder"])
        files = sorted(folder.glob("*.mp4"), reverse=True) if folder.exists() else []
        for path in files:
            item = QListWidgetItem(f"{path.stem}  ({path.stat().st_size / 1e6:.0f} MB)")
            item.setData(256, str(path))
            self.list.addItem(item)
        if not files:
            item = QListWidgetItem("Press Record to make your first one.")
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(item)

    def showEvent(self, event):
        self.load()

    def current(self):
        item = self.list.currentItem()
        path = item.data(256) if item else None
        if not path:
            self.studio.message.emit("Pick a recording first.")
        return path

    def open(self):
        if path := self.current():
            QProcess.startDetached("/usr/bin/open", [path])

    def reveal(self):
        if path := self.current():
            QProcess.startDetached("/usr/bin/open", ["-R", path])

    def share(self):
        if not (path := self.current()):
            return
        import objc
        from AppKit import NSSharingServicePicker
        from Foundation import NSURL
        view = objc.objc_object(c_void_p=int(self.winId()))
        self.picker = NSSharingServicePicker.alloc().initWithItems_([NSURL.fileURLWithPath_(path)])
        self.picker.showRelativeToRect_ofView_preferredEdge_(view.bounds(), view, 1)

    def cut(self):
        if not (path := self.current()):
            return
        cap = cv2.VideoCapture(path, cv2.CAP_FFMPEG)
        seconds = max(1, int(cap.get(cv2.CAP_PROP_FRAME_COUNT) / (cap.get(cv2.CAP_PROP_FPS) or 30)))
        cap.release()
        start, end = QSpinBox(), QSpinBox()
        for box in (start, end):
            box.setRange(0, seconds + 1)
            box.setSuffix(" s")
        end.setValue(seconds)
        if not FormDialog(self, "Trim", (("Start", start), ("End", end))).exec():
            return
        if end.value() <= start.value():
            self.studio.message.emit("The end must come after the start.")
            return
        source = Path(path)
        target = source.with_name(f"{source.stem} trimmed {start.value()}-{end.value()}.mp4")

        def work(a=start.value(), b=end.value()):
            try:
                trim(str(source), a, b, str(target))
                self.trimmed.emit(f"Saved {target.name}")
            except RuntimeError as e:
                self.trimmed.emit(f"Could not trim. {e}")

        threading.Thread(target=work, daemon=True).start()

    def finished(self, message):
        self.studio.message.emit(message)
        self.load()
