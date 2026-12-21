import copy
import json
import os
import time
import uuid
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

SUPPORT = Path.home() / "Library" / "Application Support" / "Webcam Control"
MOVIES = Path.home() / "Movies" / "Webcam Control"

LOOK = {
    "exposure": 0, "contrast": 0, "highlights": 0, "shadows": 0, "warmth": 0,
    "tint": 0, "saturation": 0, "vibrance": 0, "sharpness": 0, "retouch": 0,
    "spotlight": 0, "lowlight": False, "filter": "None", "strength": 100,
}
FRAMING = {
    "zoom": 100, "x": 0, "y": 0, "rotate": 0, "mirror": False,
    "auto": "Off", "stabilize": False,
}
BACKDROP = {
    "mode": "As is", "amount": 50, "image": "", "color": "#5a6b7a",
    "hue": 120, "similarity": 35, "min_saturation": 25, "min_brightness": 15,
}


def current_profile(data):
    return next((p for p in data["profiles"] if p["name"] == data["profile"]), data["profiles"][0])


def current_scene(data):
    return data["scenes"][min(data["scene"], len(data["scenes"]) - 1)]


def new_track(kind, name):
    return {"kind": kind, "name": name, "volume": 100, "mute": False, "denoise": False, "delay": 0}


def new_scene(name, layers=(), **extra):
    return {
        "name": name, "base": "camera", "color": "#3c4650", "layers": list(layers),
        "framing": dict(FRAMING), "backdrop": dict(BACKDROP), **extra,
    }


def new_layer(kind, **extra):
    return {
        "id": uuid.uuid4().hex[:8], "kind": kind, "name": kind.capitalize(),
        "x": 0.5, "y": 0.5, "w": 0.4, "h": 0.2, "opacity": 100, "shape": "Square",
        "behind": False, "hidden": False, "group": "", "text": "", "path": "",
        "color": "#ffffff", "color2": "", "mask": "", **extra,
    }


def defaults():
    return {
        "camera": "W1",
        "profile": "1080p, 30 fps",
        "profiles": [
            {"name": "720p, 30 fps", "width": 1280, "height": 720, "fps": 30},
            {"name": "1080p, 30 fps", "width": 1920, "height": 1080, "fps": 30},
            {"name": "1080p, 60 fps", "width": 1920, "height": 1080, "fps": 60},
            {"name": "4K, 30 fps", "width": 3840, "height": 2160, "fps": 30},
            {"name": "Vertical 1080p", "width": 1080, "height": 1920, "fps": 30},
            {"name": "Square 1080p", "width": 1080, "height": 1080, "fps": 30},
        ],
        "look": dict(LOOK),
        "looks": {},
        "luts": [],
        "scene": 0,
        "scenes": [
            new_scene("Just me"),
            new_scene("Name tag", [
                new_layer("color", name="Plate", x=0.2, y=0.86, w=0.3, h=0.12, color="#d9202020", shape="Rounded", group="tag"),
                new_layer("text", name="Name", text="Your name", x=0.2, y=0.86, w=0.26, h=0.07, group="tag"),
            ]),
            new_scene("Screen and me", [
                new_layer("screen", name="Screen", w=1.0, h=1.0),
                new_layer("camera", name="Me", x=0.86, y=0.8, w=0.22, h=0.32, shape="Rounded"),
            ], base="color"),
            new_scene("Back soon", [
                new_layer("text", name="Message", text="Back soon\n{time}", w=0.7, h=0.3),
            ], base="color"),
        ],
        "transition": "Fade",
        "gestures": False,
        "light": False,
        "filters_open": True,
        "audio": {
            "tracks": [], "limiter": True, "eq": [0, 0, 0, 0], "monitor": "",
        },
        "record": {
            "folder": str(MOVIES), "countdown": True, "vertical": False, "separate": False,
        },
        "bitrate": 6000,
        "streams": [],
        "history": [],
        "widget": {
            "shown": True, "x": None, "y": None, "over": "Desktop", "apps": {}, "private": False, "buttons": True,
            "width": 320, "shape": "Wide", "border": False,
        },
    }


class Store(QObject):
    changed = pyqtSignal(str)

    def __init__(self, path=SUPPORT / "settings.json"):
        super().__init__()
        self.path = Path(path)
        self.data = defaults()
        if self.path.exists():
            try:
                saved = json.loads(self.path.read_text())
                saved["widget"] = {**self.data["widget"], **saved.get("widget", {})}
                self.data.update(saved)
            except (ValueError, OSError):
                self.path.replace(self.path.with_suffix(".damaged.json"))
        self.snapshot = copy.deepcopy(self.data)
        self._undo, self._redo = [], []
        self._last = ("", 0.0)
        self._timer = QTimer(self, singleShot=True, interval=400)
        self._timer.timeout.connect(self.save)

    @property
    def scene(self):
        return current_scene(self.data)

    @property
    def profile(self):
        return current_profile(self.data)

    def _walk(self, path):
        keys = path.split(".")
        node = self.data
        if keys[0] == "scene" and len(keys) > 1:
            node, keys = self.scene, keys[1:]
        for key in keys[:-1]:
            node = node[int(key)] if isinstance(node, list) else node[key]
        return node, int(keys[-1]) if isinstance(node, list) else keys[-1]

    def get(self, path):
        node, key = self._walk(path)
        return node[key]

    def set(self, path, value):
        node, key = self._walk(path)
        if node[key] == value:
            return
        if path.startswith("scene."):
            self.remember(path)
        node[key] = value
        self.touch(path)

    def remember(self, path):
        now = time.monotonic()
        if self._last[0] != path or now - self._last[1] > 0.7:
            self._undo.append(json.dumps(self.data["scenes"]))
            del self._undo[:-100]
            self._redo.clear()
        self._last = (path, now)

    def step(self, back):
        source, target = (self._undo, self._redo) if back else (self._redo, self._undo)
        if not source:
            return False
        target.append(json.dumps(self.data["scenes"]))
        self.data["scenes"] = json.loads(source.pop())
        self.data["scene"] = min(self.data["scene"], len(self.data["scenes"]) - 1)
        self._last = ("", 0.0)
        self.touch("scenes")
        return True

    def touch(self, path):
        self.snapshot = copy.deepcopy(self.data)
        self._timer.start()
        self.changed.emit(path)

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(self.data, f, indent=1)
        temp.replace(self.path)
