import json
import plistlib
import shutil
import threading
import time
from pathlib import Path

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from .audio import Mixer
from .engine import Engine
from .looks import filter_names
from .outputs import HELPER, Encoder
from .sources import Sources

AGENT = Path.home() / "Library" / "LaunchAgents" / "local.magnus.webcam-control.plist"


class Studio(QObject):
    message = pyqtSignal(str)
    state = pyqtSignal()
    count = pyqtSignal(int)
    ended = pyqtSignal(str, bool, str)
    show_window = pyqtSignal()

    def __init__(self, store):
        super().__init__()
        self.store = store
        self.engine = Engine(store)
        self.sources = Sources(store, self.engine)
        self.engine.sources = self.sources
        self.mixer = Mixer(store, self.engine)
        self.recording = None
        self.live = {}
        self.counting = 0
        self.sound_note = ""
        self.ended.connect(self._ended)
        self.engine.status.connect(self.message)
        self.engine.virtual_changed.connect(lambda on: self.state.emit())
        self.timer = QTimer(self, interval=500)
        self.timer.timeout.connect(self._watch)
        self.timer.start()
        self.counter = QTimer(self, interval=1000)
        self.counter.timeout.connect(self._count)

    @property
    def virtual(self):
        return "virtual" in self.engine.wants

    def toggle_virtual(self):
        self.engine.want("virtual", not self.virtual)
        self.message.emit("Other apps can now pick OBS Virtual Camera." if self.virtual else "Virtual camera off.")
        self.state.emit()

    def toggle_pause(self):
        self.engine.paused = not self.engine.paused
        self.state.emit()

    def toggle_record(self):
        if self.counting:
            self.counting = 0
            self.counter.stop()
            self.engine.want("record", False)
            self.count.emit(0)
            self.state.emit()
        elif self.recording:
            self._stop_record()
        else:
            self.engine.want("record", True)
            if self.store.data["record"]["countdown"]:
                self.counting = 3
                self.count.emit(3)
                self.counter.start()
                self.state.emit()
            else:
                self._start_record()

    def _count(self):
        self.counting -= 1
        self.count.emit(self.counting)
        if self.counting <= 0:
            self.counter.stop()
            self._start_record()

    def _start_record(self):
        config, p = self.store.data["record"], self.store.profile
        folder = Path(config["folder"]).expanduser()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(folder).free < 2e9:
                raise OSError("Less than 2 GB is free on this disk.")
            stamp = time.strftime("%Y-%m-%d %H-%M-%S")
            rate = max(8000, int(p["width"] * p["height"] * p["fps"] / 6000))
            size = (p["width"], p["height"], p["fps"])
            files = [("record", folder / f"{stamp}.mp4", size, False)]
            if config["vertical"] and p["width"] > p["height"]:
                files.append(("vertical", folder / f"{stamp} vertical.mp4", size, True))
            if config["separate"]:
                parts = folder / f"{stamp} parts"
                parts.mkdir()
                if self.engine.raw_size:
                    w, h = self.engine.raw_size
                    self.engine.clean = (w, h)
                    files.append(("clean", parts / "Camera.mp4", (w, h, p["fps"]), False))
                self.mixer.separate(parts)
            for key, path, (w, h, fps), vertical in files:
                self.engine.add_encoder(key, Encoder(str(path), w, h, fps, rate, vertical=vertical))
        except OSError as e:
            self.engine.want("record", False)
            self.message.emit(f"Could not start recording. {e}")
            self.state.emit()
            return
        self.recording = {"path": str(files[0][1]), "keys": [f[0] for f in files], "start": time.monotonic(), "folder": folder}
        self.message.emit("")
        self.state.emit()

    def _stop_record(self):
        record, self.recording = self.recording, None
        self.mixer.join()
        self._close([(k, self.engine.take_encoder(k)) for k in record["keys"]], record["path"])
        self.engine.want("record", False)
        self.state.emit()

    def _close(self, encoders, label):
        def work():
            ok = True
            error = ""
            for key, encoder in encoders:
                if encoder and not encoder.close():
                    ok, error = False, encoder.error
            self.ended.emit(label, ok, error)

        thread = threading.Thread(target=work)
        thread.start()
        return thread

    def _ended(self, label, ok, error):
        name = Path(label).name if label.startswith("/") else label
        if label.startswith("/"):
            self.message.emit(f"Saved {name}" if ok else f"{name} may be incomplete. {error}")
        elif error:
            self.message.emit(f"{name}: {error}")
        self.state.emit()

    def toggle_live(self):
        if self.live:
            for name in list(self.live):
                self._stop_live(name)
            return
        chosen = [s for s in self.store.data["streams"] if s["on"] and s["url"]]
        if not chosen:
            self.message.emit("Add a place to stream to in Share, then go live.")
            self.state.emit()
            return
        if not HELPER.exists():
            self.message.emit("Run ./launcher/build.sh once, then go live.")
            self.state.emit()
            return
        p = self.store.profile
        self.engine.want("live", True)
        for stream in chosen:
            target = stream["url"].rstrip("/") + ("/" + stream["key"] if stream["key"] else "")
            encoder = Encoder(target, p["width"], p["height"], p["fps"], self.store.data["bitrate"],
                              live=True, vertical=stream.get("vertical", False))
            self.engine.add_encoder("live:" + stream["name"], encoder)
            self.live[stream["name"]] = (encoder, time.time())
        self.state.emit()

    def _stop_live(self, name):
        encoder, started = self.live.pop(name)
        self.engine.take_encoder("live:" + name)
        self.store.data["history"].insert(0, {
            "name": name, "date": time.strftime("%Y-%m-%d %H:%M", time.localtime(started)),
            "minutes": round((time.time() - started) / 60, 1), "error": encoder.error,
        })
        del self.store.data["history"][50:]
        self.store.touch("history")
        self._close([("live", encoder)], name)
        if not self.live:
            self.engine.want("live", False)
        self.state.emit()

    def _watch(self):
        for name, (encoder, _) in list(self.live.items()):
            if not encoder.alive:
                self._stop_live(name)
                self.message.emit(f"Stream to {name} ended. {encoder.error}")
        if self.recording:
            encoder = self.engine.encoders.get("record")
            if encoder and not encoder.alive:
                self._stop_record()
            elif shutil.disk_usage(self.recording["folder"]).free < 5e8:
                self._stop_record()
                self.message.emit("The disk is nearly full, so recording stopped and was saved.")
            self.state.emit()
        active = bool(self.recording or self.live)
        silent = [f"No sound from {t.info['name'] or 'this Mac'}. {t.error}." for t in self.mixer.tracks.values()
                  if t.error and t.error != "Starting"]
        note = " ".join(silent) if active else ""
        if active and note != self.sound_note:
            self.message.emit(note)
        self.sound_note = note

    def elapsed(self):
        if not self.recording:
            return ""
        s = int(time.monotonic() - self.recording["start"])
        return f"{s // 60}:{s % 60:02d}"

    def pick_scene(self, index):
        if 0 <= index < len(self.store.data["scenes"]):
            self.store.set("scene", index)

    def set_login(self, on):
        if on:
            AGENT.parent.mkdir(exist_ok=True)
            AGENT.write_bytes(plistlib.dumps({
                "Label": "local.magnus.webcam-control", "RunAtLoad": True,
                "ProgramArguments": ["/usr/bin/open", "-g", "-a", "Gel", "--args", "--quiet"],
            }))
        else:
            AGENT.unlink(missing_ok=True)

    def command(self, words):
        name, rest = words[0], " ".join(words[1:])
        simple = {
            "record": self.toggle_record, "pause": self.toggle_pause,
            "camera": self.toggle_virtual, "live": self.toggle_live, "show": self.show_window.emit,
        }
        data = self.store.data
        if name in simple:
            simple[name]()
            return "OK"
        if name == "scene":
            names = [s["name"].lower() for s in data["scenes"]]
            if rest.lower() not in names:
                return "Error: scenes are " + ", ".join(s["name"] for s in data["scenes"])
            self.pick_scene(names.index(rest.lower()))
            return "OK"
        if name == "filter":
            names = filter_names(data["luts"])
            match = next((n for n in names if n.lower() == rest.lower()), None)
            if not match:
                return "Error: filters are " + ", ".join(names)
            self.store.set("look.filter", match)
            return "OK"
        if name == "profile":
            if rest not in [p["name"] for p in data["profiles"]]:
                return "Error: sizes are " + "; ".join(p["name"] for p in data["profiles"])
            self.store.set("profile", rest)
            return "OK"
        if name == "set":
            path = words[1]
            if not path.startswith(("look.", "scene.framing.", "scene.backdrop.")):
                return "Error: only look, scene.framing and scene.backdrop can be set"
            old = self.store.get(path)
            value = words[2]
            if isinstance(old, bool):
                value = value.lower() in ("1", "true", "on", "yes")
            elif isinstance(old, int):
                value = int(value)
            self.store.set(path, value)
            return "OK"
        if name == "status":
            return json.dumps({
                "recording": self.elapsed() or False, "paused": self.engine.paused, "virtual_camera": self.virtual,
                "live": list(self.live), "scene": self.store.scene["name"], "filter": data["look"]["filter"],
                "profile": data["profile"], "camera": data["camera"], "fps": round(self.engine.rate, 1),
            })
        return "Error: unknown command"

    def shutdown(self):
        threads = []
        if self.recording:
            record, self.recording = self.recording, None
            threads.append(self._close([(k, self.engine.take_encoder(k)) for k in record["keys"]], record["path"]))
        for name, (encoder, _) in self.live.items():
            self.engine.take_encoder("live:" + name)
            threads.append(self._close([("live", encoder)], name))
        for thread in threads:
            thread.join(25)
        self.engine.wants.clear()
        self.mixer.stop()
        self.sources.sync()
        self.engine.stop()
        self.store.save()
