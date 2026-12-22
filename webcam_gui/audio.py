import time
import wave

import AVFoundation
import numpy as np
import objc
import CoreMedia
import ScreenCaptureKit as SCK
from Foundation import NSObject
from PyQt6.QtCore import QObject, Qt, QTimer
from PyQt6.QtMultimedia import QAudio, QAudioFormat, QAudioSink, QAudioSource, QMediaDevices

RATE = 48000
N = 1024
HOP = N // 2
WINDOW = np.sqrt(np.hanning(N + 1)[:N]).astype(np.float32)[:, None]
FREQS = np.fft.rfftfreq(N, 1 / RATE)
BANDS = ((100, 1.2), (500, 1.2), (2500, 1.2), (9000, 1.2))


def eq_gain(levels):
    octaves = np.log2(np.maximum(FREQS, 20))
    db = np.zeros_like(FREQS)
    for (center, width), level in zip(BANDS, levels):
        db += level * np.exp(-(((octaves - np.log2(center)) / width) ** 2))
    return (10 ** (db / 20))[:, None].astype(np.float32)


class Spectral:
    def __init__(self):
        self.pending = np.zeros((0, 2), np.float32)
        self.history = np.zeros((HOP, 2), np.float32)
        self.tail = np.zeros((HOP, 2), np.float32)
        self.ready = np.zeros((HOP, 2), np.float32)
        self.floor = None
        self.gate = np.ones((len(FREQS), 1), np.float32)

    def denoise(self, spectrum):
        level = np.abs(spectrum).mean(1, keepdims=True)
        if self.floor is None:
            self.floor = level.copy()
        rising = level > self.floor
        self.floor = np.where(rising, self.floor * 1.004 + 1e-7, self.floor * 0.9 + level * 0.1)
        goal = np.clip((level / (self.floor * 2.5 + 1e-7) - 1) / 2, 0.06, 1)
        self.gate += (goal - self.gate) * np.where(goal > self.gate, 0.6, 0.15)
        return spectrum * self.gate

    def run(self, block, change):
        self.pending = np.concatenate([self.pending, block])
        out = [self.ready]
        while len(self.pending) >= HOP:
            hop, self.pending = self.pending[:HOP], self.pending[HOP:]
            spectrum = np.fft.rfft(np.concatenate([self.history, hop]) * WINDOW, axis=0)
            self.history = hop
            wave_ = np.fft.irfft(change(self, spectrum), N, axis=0).astype(np.float32) * WINDOW
            out.append(wave_[:HOP] + self.tail)
            self.tail = wave_[HOP:]
        joined = np.concatenate(out)
        n = min(len(block), len(joined))
        self.ready = joined[n:]
        return joined[:n] if n == len(block) else np.concatenate([np.zeros((len(block) - n, 2), np.float32), joined[:n]])


class Limiter:
    def __init__(self, ceiling=0.89):
        self.ceiling, self.gain = ceiling, 1.0

    def run(self, block):
        if not len(block):
            return block
        goal = min(1.0, self.ceiling / max(float(np.abs(block).max()), 1e-6))
        if goal >= self.gain:
            goal = self.gain + (goal - self.gain) * 0.08
            ramp = np.linspace(self.gain, goal, len(block), dtype=np.float32)
        else:
            ramp = np.full(len(block), goal, np.float32)
        self.gain = goal
        return block * ramp[:, None]


class Track:
    def __init__(self, info):
        self.info = info
        self.buffer = np.zeros((0, 2), np.float32)
        self.spectral = Spectral()
        self.level = 0.0
        self.error = ""
        self.file = None
        self.delay = -1

    def feed(self, block):
        self.buffer = np.concatenate([self.buffer, block])[-RATE * 2:]

    def pull(self, n):
        delay = int(self.info.get("delay", 0) * RATE / 1000)
        if delay != self.delay:
            self.buffer = np.concatenate([np.zeros((max(0, delay - max(self.delay, 0)), 2), np.float32), self.buffer])
            self.delay = delay
        excess = len(self.buffer) - delay - n - RATE // 5
        if excess > 0:
            self.buffer = self.buffer[excess:]
        if len(self.buffer) < n:
            block, self.buffer = self.buffer, self.buffer[:0]
            block = np.concatenate([block, np.zeros((n - len(block), 2), np.float32)])
        else:
            block, self.buffer = self.buffer[:n], self.buffer[n:]
        if self.info.get("denoise"):
            block = self.spectral.run(block, Spectral.denoise)
        block = block * (0 if self.info.get("mute") else self.info.get("volume", 100) / 100)
        self.level = max(float(np.abs(block).max()) if n else 0, self.level * 0.85)
        return block


class Microphone(Track):
    def __init__(self, info):
        super().__init__(info)
        self.source = None
        self.open()

    @property
    def working(self):
        return self.source is not None and self.source.state() != QAudio.State.StoppedState

    def open(self):
        self.stop()
        self.source, self.error = None, ""
        device = next((d for d in QMediaDevices.audioInputs() if d.description() == self.info["name"]), None)
        if AVFoundation.AVCaptureDevice.authorizationStatusForMediaType_(AVFoundation.AVMediaTypeAudio) != 3:
            self.error = "Turn on Gel in Privacy & Security, Microphone, then reopen"
            return
        if device is None:
            self.error = "Not connected"
            return
        self.format = QAudioFormat()
        self.format.setSampleRate(RATE)
        self.format.setSampleFormat(QAudioFormat.SampleFormat.Float)
        self.format.setChannelCount(2 if device.maximumChannelCount() > 1 else 1)
        if not device.isFormatSupported(self.format):
            self.format = device.preferredFormat()
            self.format.setSampleFormat(QAudioFormat.SampleFormat.Float)
        self.source = QAudioSource(device, self.format)
        self.io = self.source.start()
        if self.io is None:
            self.error = "Could not open"
            return
        self.io.readyRead.connect(self.read)

    def read(self):
        data = np.frombuffer(bytes(self.io.readAll()), np.float32)
        channels = self.format.channelCount()
        data = data[: len(data) // channels * channels].reshape(-1, channels)
        data = np.repeat(data, 2, axis=1) if channels == 1 else data[:, :2]
        rate = self.format.sampleRate()
        if rate != RATE and len(data):
            spots = np.arange(0, len(data), rate / RATE)
            data = np.stack([np.interp(spots, np.arange(len(data)), data[:, c]) for c in (0, 1)], 1)
        self.feed(data.astype(np.float32))

    def stop(self):
        if self.source:
            self.source.stop()


class StreamOutput(NSObject, protocols=[objc.protocolNamed("SCStreamOutput")]):
    def stream_didOutputSampleBuffer_ofType_(self, stream, sample, kind):
        if kind != SCK.SCStreamOutputTypeAudio:
            return
        block = CoreMedia.CMSampleBufferGetDataBuffer(sample)
        if block is None:
            return
        length = CoreMedia.CMBlockBufferGetDataLength(block)
        status, data = CoreMedia.CMBlockBufferCopyDataBytes(block, 0, length, None)
        if status == 0:
            planes = np.frombuffer(bytes(data), np.float32).reshape(2, -1)
            self.track.arrived.append(planes.T.copy())


class ComputerSound(Track):
    def __init__(self, info):
        super().__init__(info)
        self.arrived, self.stream, self.stopped = [], None, False
        self.error = "Starting"
        SCK.SCShareableContent.getShareableContentWithCompletionHandler_(self.begin)

    def begin(self, content, error):
        if error is not None or not content.displays():
            self.error = "Allow Screen & System Audio Recording in Privacy & Security"
            return
        display = content.displays()[0]
        if self.info["kind"] == "app":
            apps = [a for a in content.applications() if a.applicationName() == self.info["name"]]
            if not apps:
                self.error = "App is not open"
                return
            chosen = SCK.SCContentFilter.alloc().initWithDisplay_includingApplications_exceptingWindows_(display, apps, [])
        else:
            chosen = SCK.SCContentFilter.alloc().initWithDisplay_excludingWindows_(display, [])
        setup = SCK.SCStreamConfiguration.alloc().init()
        setup.setCapturesAudio_(True)
        setup.setSampleRate_(RATE)
        setup.setChannelCount_(2)
        setup.setExcludesCurrentProcessAudio_(True)
        setup.setWidth_(2)
        setup.setHeight_(2)
        self.output = StreamOutput.alloc().init()
        self.output.track = self
        self.stream = SCK.SCStream.alloc().initWithFilter_configuration_delegate_(chosen, setup, None)
        self.stream.addStreamOutput_type_sampleHandlerQueue_error_(self.output, SCK.SCStreamOutputTypeAudio, None, None)
        self.stream.startCaptureWithCompletionHandler_(self.begun)

    def begun(self, error):
        self.error = str(error.localizedDescription()) if error is not None else ""
        if self.stopped:
            self.stop()

    def pull(self, n):
        while self.arrived:
            self.feed(self.arrived.pop(0))
        return super().pull(n)

    def stop(self):
        self.stopped = True
        if self.stream is not None:
            self.stream.stopCaptureWithCompletionHandler_(lambda error: None)


class Mixer(QObject):
    def __init__(self, store, engine):
        super().__init__()
        self.store, self.engine = store, engine
        self.tracks = {}
        self.listening = False
        self.spectral, self.limiter = Spectral(), Limiter()
        self.level = 0.0
        self.sink = self.sink_io = None
        self.sink_name = ""
        self.clock, self.done = time.monotonic(), 0
        self.timer = QTimer(self, interval=20)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        store.changed.connect(self.sync)
        self.devices = QMediaDevices(self)
        self.devices.audioInputsChanged.connect(self.plugged)
        self.sync("audio")

    def plugged(self):
        names = [d.description() for d in QMediaDevices.audioInputs()]
        for track in self.tracks.values():
            if isinstance(track, Microphone) and not (track.working and track.info["name"] in names):
                track.open()

    def sync(self, path):
        if not path.startswith(("audio", "wants")):
            return
        config = self.store.data["audio"]
        active = self.listening or bool(self.engine.wants & {"record", "live"}) or bool(self.engine.wants and config["monitor"])
        needed = {(t["kind"], t["name"]): t for t in config["tracks"]} if active else {}
        for key in [k for k in self.tracks if k not in needed]:
            self.tracks.pop(key).stop()
        for key, info in needed.items():
            if key in self.tracks:
                self.tracks[key].info = info
            else:
                self.tracks[key] = Microphone(info) if info["kind"] == "microphone" else ComputerSound(info)
        name = config["monitor"] if active else ""
        if name != self.sink_name:
            if self.sink:
                self.sink.stop()
            self.sink = self.sink_io = None
            self.sink_name = name
            device = next((d for d in QMediaDevices.audioOutputs() if d.description() == name), None)
            if device:
                form = QAudioFormat()
                form.setSampleRate(RATE)
                form.setChannelCount(2)
                form.setSampleFormat(QAudioFormat.SampleFormat.Int16)
                self.sink = QAudioSink(device, form)
                self.sink.setBufferSize(RATE * 4 // 5)
                self.sink_io = self.sink.start()
        if active and not self.timer.isActive():
            self.clock, self.done = time.monotonic(), 0
            self.timer.start()
        elif not active:
            self.timer.stop()

    def listen(self, on):
        self.listening = on
        self.sync("audio")

    def tick(self):
        n = int((time.monotonic() - self.clock) * RATE) - self.done
        if n <= 0:
            return
        if n > RATE:
            self.done += n - RATE
            n = RATE
        self.done += n
        config = self.store.data["audio"]
        mix = np.zeros((n, 2), np.float32)
        for track in list(self.tracks.values()):
            block = track.pull(n)
            if self.engine.paused:
                block[:] = 0
            if track.file:
                track.file.writeframes(self.pcm(block))
            mix += block
        if any(config["eq"]):
            gain = eq_gain(config["eq"])
            mix = self.spectral.run(mix, lambda s, spectrum: spectrum * gain)
        if self.engine.paused:
            mix[:] = 0
        if config["limiter"]:
            mix = self.limiter.run(mix)
        self.level = max(float(np.abs(mix).max()), self.level * 0.85)
        pcm = self.pcm(mix)
        self.engine.push_audio(pcm)
        if self.sink_io is not None:
            self.sink_io.write(pcm)

    @staticmethod
    def pcm(block):
        return (np.clip(block, -1, 1) * 32767).astype("<i2").tobytes()

    def separate(self, folder):
        for (kind, name), track in self.tracks.items():
            safe = "".join(c if c.isalnum() or c in " -()" else "_" for c in name)
            track.file = wave.open(str(folder / f"{safe}.wav"), "wb")
            track.file.setnchannels(2)
            track.file.setsampwidth(2)
            track.file.setframerate(RATE)

    def join(self):
        for track in self.tracks.values():
            if track.file:
                track.file.close()
                track.file = None

    def stop(self):
        self.timer.stop()
        self.join()
        for track in self.tracks.values():
            track.stop()
        if self.sink:
            self.sink.stop()
