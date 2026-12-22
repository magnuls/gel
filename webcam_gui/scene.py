import json
import time
from pathlib import Path

import cv2
import numpy as np
from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import (
    QBrush, QColor, QFont, QFontMetricsF, QImage, QImageReader, QLinearGradient, QPainter, QPainterPath, QPen,
)

from .looks import rgb_bytes
from .store import new_layer, new_scene


def wrap(frame, form=QImage.Format.Format_RGB32):
    h, w = frame.shape[:2]
    return QImage(frame.data, w, h, w * 4, form)


def paint_back(frame, image):
    bits = image.constBits()
    bits.setsize(frame.nbytes)
    frame[:] = np.frombuffer(bits, np.uint8).reshape(frame.shape)


def blank(w, h, color):
    r, g, b = rgb_bytes(color)
    frame = np.empty((h, w, 4), np.uint8)
    frame[:] = (b, g, r, 255)
    return frame


GIF_BYTES = 256e6


class Media:
    def __init__(self):
        self.stills, self.videos = {}, {}

    def still(self, path):
        if path not in self.stills:
            reader = QImageReader(path)
            reader.setAutoTransform(True)
            frames = []
            count = min(400, reader.imageCount() or 400) if reader.supportsAnimation() else 1
            while len(frames) < count:
                image = reader.read()
                if image.isNull():
                    break
                widest = min(3840, int((GIF_BYTES / 4 / count * image.width() / image.height()) ** 0.5))
                if image.width() > widest:
                    image = image.scaledToWidth(widest, Qt.TransformationMode.SmoothTransformation)
                frames.append((image, max(reader.nextImageDelay(), 20)))
            self.stills[path] = frames
        frames = self.stills[path]
        if not frames:
            return None
        position = time.monotonic() * 1000 % sum(d for _, d in frames)
        for image, delay in frames:
            position -= delay
            if position < 0:
                return image
        return frames[-1][0]

    def video(self, path):
        if path not in self.videos:
            cap = cv2.VideoCapture(path, cv2.CAP_FFMPEG)
            self.videos[path] = [cap, cap.get(cv2.CAP_PROP_FPS) or 30, time.monotonic(), 0, None]
        entry = self.videos[path]
        cap, fps, start, shown, image = entry
        due = int((time.monotonic() - start) * fps) + 1
        if due - shown > fps:
            entry[2], due = time.monotonic() - shown / fps, shown + 1
        frame = None
        while entry[3] < due:
            ok, read = cap.read()
            if not ok:
                cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                entry[2], entry[3] = time.monotonic(), 0
                break
            frame = read
            entry[3] += 1
        if frame is not None:
            entry[4] = wrap(cv2.cvtColor(frame, cv2.COLOR_BGR2BGRA)).copy()
        return entry[4]

    def prune(self, paths):
        for path in [p for p in self.videos if p not in paths]:
            self.videos.pop(path)[0].release()
        for path in [p for p in self.stills if p not in paths]:
            del self.stills[path]


def expand(text, values):
    values = {"time": time.strftime("%-I:%M %p"), "date": time.strftime("%B %-d, %Y"), **values}
    for key, value in values.items():
        text = text.replace("{" + key + "}", str(value))
    return text


def rect(layer, w, h):
    lw, lh = layer["w"] * w, layer["h"] * h
    return QRectF(layer["x"] * w - lw / 2, layer["y"] * h - lh / 2, lw, lh)


def outline(shape, area):
    path = QPainterPath()
    if shape == "Circle":
        side = min(area.width(), area.height())
        path.addEllipse(QRectF(area.center().x() - side / 2, area.center().y() - side / 2, side, side))
    elif shape == "Rounded":
        radius = min(area.width(), area.height()) * 0.16
        path.addRoundedRect(area, radius, radius)
    else:
        path.addRect(area)
    return path


def draw_layer(painter, layer, image, w, h, values):
    area = rect(layer, w, h)
    painter.save()
    painter.setOpacity(layer["opacity"] / 100)
    painter.setClipPath(outline(layer["shape"], area))
    if layer["kind"] == "color":
        if layer["color2"]:
            fill = QLinearGradient(area.topLeft(), area.bottomRight())
            fill.setColorAt(0, QColor(layer["color"]))
            fill.setColorAt(1, QColor(layer["color2"]))
            painter.fillRect(area, QBrush(fill))
        else:
            painter.fillRect(area, QColor(layer["color"]))
    elif layer["kind"] == "text":
        text = expand(layer["text"], values)
        font = QFont("Avenir Next")
        font.setWeight(QFont.Weight.DemiBold)
        font.setPixelSize(100)
        box = QFontMetricsF(font).boundingRect(QRectF(0, 0, 1e5, 1e5), Qt.AlignmentFlag.AlignCenter, text)
        scale = min(area.width() / max(box.width(), 1), area.height() / max(box.height(), 1))
        font.setPixelSize(max(1, int(100 * scale)))
        painter.setFont(font)
        painter.setPen(QPen(QColor(layer["color"])))
        painter.drawText(area, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextDontClip, text)
    elif image is not None and not image.isNull():
        cover = layer["kind"] == "camera" or layer["shape"] != "Square"
        pick = max if cover else min
        scale = pick(area.width() / image.width(), area.height() / image.height())
        size = (image.width() * scale, image.height() * scale)
        target = QRectF(area.center().x() - size[0] / 2, area.center().y() - size[1] / 2, *size)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawImage(target, image)
    painter.restore()


def draw_layers(image, layers, find, values):
    w, h = image.width(), image.height()
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    by_id = {layer["id"]: layer for layer in layers}
    for layer in layers:
        if layer["hidden"]:
            continue
        mask = by_id.get(layer["mask"])
        if mask is None:
            draw_layer(painter, layer, find(layer), w, h, values)
            continue
        sheet = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        sheet.fill(0)
        inner = QPainter(sheet)
        inner.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw_layer(inner, layer, find(layer), w, h, values)
        stencil = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        stencil.fill(0)
        second = QPainter(stencil)
        draw_layer(second, mask, find(mask), w, h, values)
        second.end()
        inner.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        inner.drawImage(0, 0, stencil)
        inner.end()
        painter.drawImage(0, 0, sheet)
    painter.end()


def arrange(layers, group, across, gap=0.02):
    members = [l for l in layers if group and l["group"] == group]
    if len(members) < 2:
        return False
    axis, size = ("x", "w") if across else ("y", "h")
    other = "y" if across else "x"
    members.sort(key=lambda l: l[axis])
    middle = sum(l[axis] for l in members) / len(members)
    total = sum(l[size] for l in members) + gap * (len(members) - 1)
    edge = middle - total / 2
    level = sum(l[other] for l in members) / len(members)
    for layer in members:
        layer[axis] = edge + layer[size] / 2
        layer[other] = level
        edge += layer[size] + gap
    return True


def local(path):
    return path if Path(path).is_absolute() else ""


def import_obs(path):
    data = json.loads(Path(path).read_text())
    if not isinstance(data, dict) or "sources" not in data:
        raise ValueError("This is not an OBS scene collection.")
    sources = {s["name"]: s for s in data["sources"]}
    video = data.get("resolution") or {"x": 1920, "y": 1080}
    scenes, skipped = [], set()
    for source in data["sources"]:
        if source.get("id") != "scene":
            continue
        scene = new_scene(source["name"], base="color", color="#000000")
        for item in source["settings"].get("items", []):
            inner = sources.get(item["name"], {})
            kind, s = inner.get("id", ""), inner.get("settings", {})
            extra = {"name": item["name"], "hidden": not item.get("visible", True)}
            if kind.startswith("image_source"):
                layer = new_layer("image", path=local(s.get("file", "")), **extra)
            elif kind.startswith("text_"):
                layer = new_layer("text", text=s.get("text", ""), **extra)
            elif kind.startswith("color_source"):
                n = s.get("color", 0xFFFFFFFF)
                rgb = f"#{n & 255:02x}{n >> 8 & 255:02x}{n >> 16 & 255:02x}"
                layer = new_layer("color", color=rgb, **extra)
            elif kind.startswith("browser_source"):
                layer = new_layer("web", path=s.get("url", ""), **{**extra, "hidden": True})
            elif kind.startswith("ffmpeg_source"):
                layer = new_layer("video", path=local(s.get("local_file", "")), **extra)
            elif kind in ("screen_capture", "display_capture"):
                layer = new_layer("screen", **{**extra, "hidden": True})
            elif "avcapture" in kind:
                layer = new_layer("camera", path=s.get("device_name", ""), **extra)
            else:
                skipped.add(kind or item["name"])
                continue
            bounds, pos = item.get("bounds", {}), item.get("pos", {})
            if item.get("bounds_type") and bounds.get("x"):
                layer["w"], layer["h"] = bounds["x"] / video["x"], bounds["y"] / video["y"]
                layer["x"] = pos.get("x", 0) / video["x"] + layer["w"] / 2
                layer["y"] = pos.get("y", 0) / video["y"] + layer["h"] / 2
            elif kind in ("screen_capture", "display_capture") or "avcapture" in kind:
                layer["w"] = layer["h"] = 1.0
            scene["layers"].append(layer)
        scenes.append(scene)
    return scenes, sorted(skipped)
