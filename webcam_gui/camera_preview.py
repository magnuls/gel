"""Live preview: a QThread grabs frames from the camera via OpenCV/AVFoundation."""

import cv2
from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtGui import QImage
from PyQt6.QtMultimedia import QMediaDevices


def find_capture_index(name_fragment: str = "W1") -> int:
    """Match the AVFoundation device index by name; OpenCV enumerates cameras
    in the same order as QMediaDevices."""
    for i, dev in enumerate(QMediaDevices.videoInputs()):
        if name_fragment.lower() in dev.description().lower():
            return i
    return 0


class PreviewThread(QThread):
    frame_ready = pyqtSignal(QImage)
    error = pyqtSignal(str)

    def __init__(self, capture_index: int, parent=None):
        super().__init__(parent)
        self._index = capture_index
        self._running = True

    def run(self):
        cap = cv2.VideoCapture(self._index, cv2.CAP_AVFOUNDATION)
        if not cap.isOpened():
            self.error.emit(
                "Could not open the camera — is it in use by another app, "
                "or missing camera permission?"
            )
            return
        try:
            while self._running:
                ok, frame = cap.read()
                if not ok:
                    self.msleep(50)
                    continue
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                h, w, _ = rgb.shape
                image = QImage(rgb.data, w, h, 3 * w, QImage.Format.Format_RGB888)
                self.frame_ready.emit(image.copy())
        finally:
            cap.release()

    def stop(self):
        self._running = False
        self.wait(2000)
