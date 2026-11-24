import threading
import time

import cv2
import numpy as np
import objc
import pyvirtualcam
from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QImage, QPainter

from .camera_preview import Capture
from .pipeline import Pipeline
from .scene import Media, blank, draw_layers, paint_back, wrap


class Engine(QThread):
    preview = pyqtSignal(QImage)
    status = pyqtSignal(str)
    virtual_changed = pyqtSignal(bool)

    def __init__(self, store):
        super().__init__()
        self.store = store
        self.wants = set()
        self.sources = None
        self.encoders = {}
        self.clean = None
        self.paused = False
        self.running = True
        self.virtual = False
        self.thumbnail = None
        self.raw_size = None
        self.rate = 0.0
        self.captures = {}
        self.media = Media()
        self._lock = threading.Lock()

    def want(self, name, on):
        (self.wants.add if on else self.wants.discard)(name)
        self.store.changed.emit("wants")

    def add_encoder(self, key, encoder):
        with self._lock:
            self.encoders[key] = encoder

    def take_encoder(self, key):
        with self._lock:
            return self.encoders.pop(key, None)

    def push_audio(self, pcm):
        with self._lock:
            targets = list(self.encoders.values())
        for encoder in targets:
            encoder.push_audio(pcm)

    def stop(self):
        self.running = False
        self.wait(5000)

    def _cameras(self, needed, profile):
        size = (profile["width"], profile["height"], profile["fps"])
        for name in [n for n, c in self.captures.items() if n not in needed or c.size != size]:
            self.captures.pop(name).stop()
        for name in needed:
            if name not in self.captures:
                self.captures[name] = Capture(name, *size)

    def compose(self, state, scene, w, h, pipelines):
        main = state["camera"]
        layers = scene["layers"]
        names = {l["path"] or main for l in layers if l["kind"] == "camera" and not l["hidden"]}
        if scene["base"] == "camera":
            names.add(main)
        profile = next((p for p in state["profiles"] if p["name"] == state["profile"]), state["profiles"][0])
        self._cameras(names, profile)
        self.media.prune({l["path"] for l in layers})
        values = {"scene": scene["name"], "camera": main}
        pictures = {}

        def shot(name, width, height, framing, backdrop, behind=None):
            capture = self.captures.get(name)
            raw = capture.latest if capture else None
            if raw is None:
                return None
            key = name if behind is None and (width, height) != (w, h) else "base"
            pipeline = pipelines.setdefault(key, None) or Pipeline()
            pipelines[key] = pipeline
            out = pipeline.process(
                raw, width, height, state["look"], framing, backdrop, state["luts"], behind,
                state["gestures"] and name == main,
            )
            self.gestures = pipeline.gestures if name == main else self.gestures
            return out

        def find(layer):
            kind = layer["kind"]
            if kind == "image":
                return self.media.still(layer["path"]) if layer["path"] else None
            if kind == "video":
                return self.media.video(layer["path"]) if layer["path"] else None
            if kind == "camera":
                name = layer["path"] or main
                width = max(64, int(layer["w"] * w) // 2 * 2)
                height = max(64, int(layer["h"] * h) // 2 * 2)
                frame = shot(name, width, height, scene["framing"], {**scene["backdrop"]})
                if frame is None:
                    return None
                pictures[layer["id"]] = frame
                return wrap(frame)
            return self.sources.image(layer) if self.sources else None

        self.gestures = []
        frame = None
        if scene["base"] == "camera":
            back = [l for l in layers if l["behind"] and not l["hidden"]]
            behind = None
            if back:
                behind = np.zeros((h, w, 4), np.uint8)
                sheet = wrap(behind, QImage.Format.Format_ARGB32_Premultiplied)
                draw_layers(sheet, back, find, values)
                paint_back(behind, sheet)
            frame = shot(main, w, h, scene["framing"], scene["backdrop"], behind)
            front = [l for l in layers if not l["behind"]]
        else:
            front = layers
        if frame is None:
            frame = blank(w, h, scene["color"])
        canvas = wrap(frame)
        draw_layers(canvas, front, find, values)
        if self.gestures and scene["base"] == "camera":
            painter = QPainter(canvas)
            font = QFont("Apple Color Emoji")
            font.setPixelSize(h // 7)
            painter.setFont(font)
            for emoji, x, y in self.gestures:
                painter.drawText(int(x * w) + h // 12, max(h // 7, int(y * h) - h // 40), emoji)
            painter.end()
        paint_back(frame, canvas)
        return frame

    def transition(self, old, new, progress, kind):
        if kind == "Slide":
            cut = int(new.shape[1] * (1 - (1 - progress) ** 3))
            return np.ascontiguousarray(np.concatenate([old[:, cut:], new[:, :cut]], axis=1))
        return cv2.addWeighted(old, 1 - progress, new, progress, 0)

    def _pause_card(self, frame):
        h, w = frame.shape[:2]
        small = cv2.GaussianBlur(cv2.resize(frame, (w // 12, h // 12), interpolation=cv2.INTER_AREA), (0, 0), 5)
        card = cv2.convertScaleAbs(cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC), alpha=0.55)
        card[..., 3] = 255
        font = QFont("Avenir Next")
        font.setPixelSize(h // 12)
        canvas = wrap(card)
        painter = QPainter(canvas)
        painter.setFont(font)
        painter.setPen(QColor("white"))
        painter.drawText(canvas.rect(), 0x84, "Paused")
        painter.end()
        paint_back(card, canvas)
        return card

    def run(self):
        pipelines, device, device_size = {}, None, None
        last, card, old, changed_at, scene_key = None, None, None, 0.0, None
        message, ticks, second = "", 0, time.monotonic()
        due, total = second, 0
        while self.running:
            started = time.monotonic()
            if not self.wants:
                self._cameras((), {"width": 0, "height": 0, "fps": 0})
                if device:
                    device.close()
                    device = None
                time.sleep(0.1)
                continue
            state = self.store.snapshot
            profile = next((p for p in state["profiles"] if p["name"] == state["profile"]), state["profiles"][0])
            w, h, fps = profile["width"], profile["height"], profile["fps"]
            index = min(state["scene"], len(state["scenes"]) - 1)
            scene = state["scenes"][index]
            try:
                with objc.autorelease_pool():
                    if self.paused and last is not None and last.shape[:2] == (h, w):
                        card = self._pause_card(last) if card is None else card
                        frame = card
                    else:
                        card = None
                        if scene_key not in (None, index) and state["transition"] != "Cut":
                            old, changed_at = last, started
                        scene_key = index
                        frame = self.compose(state, scene, w, h, pipelines)
                        progress = (started - changed_at) / 0.35
                        if old is not None and progress < 1 and old.shape == frame.shape:
                            frame = self.transition(old, frame, progress, state["transition"])
                        else:
                            old = None
                        if old is None:
                            last = frame
                    capture = self.captures.get(state["camera"])
                    note = capture.error if capture else ""
                    raw = capture.latest if capture else None
                    if raw is not None:
                        self.raw_size = raw.shape[1], raw.shape[0]
                        if total % 15 == 0:
                            half = min(raw.shape[1], raw.shape[0] * 3 // 4) // 2
                            middle = raw.shape[1] // 2
                            small = cv2.resize(raw[:, middle - half:middle + half], (72, 96), interpolation=cv2.INTER_AREA)
                            self.thumbnail = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
                    if device and (device_size != (w, h, fps) or "virtual" not in self.wants):
                        device.close()
                        device = None
                    if "virtual" in self.wants:
                        if device is None:
                            try:
                                device = pyvirtualcam.Camera(w, h, fps, fmt=pyvirtualcam.PixelFormat.BGR)
                                device_size = (w, h, fps)
                                self.virtual_changed.emit(True)
                            except RuntimeError as e:
                                self.wants.discard("virtual")
                                self.virtual_changed.emit(False)
                                note = f"Could not start the virtual camera. Quit OBS if its virtual camera is on. ({e})"
                        if device:
                            device.send(cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR))
                    with self._lock:
                        targets = dict(self.encoders)
                    for key, encoder in targets.items():
                        if key == "clean":
                            if raw is not None and raw.shape[:2] == self.clean:
                                encoder.push_video(cv2.cvtColor(raw, cv2.COLOR_BGR2BGRA))
                        else:
                            encoder.push_video(frame)
                    if self.wants & {"window", "widget"}:
                        scale = min(1, 1280 / max(w, h))
                        view = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else frame
                        self.preview.emit(wrap(view).copy())
            except Exception as e:
                note = f"Picture error: {e}"
                time.sleep(0.2)
            if note != message:
                message = note
                self.status.emit(note)
            ticks += 1
            total += 1
            if started - second >= 1:
                self.rate, ticks, second = ticks / (started - second), 0, started
            due = max(due + 1 / fps, time.monotonic() - 1 / fps)
            time.sleep(max(0, due - time.monotonic()))
        for capture in self.captures.values():
            capture.stop()
        if device:
            device.close()
