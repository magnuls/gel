#!/bin/sh
set -e
cd "$(dirname "$0")"
app="/Applications/Webcam Control.app"
clang -arch arm64 -O2 -Wall -o "$app/Contents/MacOS/webcam-control.new" main.c
mv "$app/Contents/MacOS/webcam-control.new" "$app/Contents/MacOS/webcam-control"
codesign --force --sign - "$app"
