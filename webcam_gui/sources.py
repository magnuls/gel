import time

import objc
from Foundation import NSURL, NSURLRequest
from PyQt6.QtCore import QObject, QTimer
from PyQt6.QtGui import QGuiApplication, QImage
from PyQt6.QtMultimedia import QMediaCaptureSession, QScreenCapture, QVideoSink, QWindowCapture
import Quartz
import WebKit


class ScreenSource:
    def __init__(self, title):
        self.image, self.stamp = None, 0
        self.session, self.sink = QMediaCaptureSession(), QVideoSink()
        self.session.setVideoSink(self.sink)
        self.sink.videoFrameChanged.connect(self.receive)
        windows = {w.description(): w for w in QWindowCapture.capturableWindows()} if title else {}
        if title:
            self.capture = QWindowCapture()
            if title in windows:
                self.capture.setWindow(windows[title])
            self.session.setWindowCapture(self.capture)
        else:
            self.capture = QScreenCapture()
            self.capture.setScreen(QGuiApplication.primaryScreen())
            self.session.setScreenCapture(self.capture)
        self.capture.start()

    def receive(self, frame):
        if time.monotonic() - self.stamp > 1 / 20 and frame.isValid():
            self.stamp = time.monotonic()
            self.image = frame.toImage().convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)

    @property
    def error(self):
        return self.capture.errorString()

    def stop(self):
        self.capture.stop()


class WebSource:
    def __init__(self, url):
        self.image, self.error, self.busy = None, "", False
        self.view = WebKit.WKWebView.alloc().initWithFrame_configuration_(
            Quartz.CGRectMake(0, 0, 1280, 720), WebKit.WKWebViewConfiguration.alloc().init()
        )
        self.view.setValue_forKey_(False, "drawsBackground")
        address = url if "://" in url else "https://" + url
        self.view.loadRequest_(NSURLRequest.requestWithURL_(NSURL.URLWithString_(address)))
        self.timer = QTimer(interval=200)
        self.timer.timeout.connect(self.shoot)
        self.timer.start()

    def shoot(self):
        if self.busy:
            return
        self.busy = True

        def done(image, error):
            self.busy = False
            if image is not None:
                self.image = QImage.fromData(bytes(image.TIFFRepresentation())).convertToFormat(
                    QImage.Format.Format_ARGB32_Premultiplied
                )

        self.view.takeSnapshotWithConfiguration_completionHandler_(None, done)

    def stop(self):
        self.timer.stop()
        self.view.stopLoading()


class Sources(QObject):
    def __init__(self, store, engine):
        super().__init__()
        self.store, self.engine, self.live = store, engine, {}
        store.changed.connect(self.sync)
        self.sync()

    def sync(self, path="scenes"):
        if not path.startswith(("scene", "wants")):
            return
        needed = {}
        if self.engine.wants:
            for layer in self.store.scene["layers"]:
                if layer["kind"] in ("screen", "window", "web") and not layer["hidden"]:
                    if layer["kind"] == "screen" or layer["path"]:
                        needed[layer["kind"], layer["path"]] = layer
        for key in [k for k in self.live if k not in needed]:
            self.live.pop(key).stop()
        for kind, path in needed:
            if (kind, path) not in self.live:
                self.live[kind, path] = WebSource(path) if kind == "web" else ScreenSource(path if kind == "window" else "")

    def image(self, layer):
        source = self.live.get((layer["kind"], layer["path"]))
        return source.image if source else None
