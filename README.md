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

## Everything else

- Picture: exposure, contrast, warmth etc in software, on top of the camera's own controls
- Filters: 11 built in, or drop in a `.cube` / `.3dl` LUT
- Backdrop: blur, replace, or a real green screen
- Framing: zoom, mirror, rotate, face follow, stabilizing, emoji for hand signs
- Scenes: text, images, GIFs, video, screen, windows, more cameras, web pages, OBS import
- Sound: mics, whole Mac or one app, noise reduction, EQ, delay
- Recording (saved in `~/Movies/Webcam Control`), trimming, streaming to several places
- "Use in other apps" sends the picture to Zoom etc as **OBS Virtual Camera** (OBS has to be
  installed with its camera extension turned on, but not running its own virtual camera)
- Desktop widget: drag it anywhere, "Show me" turns the camera on

Control it from Shortcuts, a Stream Deck or a script: `./run.sh ctl help`

Settings live in `~/Library/Application Support/Webcam Control`. Tests:
`.venv/bin/python -m unittest tests.test_core`

## Setup

Needs `ffmpeg` (`brew install ffmpeg`) for recording and streaming.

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
  Spotlight/Launchpad). It's a tiny native launcher around this project's
  venv Python, so code changes here take effect on the next launch — nothing
  to rebuild.
- **`./run.sh`** from this directory.

Or manually:

```sh
.venv/bin/python -m webcam_gui
```

macOS will ask for camera permission on first launch; the app shows up in
System Settings → Privacy & Security → Camera as **Webcam Control** (or as your terminal
if you use `run.sh`). If the prompt
never appears, run `tccutil reset Camera local.magnus.webcam-control` and relaunch.

If the app bundle is ever missing (new machine, deleted from /Applications),
recreate it: make `Contents/Info.plist` (with `NSCameraUsageDescription` and
`NSMicrophoneUsageDescription`), then run `./launcher/build.sh`. The launcher runs Python inside
the app itself. A plain shell script doesn't work there: macOS opens it under Rosetta and
never asks for the camera. Rebuilding it means allowing the camera again.

## Different camera?

Pick it from the menu at the top left. If it's a UVC camera its own controls show up
at the bottom of Picture.
