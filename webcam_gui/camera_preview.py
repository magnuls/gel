import threading
import time

import AVFoundation
import cv2


def cameras():
    found = list(AVFoundation.AVCaptureDevice.devicesWithMediaType_(AVFoundation.AVMediaTypeVideo) or [])
    found += list(AVFoundation.AVCaptureDevice.devicesWithMediaType_(AVFoundation.AVMediaTypeMuxed) or [])
    return [str(d.localizedName()) for d in sorted(found, key=lambda d: str(d.uniqueID()))]


def find_capture_index(name):
    names = cameras()
    return names.index(name) if name in names else None


class Capture(threading.Thread):
    def __init__(self, name, width, height, fps):
        super().__init__(daemon=True)
        self.camera, self.size = name, (width, height, fps)
        self.latest, self.error = None, ""
        self.running = True
        self.start()

    def run(self):
        while self.running:
            index = find_capture_index(self.camera)
            if index is None:
                self.error = f"{self.camera} is not connected."
                self.latest = None
                time.sleep(1)
                continue
            cap = cv2.VideoCapture(index, cv2.CAP_AVFOUNDATION)
            width, height, fps = self.size
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, max(width, height))
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, min(width, height))
            cap.set(cv2.CAP_PROP_FPS, fps)
            last = time.monotonic()
            while self.running and cap.isOpened() and time.monotonic() - last < 3:
                ok, frame = cap.read()
                if ok:
                    self.latest, self.error, last = frame, "", time.monotonic()
                else:
                    time.sleep(0.01)
            cap.release()
            if self.running:
                self.latest = None
                self.error = f"No picture from {self.camera}. Check that it is plugged in and allowed in Privacy & Security, Camera."
                time.sleep(1)

    def stop(self):
        self.running = False
