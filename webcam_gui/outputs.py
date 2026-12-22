import os
import queue
import shutil
import subprocess
import threading
import time
from pathlib import Path

import cv2
import numpy as np

HELPER = Path("/Applications/Gel.app/Contents/MacOS/helper")
FFMPEG = ([str(HELPER), "run"] if HELPER.exists() else []) + [shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"]
CODEC = "h264_videotoolbox"
RATE = 48000
FRAME_BYTES = 4


class Encoder:
    def __init__(self, target, w, h, fps, bitrate, live=False, vertical=False):
        self.fps, self.size = fps, (w, h)
        self.error = ""
        audio_read, self.audio_fd = os.pipe()
        command = [
            *FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{w}x{h}", "-r", str(fps), "-i", "pipe:0",
            "-probesize", "32", "-analyzeduration", "0",
            "-f", "s16le", "-ar", str(RATE), "-ac", "2", "-i", f"pipe:{audio_read}",
            "-map", "0:v", "-map", "1:a",
        ]
        if vertical and w > h:
            command += ["-vf", "crop=trunc(ih*9/16/2)*2:ih"]
        command += [
            "-c:v", CODEC, "-b:v", f"{bitrate}k", "-g", str(fps * 2),
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
        ]
        if live:
            command += ["-f", "flv", "-flvflags", "no_duration_filesize", "-flush_packets", "1", "pipe:1"]
        else:
            command += ["-movflags", "+hybrid_fragmented", target]
        self.process = subprocess.Popen(
            command, stdin=subprocess.PIPE, stderr=subprocess.PIPE, stdout=subprocess.PIPE if live else subprocess.DEVNULL,
            pass_fds=(audio_read,),
        )
        os.close(audio_read)
        self.relay = None
        if live:
            address_read, address_write = os.pipe()
            os.write(address_write, target.encode())
            os.close(address_write)
            self.relay = subprocess.Popen(
                [str(HELPER), "run", str(HELPER), "relay", str(address_read)],
                stdin=self.process.stdout, stderr=subprocess.PIPE, stdout=subprocess.DEVNULL, pass_fds=(address_read,),
            )
            os.close(address_read)
            self.process.stdout.close()
        self.video, self.audio = queue.Queue(maxsize=8), queue.Queue(maxsize=400)
        self.started = time.monotonic()
        self.frames = self.samples = 0
        self.closed = False
        for work, args in (
            (self._pump, (self.video, self.process.stdin.fileno())),
            (self._pump, (self.audio, self.audio_fd)),
            *((self._errors, (p,)) for p in (self.relay, self.process) if p),
        ):
            threading.Thread(target=work, args=args, daemon=True).start()

    def _pump(self, source, fd):
        broken = False
        while (item := source.get()) is not None:
            data, times = item
            view = memoryview(data).cast("B")
            for _ in range(times):
                sent = 0
                while sent < len(view) and not broken:
                    try:
                        sent += os.write(fd, view[sent:])
                    except OSError:
                        broken = True
        if source is self.audio:
            os.close(fd)
        else:
            try:
                self.process.stdin.close()
            except OSError:
                pass

    def _errors(self, process):
        for line in process.stderr:
            if process is self.relay or not (self.relay and self.error):
                self.error = line.decode(errors="replace").strip()

    @property
    def alive(self):
        return self.process.poll() is None

    def push_video(self, frame):
        due = int((time.monotonic() - self.started) * self.fps) + 1 - self.frames
        if due < 1 or self.closed:
            return
        w, h = self.size
        if frame.shape[:2] != (h, w):
            scale = min(w / frame.shape[1], h / frame.shape[0])
            small = cv2.resize(frame, (max(1, int(frame.shape[1] * scale)), max(1, int(frame.shape[0] * scale))))
            x, y = (w - small.shape[1]) // 2, (h - small.shape[0]) // 2
            frame = np.zeros((h, w, 4), np.uint8)
            frame[y:y + small.shape[0], x:x + small.shape[1]] = small
        try:
            self.video.put_nowait((frame, due))
            self.frames += due
        except queue.Full:
            pass

    def push_audio(self, pcm):
        due = int((time.monotonic() - self.started) * RATE) - self.samples
        have = len(pcm) // FRAME_BYTES
        if self.closed:
            return
        if due - have > RATE // 5:
            pcm = bytes((due - have) * FRAME_BYTES) + pcm
        try:
            self.audio.put_nowait((pcm, 1))
            self.samples += len(pcm) // FRAME_BYTES
        except queue.Full:
            pass

    def close(self):
        self.closed = True
        patience = 5 if self.relay else 20
        processes = [p for p in (self.relay, self.process) if p]
        for source in (self.video, self.audio):
            while True:
                try:
                    source.put(None, timeout=patience)
                    break
                except queue.Full:
                    for process in processes:
                        process.terminate()
        ok = True
        for process in reversed(processes):
            try:
                ok = process.wait(20) == 0 and ok
            except subprocess.TimeoutExpired:
                self.error, ok = "The encoder stopped responding.", False
                for other in processes:
                    other.terminate()
                try:
                    process.wait(5)
                except subprocess.TimeoutExpired:
                    process.kill()
        if not ok and not self.error:
            self.error = "The encoder stopped responding."
        return ok


def trim(source, start, end, target):
    video = cv2.VideoCapture(source, cv2.CAP_FFMPEG)
    rate = max(8000, int(video.get(cv2.CAP_PROP_BITRATE)))
    video.release()
    done = subprocess.run(
        [*FFMPEG, "-hide_banner", "-loglevel", "error", "-n", "-ss", str(start), "-to", str(end),
         "-i", source, "-c:v", CODEC, "-b:v", f"{rate}k", "-c:a", "aac", target],
        capture_output=True, text=True,
    )
    if done.returncode:
        raise RuntimeError(done.stderr.strip() or "Trim failed.")
