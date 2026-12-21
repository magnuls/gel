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
- Desktop widget: drag it anywhere, "Show me" turns the camera on. Pull any corner to
  resize it. Right-click it to make it a circle or square, add a black border, show it over
  everything or just some apps, drop the buttons, or hide it from screen capture (the Mac's own
  screen recorder still sees it)

Control it from Shortcuts, a Stream Deck or a script: `./run.sh ctl help`

Settings live in `~/Library/Application Support/Webcam Control`. Tests:
`.venv/bin/python -m unittest tests.test_core`

## Setup

Needs `ffmpeg` (`brew install ffmpeg`) for recording and streaming, and Python 3.14 from
python.org. Streaming also needs the app built once with `./launcher/build.sh`.

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# Build the vendored uvc-util binary (one-time):
git clone https://github.com/jtfrey/uvc-util vendor/uvc-util-src
clang -o vendor/uvc-util vendor/uvc-util-src/src/*.m -framework Foundation -framework IOKit

# Let Python ask for camera access (one-time, redo after reinstalling Python).
# The venv python re-execs the framework's Python.app, so the usage string must
# live in *that* bundle's Info.plist or Qt reports "Camera permission denied"
# without ever prompting macOS:
sudo plutil -insert NSCameraUsageDescription \
  -string "Shows the live preview from your webcam." \
  /Library/Frameworks/Python.framework/Versions/3.14/Resources/Python.app/Contents/Info.plist
# Editing the plist breaks Python.app's hardened-runtime signature and macOS will
# then SIGKILL every python run (exit 137). Re-sign it ad hoc right after:
codesign --force --deep --sign - \
  /Library/Frameworks/Python.framework/Versions/3.14/Resources/Python.app
```

## Run

The easy ways:

- **Double-click "Webcam Control"** in `/Applications` (also findable via
  Spotlight/Launchpad). Everything it runs is inside the app, so after a code
  change run `./launcher/build.sh` (takes a few seconds).
- **`./run.sh`** from this directory runs the code as is, good for trying changes.

Or manually:

```sh
.venv/bin/python -m webcam_gui
```

macOS will ask for camera permission on first launch; the app shows up in
System Settings → Privacy & Security → Camera as **Webcam Control** (or as your terminal
if you use `run.sh`). If the prompt
never appears, run `tccutil reset Camera local.magnus.webcam-control` and relaunch.

`./launcher/build.sh` makes the whole app from scratch: icon, Python, packages and code. Every
build is a new signature, so macOS asks for the camera again. If anything inside the app gets
changed after that it won't open, that way nothing else can borrow its camera permission.

## Different camera?

Pick it from the menu at the top left. If it's a UVC camera its own controls show up
at the bottom of Picture.
