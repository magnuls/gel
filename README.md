# Webcam Control GUI

I have a shit webcam and needed a free gui so I made this...
A simple desktop app for controlling a UVC webcam on macOS:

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

macOS will ask for camera permission on first launch

If the app bundle is ever missing (new machine, deleted from /Applications),
recreate it: it's just `Contents/Info.plist` (with `NSCameraUsageDescription`)
plus an executable `Contents/MacOS/webcam-control` shell script that runs
`exec .venv/bin/python -m webcam_gui` from this directory.

## Different camera?

The app targets the W1 by USB vendor:product ID (`0x32e6:0x9228`). To use
another UVC camera, run `vendor/uvc-util -d` to find its ID and update
`VENDOR_PRODUCT` in `webcam_gui/uvc_controls.py`, and `CAMERA_NAME` in
`webcam_gui/app.py`.
