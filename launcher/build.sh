#!/bin/sh
set -e
cd "$(dirname "$0")"
app="/Applications/Webcam Control.app"
icons="$(mktemp -d)/AppIcon.iconset"
mkdir -p "$icons" "$app/Contents/Resources"
QT_QPA_PLATFORM=offscreen ../.venv/bin/python - "$icons" <<'PY'
import sys
from PyQt6.QtGui import QGuiApplication, QImage, QPainter
from PyQt6.QtSvg import QSvgRenderer

app = QGuiApplication([])
drawing = QSvgRenderer("icon.svg")
for size in (16, 32, 128, 256, 512):
    for scale in (1, 2):
        image = QImage(size * scale, size * scale, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(0)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        drawing.render(painter)
        painter.end()
        image.save(f"{sys.argv[1]}/icon_{size}x{size}{'@2x' if scale == 2 else ''}.png")
PY
iconutil -c icns "$icons" -o "$app/Contents/Resources/AppIcon.icns"
rm -r "$(dirname "$icons")"
plutil -replace CFBundleIconFile -string AppIcon "$app/Contents/Info.plist"
clang -arch arm64 -O2 -Wall -o "$app/Contents/MacOS/webcam-control.new" main.c
mv "$app/Contents/MacOS/webcam-control.new" "$app/Contents/MacOS/webcam-control"
codesign --force --sign - "$app"
touch "$app"
