# Webcam Control GUI

A simple PyQt6 desktop app for controlling a UVC webcam (the "W1") on macOS:
live preview plus sliders for every image control the camera exposes.

## Why the extra CLI dependency?

macOS's AVFoundation ignores exposure/gain/etc. sets coming from OpenCV, so
this app talks to the camera on two channels:

- **Preview:** OpenCV (`cv2.VideoCapture` via AVFoundation)
- **Controls:** [`uvc-util`](https://github.com/jtfrey/uvc-util), a small
  IOKit-based CLI vendored in `vendor/`, which reads/writes UVC controls
  directly over USB — and works while the camera is streaming.

## Controls

Auto exposure and auto white balance (checkboxes), plus sliders for exposure
time, gain, brightness, contrast, saturation, sharpness, white balance
temperature, gamma, hue, and backlight compensation, and a power-line
frequency dropdown. Ranges are discovered from the camera at startup, so only
controls the connected camera actually supports appear.

Note: webcams have fixed apertures — no UVC camera exposes aperture control.

## Setup

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# Build the vendored uvc-util binary (one-time):
git clone https://github.com/jtfrey/uvc-util vendor/uvc-util-src
clang -o vendor/uvc-util vendor/uvc-util-src/src/*.m -framework Foundation -framework IOKit
```

## Run

The easy ways:

- **Double-click "Webcam Control"** in `/Applications` (also findable via
  Spotlight/Launchpad). It's a tiny app-bundle wrapper around this project's
  venv Python, so code changes here take effect on the next launch — nothing
  to rebuild.
- **`./run.sh`** from this directory.

Or manually:

```sh
.venv/bin/python -m webcam_gui
```

macOS will ask for camera permission on first launch (once per launcher —
the Terminal and the app bundle are prompted separately).

If the app bundle is ever missing (new machine, deleted from /Applications),
recreate it: it's just `Contents/Info.plist` (with `NSCameraUsageDescription`)
plus an executable `Contents/MacOS/webcam-control` shell script that runs
`exec .venv/bin/python -m webcam_gui` from this directory.

## Different camera?

The app targets the W1 by USB vendor:product ID (`0x32e6:0x9228`). To use
another UVC camera, run `vendor/uvc-util -d` to find its ID and update
`VENDOR_PRODUCT` in `webcam_gui/uvc_controls.py`, and `CAMERA_NAME` in
`webcam_gui/app.py`.
