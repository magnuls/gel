#!/bin/sh
set -e
cd "$(dirname "$0")/.."
app="/Applications/Webcam Control.app"
framework="/Library/Frameworks/Python.framework/Versions/3.14"
stage="$(mktemp -d /Applications/.webcam-control.XXXXXX)"
trap 'rm -rf "${stage:?}"' EXIT
new="$stage/Webcam Control.app"
res="$new/Contents/Resources"
icons="$stage/AppIcon.iconset"
mkdir -p "$icons" "$new/Contents/MacOS" "$res/app/vendor" "$res/python/lib" "$res/packages"
cp launcher/Info.plist "$new/Contents/Info.plist"

QT_QPA_PLATFORM=offscreen .venv/bin/python - "$icons" <<'PY'
import sys
from PyQt6.QtGui import QGuiApplication, QImage, QPainter
from PyQt6.QtSvg import QSvgRenderer

app = QGuiApplication([])
drawing = QSvgRenderer("launcher/icon.svg")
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
iconutil -c icns "$icons" -o "$res/AppIcon.icns"

rsync -a --exclude __pycache__ webcam_gui "$res/app/"
cp vendor/uvc-util "$res/app/vendor/"
rsync -a --exclude __pycache__ --exclude /pip --exclude '/pip-*' --exclude '/PyQt6/Qt6/qml' --exclude '/PyQt6/Qt6/qsci' \
    --exclude '/PyQt6/Qt6/translations' --exclude '/PyQt6/Qt6/plugins/sqldrivers' .venv/lib/python3.14/site-packages/ "$res/packages/"
rsync -a --exclude __pycache__ --exclude /site-packages --exclude /test --exclude /idlelib --exclude /tkinter --exclude /turtledemo \
    --exclude /ensurepip --exclude '/config-*' --exclude '_tkinter*' --exclude '_curses*' --exclude '_test*' \
    "$framework/lib/python3.14/" "$res/python/lib/python3.14/"
cp "$framework/Python" "$res/python/"
cp "$framework/lib/libssl.3.dylib" "$framework/lib/libcrypto.3.dylib" "$framework/lib/libzstd.1.dylib" "$res/python/lib/"

for file in "$res/python/Python" "$res/python/lib/"*.dylib "$res/python/lib/python3.14/lib-dynload/"*.so; do
    chmod u+w "$file"
    for linked in $(otool -L "$file" | awk -v f="$framework/lib/" 'index($1, f) == 1 { print $1 }' | sort -u); do
        install_name_tool -change "$linked" "@executable_path/../Resources/python/lib/${linked##*/}" "$file" 2>/dev/null
    done
    codesign --force --sign - "$file" 2>/dev/null
done
.venv/bin/python -m compileall -q -j 0 --invalidation-mode unchecked-hash -s "$res" "$res/app" "$res/packages" "$res/python/lib/python3.14"

clang -arch arm64 -O2 -Wall -I"$framework/include/python3.14" -framework CoreFoundation -framework Security \
    -o "$new/Contents/MacOS/webcam-control" launcher/main.c
clang -arch arm64 -O2 -Wall -I/opt/homebrew/include -o "$new/Contents/MacOS/helper" launcher/helper.c
codesign --force --options runtime --entitlements launcher/helper.entitlements --sign - "$new/Contents/MacOS/helper"
codesign --force --options runtime --entitlements launcher/app.entitlements --sign - "$new"
codesign --verify "$new"

if [ -e "$app" ]; then mv "$app" "$stage/old.app"; fi
mv "$new" "$app"
touch "$app"
