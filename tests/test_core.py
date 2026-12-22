import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np
import Quartz
from PyQt6.QtWidgets import QApplication, QCheckBox
from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtGui import QImage

from webcam_gui import audio, looks, outputs, scene
from webcam_gui.app import MainWindow
from webcam_gui.audio import Limiter, Spectral, Track
from webcam_gui.desktop_widget import DesktopWidget, level_key, measure
from webcam_gui.outputs import Encoder, trim
from webcam_gui.panels import Scenes
from webcam_gui.pipeline import Pipeline, crop_rect, render, solid, to_ci
from webcam_gui.scene import arrange, blank, draw_layers, import_obs, paint_back, wrap
from webcam_gui.store import LOOK, Store, new_layer, new_scene
from webcam_gui.studio import Studio

os.environ["QT_QPA_PLATFORM"] = "offscreen"


class Core(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name)
        self.addCleanup(self.folder.cleanup)
        software = patch.object(outputs, "CODEC", "libx264")
        software.start()
        self.addCleanup(software.stop)

    def test_neutral_look_changes_nothing(self):
        self.assertLess(np.abs(looks.grade(looks.grid(), LOOK) - looks.grid()).max(), 1e-5)

    def test_every_filter_stays_in_range(self):
        for name in looks.FILTERS:
            out = looks.grade(looks.grid(), {**LOOK, "filter": name, "exposure": 50})
            self.assertTrue(0 <= out.min() and out.max() <= 1, name)

    def test_luts_keep_channel_order(self):
        axis = np.linspace(0, 1, 5)
        red_first = [(1 - r, g, b) for b in axis for g in axis for r in axis]
        blue_first = [(1 - r, g, b) for r in axis for g in axis for b in axis]
        cube, dl = self.path / "a.cube", self.path / "a.3dl"
        cube.write_text("LUT_3D_SIZE 5\n" + "\n".join("%f %f %f" % c for c in red_first))
        dl.write_text("\n".join("%d %d %d" % tuple(round(v * 4095) for v in c) for c in blue_first))
        colors = np.random.default_rng(1).random((50, 3))
        for path in (cube, dl):
            got = looks.sample(looks.load_lut(path), colors)
            self.assertLess(np.abs(got - (colors * [-1, 1, 1] + [1, 0, 0])).max(), 0.001)

    def test_broken_lut_is_refused(self):
        path = self.path / "bad.cube"
        path.write_text("LUT_3D_SIZE 5\n0 0 0\n")
        with self.assertRaises(ValueError):
            looks.load_lut(path)

    def test_crop_stays_inside(self):
        for zoom in (1, 1.5, 4):
            for cx in (0, 0.5, 1):
                x, y, w, h = crop_rect(1920, 1080, 1080, 1920, zoom, cx, 1 - cx)
                self.assertTrue(x >= 0 and y >= 0 and x + w <= 1920.01 and y + h <= 1080.01)

    def test_layers_reach_the_frame(self):
        frame = blank(200, 100, "#000000")
        canvas = wrap(frame)
        draw_layers(canvas, [new_layer("color", color="#ff0000", w=0.5, h=0.5)], lambda l: None, {})
        paint_back(frame, canvas)
        self.assertEqual(frame[50, 100].tolist(), [0, 0, 255, 255])
        self.assertEqual(frame[5, 5].tolist(), [0, 0, 0, 255])

    def test_arrange_row(self):
        layers = [new_layer("color", x=x, w=0.2, group="g") for x in (0.7, 0.3, 0.5)]
        self.assertTrue(arrange(layers, "g", True))
        xs = sorted(l["x"] for l in layers)
        self.assertAlmostEqual(xs[1] - xs[0], 0.22)
        self.assertFalse(arrange(layers, "", True))

    def test_undo_and_save(self):
        store = Store(self.path / "s.json")
        store.set("scene.framing.zoom", 200)
        store.step(True)
        self.assertEqual(store.get("scene.framing.zoom"), 100)
        store.step(False)
        store.save()
        self.assertEqual(Store(self.path / "s.json").get("scene.framing.zoom"), 200)
        self.assertEqual((self.path / "s.json").stat().st_mode & 0o777, 0o600)

    def test_layer_editor_follows_its_layer(self):
        app = QApplication.instance() or QApplication([])
        store = Store(self.path / "s.json")
        page = Scenes(Studio(store))
        page.add_layer("text")
        store.step(True)
        self.assertIsNone(page.selected)

        page.add_layer("text")
        page.add_layer("color")
        first, second = store.scene["layers"]
        page.select(second["id"])
        store.scene["layers"].reverse()
        store.touch("scene.layers")
        self.assertEqual(page.index, 0)
        page.findChildren(QCheckBox)[-1].setChecked(True)
        self.assertEqual((first["hidden"], second["hidden"]), (False, True))

        store.data["scenes"].append(new_scene("Empty"))
        store.set("scene", 1)
        self.assertIsNone(page.selected)
        self.assertEqual(len(page.bound), page.base_bound)
        app.processEvents()

    def test_filter_pictures_are_stills_and_stop_when_closed(self):
        app = QApplication.instance() or QApplication([])
        store = Store(self.path / "s.json")
        studio = Studio(store)
        window = MainWindow(studio)
        window.show()
        frame = solid("#808080", 640, 480)
        studio.engine.captures[store.data["camera"]] = SimpleNamespace(latest=frame, error="")
        with patch("webcam_gui.app.render", wraps=render) as drawn:
            for _ in range(10):
                window.tick()
            self.assertEqual(drawn.call_count, 1)
            self.assertIsNotNone(window.swatches["None"].image)
            window.filters.click()
            for _ in range(10):
                window.tick()
            self.assertFalse(window.strip.isVisible())
            self.assertEqual(drawn.call_count, 1)
            window.filters.click()
            self.assertTrue(window.strip.isVisible())
            self.assertEqual(drawn.call_count, 2)
        window.hide()
        app.processEvents()

    def test_blocked_screen_says_why(self):
        app = QApplication.instance() or QApplication([])
        store = Store(self.path / "s.json")
        studio = Studio(store)
        said = []
        studio.message.connect(said.append)
        store.scene["layers"].append(new_layer("screen"))
        with patch("webcam_gui.sources.ScreenSource"), patch("webcam_gui.sources.Quartz") as quartz:
            quartz.CGPreflightScreenCaptureAccess.return_value = True
            studio.engine.want("window", True)
            self.assertEqual(said, [])
            quartz.CGPreflightScreenCaptureAccess.return_value = False
            studio.sources.sync()
            self.assertIn("Screen & System Audio Recording", said[0])
        app.processEvents()

    def test_pause_reaches_every_file(self):
        app = QApplication.instance() or QApplication([])
        live = to_ci(np.full((1080, 1920, 4), (10, 200, 30, 255), np.uint8))
        camera = SimpleNamespace(latest=live, error="", size=(1920, 1080, 30), stop=lambda: None)
        files = {name: SimpleNamespace(seen=[]) for name in ("record", "clean")}
        for file in files.values():
            file.push_video = lambda frame, seen=file.seen: seen.append(frame[5, 5, :3].tolist())
            file.push_audio = lambda pcm: None
        with patch("webcam_gui.engine.Capture", return_value=camera):
            studio = Studio(Store(self.path / "s.json"))
            engine = studio.engine
            engine.clean = (1920, 1080)
            for name, file in files.items():
                engine.add_encoder(name, file)
            engine.wants.add("record")
            engine.start()
            try:
                for paused in (False, True, False):
                    engine.paused = paused
                    time.sleep(0.3)
                    for file in files.values():
                        file.seen.clear()
                    time.sleep(0.3)
                    for name, file in files.items():
                        with self.subTest(file=name, paused=paused):
                            self.assertTrue(file.seen)
                            self.assertEqual([10, 200, 30] in file.seen, not paused)
            finally:
                engine.stop()
        written = []
        track = Track({"kind": "microphone", "name": "x"})
        track.file = SimpleNamespace(writeframes=written.append, close=lambda: None)
        mixer = studio.mixer
        mixer.tracks = {("microphone", "x"): track}
        for paused in (False, True):
            engine.paused = paused
            track.feed(np.full((48000, 2), 0.5, np.float32))
            written.clear()
            mixer.clock, mixer.done = time.monotonic() - 0.1, 0
            mixer.tick()
            self.assertGreater(len(written[0]), 0)
            self.assertEqual(any(written[0]), not paused)
        mixer.tracks = {}
        app.processEvents()

    def frames(self, path):
        video, seen = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG), []
        while (read := video.read())[0]:
            seen.append(read[1])
        video.release()
        return seen

    def test_cancelled_countdown_lets_go_of_the_camera(self):
        app = QApplication.instance() or QApplication([])
        studio = Studio(Store(self.path / "s.json"))
        studio.toggle_record()
        self.assertIn("record", studio.engine.wants)
        studio.toggle_record()
        self.assertEqual((studio.engine.wants, studio.recording, studio.counter.isActive()), (set(), None, False))
        app.processEvents()

    def test_recording_survives_a_size_change(self):
        path = self.path / "a.mp4"
        encoder = Encoder(str(path), 640, 360, 30, 8000)
        for w, h in ((640, 360), (320, 180), (360, 640), (640, 360)):
            encoder.started -= 0.5
            encoder.push_video(np.full((h, w, 4), (10, 200, 30, 255), np.uint8))
        encoder.push_audio(bytes(4))
        self.assertTrue(encoder.close(), encoder.error)
        seen = self.frames(path)
        self.assertGreaterEqual(len(seen), 60)
        for frame in seen:
            self.assertGreater(frame[180, 320, 1], 170)
        self.assertEqual({bool(f[180, 20, 1] < 40) for f in seen}, {True, False})

    def test_killed_recording_still_plays(self):
        path = self.path / "a.mp4"
        encoder = Encoder(str(path), 640, 360, 30, 8000)
        noise = np.random.default_rng(1).integers(0, 255, (360, 640, 4), np.uint8)
        for _ in range(8):
            encoder.started -= 1
            encoder.push_video(noise)
            encoder.push_audio(bytes(4))
            time.sleep(0.15)
        encoder.process.kill()
        encoder.close()
        self.assertGreater(len(self.frames(path)), 60)

    def test_stuck_stream_can_be_closed(self):
        stuck = self.path / "stuck.sh"
        stuck.write_text("#!/bin/sh\nexec sleep 60\n")
        stuck.chmod(0o755)
        with patch.object(outputs, "FFMPEG", [str(stuck)]), patch.object(outputs, "HELPER", stuck):
            encoder = Encoder("rtmps://example.invalid", 1280, 720, 30, 6000, live=True)
        frame = np.zeros((720, 1280, 4), np.uint8)
        for _ in range(9):
            encoder.video.put((frame, 1), timeout=2)
        started = time.monotonic()
        self.assertFalse(encoder.close())
        self.assertLess(time.monotonic() - started, 8)
        self.assertEqual(encoder.error, "The encoder stopped responding.")
        self.assertIsNotNone(encoder.relay.poll())

    def test_slow_stream_may_finish(self):
        reads, slow = self.path / "reads.sh", self.path / "slow.sh"
        reads.write_text("#!/bin/sh\nexec cat > /dev/null\n")
        slow.write_text("#!/bin/sh\ncat > /dev/null\nsleep 6\n")
        for script in (reads, slow):
            script.chmod(0o755)
        with patch.object(outputs, "FFMPEG", [str(reads)]), patch.object(outputs, "HELPER", slow):
            encoder = Encoder("rtmps://example.invalid", 64, 64, 30, 6000, live=True)
        self.assertTrue(encoder.close(), encoder.error)

    def test_lut_added_again_reaches_the_picture(self):
        app = QApplication.instance() or QApplication([])
        path = self.path / "Mine.cube"
        store = Store(self.path / "s.json")
        store.data["luts"].append(str(path))
        store.set("look.filter", "Mine")
        window, pipeline, raw = MainWindow(Studio(store)), Pipeline(), solid("#333333", 64, 36)

        def red():
            state = store.snapshot
            scene = state["scenes"][0]
            return pipeline.process(raw, 64, 36, state["look"], scene["framing"], scene["backdrop"], state["luts"], None, False)[18, 32, 2]

        self.assertLess(red(), 70)
        path.write_text("LUT_3D_SIZE 2\n" + "\n".join(f"{1 - r} {g} {b}" for b in (0, 1) for g in (0, 1) for r in (0, 1)))
        window.load_luts([str(path)])
        self.assertGreater(red(), 180)
        app.processEvents()

    def test_trim_keeps_the_quality(self):
        source, target = self.path / "a.mp4", self.path / "b.mp4"
        subprocess.run([
            *outputs.FFMPEG, "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=2,noise=alls=100:allf=t",
            "-c:v", outputs.CODEC, "-b:v", "40000k", str(source),
        ], check=True)
        trim(str(source), 0, 2, str(target))
        self.assertGreater(target.stat().st_size, source.stat().st_size * 0.7)

    def test_missing_lut_keeps_the_picture(self):
        app = QApplication.instance() or QApplication([])
        axis = (0, 1)
        text = "LUT_3D_SIZE 2\n" + "\n".join(f"{1 - r} {g} {b}" for b in axis for g in axis for r in axis)
        old, new = self.path / "Mine.cube", self.path / "new" / "Mine.cube"
        new.parent.mkdir()
        new.write_text(text)
        store = Store(self.path / "s.json")
        store.data["luts"].append(str(old))
        store.set("look.filter", "Mine")
        gray = np.full((1, 3), 0.2)
        self.assertTrue((looks.resolve("Mine", store.data["luts"])(gray) == gray).all())
        self.assertIn("Mine", looks.unreadable("Mine", store.data["luts"]))
        window = MainWindow(Studio(store))
        window.load_luts([str(new)])
        self.assertEqual(store.data["luts"], [str(new)])
        self.assertAlmostEqual(looks.resolve("Mine", store.data["luts"])(gray)[0, 0], 0.8)
        self.assertEqual(looks.unreadable("Mine", store.data["luts"]), "")
        window.swatches["Mine"].actions()[0].trigger()
        self.assertEqual((store.data["luts"], store.data["look"]["filter"]), ([], "None"))
        self.assertNotIn("Mine", window.swatches)
        self.assertEqual(window.swatches["Rose"].actions(), [])
        app.processEvents()

    def test_microphone_comes_back_and_silence_is_announced(self):
        app = QApplication.instance() or QApplication([])
        idle, stopped = audio.QAudio.State.IdleState, audio.QAudio.State.StoppedState
        made = []

        def source(*_):
            made.append(SimpleNamespace(state=lambda: idle, stop=lambda: None, start=lambda: SimpleNamespace(
                readyRead=SimpleNamespace(connect=lambda call: None))))
            return made[-1]

        device = SimpleNamespace(description=lambda: "Mic", maximumChannelCount=lambda: 1, isFormatSupported=lambda f: True)
        plugged = []
        with patch.object(audio, "QAudioSource", source), patch.object(audio, "AVFoundation") as av, \
                patch.object(audio.QMediaDevices, "audioInputs", lambda: plugged):
            av.AVCaptureDevice.authorizationStatusForMediaType_.return_value = 3
            store = Store(self.path / "s.json")
            store.data["audio"]["tracks"] = [audio_track := {"kind": "microphone", "name": "Mic"}]
            studio = Studio(store)
            said = []
            studio.message.connect(said.append)
            studio.engine.want("record", True)
            studio.recording = {"folder": self.path, "start": time.monotonic()}
            track = studio.mixer.tracks[("microphone", "Mic")]
            studio._watch()
            studio._watch()
            self.assertEqual(said, ["No sound from Mic. Not connected."])
            track.file = file = object()
            plugged.append(device)
            studio.mixer.plugged()
            studio.mixer.plugged()
            studio._watch()
            self.assertEqual((len(made), track.error, said[-1]), (1, "", ""))
            made[0].state = lambda: stopped
            studio.mixer.plugged()
            self.assertEqual(len(made), 2)
            plugged.clear()
            made[1].state = lambda: stopped
            studio.mixer.plugged()
            studio._watch()
            self.assertEqual((track.error, said[-1]), ("Not connected", "No sound from Mic. Not connected."))
            self.assertIs(track.file, file)
            self.assertIs(track.info, audio_track)
            track.file = studio.recording = None
            studio.mixer.stop()
        app.processEvents()

    def test_big_gif_stays_small_in_memory(self):
        path = self.path / "a.gif"
        subprocess.run([
            *outputs.FFMPEG, "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=s=640x360:r=20:d=2", str(path),
        ], check=True)
        with patch.object(scene, "GIF_BYTES", 4e6):
            media = scene.Media()
            image = media.still(str(path))
        frames = media.stills[str(path)]
        self.assertEqual(len(frames), 40)
        self.assertLessEqual(sum(f.sizeInBytes() for f, _ in frames), 4.2e6)
        self.assertAlmostEqual(image.width() / image.height(), 16 / 9, delta=0.05)
        still = self.path / "a.png"
        QImage(3000, 100, QImage.Format.Format_RGB32).save(str(still))
        self.assertEqual(media.still(str(still)).width(), 3000)

    def test_damaged_settings_are_kept(self):
        (self.path / "s.json").write_text("{oops")
        Store(self.path / "s.json")
        self.assertTrue((self.path / "s.damaged.json").exists())

    def test_old_settings_get_the_new_widget_options(self):
        (self.path / "s.json").write_text(json.dumps({"widget": {"shown": False, "x": 5, "y": 6}}))
        widget = Store(self.path / "s.json").data["widget"]
        self.assertEqual((widget["shown"], widget["x"], widget["over"], widget["buttons"]), (False, 5, "Desktop", True))

    def test_widget_shows_over_the_right_apps(self):
        desktop, apps, top = Quartz.kCGDesktopIconWindowLevelKey, Quartz.kCGFloatingWindowLevelKey, Quartz.kCGStatusWindowLevelKey
        for over, front, key in (
            ("Desktop", "a", desktop), ("Everything", "b", top), ("Some apps", "a", apps), ("Some apps", "b", desktop),
        ):
            self.assertEqual(level_key({"over": over, "apps": {"a": "A"}}, front), key)

    def test_widget_resizes_from_every_corner(self):
        app = QApplication.instance() or QApplication([])
        store = Store(self.path / "s.json")
        widget = DesktopWidget(Studio(store))
        for shape, buttons in (("Circle", False), ("Square", False), ("Wide", False), ("Wide", True), ("Circle", True)):
            for right, down in ((0, 0), (1, 0), (0, 1), (1, 1)):
                store.data["widget"].update(buttons=buttons, shape=shape, width=400)
                widget.refresh()
                widget.move(500, 200)
                w, h = widget.width(), widget.height()
                inset = round(w * 0.146) if shape == "Circle" and not buttons else 3
                spot = QPoint(w - inset if right else inset, h - inset if down else inset)
                slope = 9 / 16 if shape == "Wide" else 1
                fixed = QPoint(500 if right else 500 + w, 200 if down else 200 + h)
                with self.subTest(shape=shape, buttons=buttons, right=right, down=down):
                    QTest.mousePress(widget, Qt.MouseButton.LeftButton, pos=spot)
                    QTest.mouseMove(widget, spot + QPoint(80 if right else -80, round(80 * slope) * (1 if down else -1)))
                    app.processEvents()
                    QTest.mouseRelease(widget, Qt.MouseButton.LeftButton)
                    self.assertAlmostEqual(widget.width(), 480, delta=1)
                    self.assertEqual(store.data["widget"]["width"], widget.width())
                    self.assertEqual(widget.pos() + QPoint(0 if right else widget.width(), 0 if down else widget.height()), fixed)
        self.assertIsNone(widget.corner(QPointF(widget.width() / 2, widget.height() / 2)))
        self.assertEqual(measure(store.data["widget"], 5)[0], 320)
        self.assertEqual(measure({**store.data["widget"], "buttons": False}, 5)[0], 120)
        self.assertEqual(measure({**store.data["widget"], "shape": "Wide"}, 320)[:2], (320, 262))

    def test_obs_import(self):
        path = self.path / "obs.json"
        path.write_text(json.dumps({"sources": [
            {"id": "text_ft2_source_v2", "name": "Hi", "settings": {"text": "Hello"}},
            {"id": "odd", "name": "Odd", "settings": {}},
            {"id": "scene", "name": "Main", "settings": {"items": [{"name": "Hi"}, {"name": "Odd"}]}},
        ]}))
        scenes, skipped = import_obs(path)
        self.assertEqual(scenes[0]["layers"][0]["text"], "Hello")
        self.assertEqual(skipped, ["odd"])

    def test_obs_import_cannot_reach_out(self):
        path = self.path / "obs.json"
        items = [
            ("browser_source", {"url": "https://example.com"}), ("screen_capture", {}),
            ("ffmpeg_source", {"local_file": "http://example.com/a.mp4"}), ("image_source", {"file": "concat:/a|/b"}),
            ("image_source_2", {"file": "/tmp/a.png"}),
        ]
        path.write_text(json.dumps({"sources": [
            *({"id": kind, "name": kind, "settings": s} for kind, s in items),
            {"id": "scene", "name": "Main", "settings": {"items": [{"name": kind} for kind, _ in items]}},
        ]}))
        layers = import_obs(path)[0][0]["layers"]
        self.assertEqual([l["hidden"] for l in layers], [True, True, False, False, False])
        self.assertEqual([l["path"] for l in layers[2:]], ["", "", "/tmp/a.png"])

    def test_sound_passes_through_cleanly(self):
        t = np.arange(48000) / 48000
        tone = np.repeat((np.sin(2 * np.pi * 440 * t) * 0.5)[:, None], 2, 1).astype(np.float32)
        s = Spectral()
        out = np.concatenate([s.run(tone[i:i + 960], lambda _, x: x) for i in range(0, 48000, 960)])
        self.assertEqual(len(out), len(tone))
        self.assertAlmostEqual(float(np.sqrt((out[5000:] ** 2).mean())), 0.3536, 2)

    def test_limiter(self):
        limiter = Limiter()
        loud = np.full((960, 2), 3, np.float32)
        self.assertLessEqual(float(limiter.run(loud).max()), 0.9)


if __name__ == "__main__":
    unittest.main()
