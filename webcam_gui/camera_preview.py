import threading
import time

import AVFoundation
import CoreMedia
import libdispatch
import objc
import Quartz
from Foundation import NSObject

VIDEO = AVFoundation.AVMediaTypeVideo
NV12 = 875704438


def devices():
    return list(AVFoundation.AVCaptureDevice.devicesWithMediaType_(VIDEO) or [])


def cameras():
    return [str(d.localizedName()) for d in devices()]


def best_format(device, width, height, fps):
    def score(form):
        size = CoreMedia.CMVideoFormatDescriptionGetDimensions(form.formatDescription())
        rate = max(r.maxFrameRate() for r in form.videoSupportedFrameRateRanges())
        return abs(size.width - max(width, height)) + abs(size.height - min(width, height)), rate < fps - 1, abs(rate - fps)

    return min(device.formats(), key=score)


class Receiver(NSObject, protocols=[objc.protocolNamed("AVCaptureVideoDataOutputSampleBufferDelegate")]):
    def captureOutput_didOutputSampleBuffer_fromConnection_(self, output, sample, connection):
        pixels = CoreMedia.CMSampleBufferGetImageBuffer(sample)
        if pixels is not None:
            self.capture.latest = Quartz.CIImage.imageWithCVPixelBuffer_(pixels)
            self.capture.error = ""
            self.capture.stamp = time.monotonic()


class Capture(threading.Thread):
    def __init__(self, name, width, height, fps):
        super().__init__(daemon=True)
        self.camera, self.size = name, (width, height, fps)
        self.latest, self.error, self.stamp = None, "", 0.0
        self.done = threading.Event()
        self.start()

    def open(self, device):
        session = AVFoundation.AVCaptureSession.alloc().init()
        source, error = AVFoundation.AVCaptureDeviceInput.deviceInputWithDevice_error_(device, None)
        if source is None:
            self.error = str(error.localizedDescription())
            return None
        output = AVFoundation.AVCaptureVideoDataOutput.alloc().init()
        output.setAlwaysDiscardsLateVideoFrames_(True)
        output.setVideoSettings_({Quartz.kCVPixelBufferPixelFormatTypeKey: NV12})
        self.receiver = Receiver.alloc().init()
        self.receiver.capture = self
        output.setSampleBufferDelegate_queue_(self.receiver, libdispatch.dispatch_queue_create(b"camera", None))
        session.addInput_(source)
        session.addOutput_(output)
        locked, _ = device.lockForConfiguration_(None)
        if locked:
            form = best_format(device, *self.size)
            device.setActiveFormat_(form)
            rate = min(self.size[2], max(r.maxFrameRate() for r in form.videoSupportedFrameRateRanges()))
            near = min(form.videoSupportedFrameRateRanges(), key=lambda r: abs(r.maxFrameRate() - rate))
            device.setActiveVideoMinFrameDuration_(near.minFrameDuration())
        session.startRunning()
        if locked:
            device.unlockForConfiguration()
        return session

    def run(self):
        while not self.done.is_set():
            with objc.autorelease_pool():
                device = next((d for d in devices() if str(d.localizedName()) == self.camera), None)
                session = self.open(device) if device else None
                self.stamp = time.monotonic()
                while session and not self.done.wait(0.2) and time.monotonic() - self.stamp < 3:
                    pass
                if session:
                    session.stopRunning()
                self.latest = None
                if device is None:
                    self.error = f"{self.camera} is not connected."
                elif session:
                    self.error = f"No picture from {self.camera}. Check that it is plugged in and allowed in Privacy & Security, Camera."
            self.done.wait(1)

    def stop(self):
        self.done.set()
