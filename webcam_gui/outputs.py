import os
import queue
import shutil
import subprocess
import threading
import time

FFMPEG = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
RATE = 48000
FRAME_BYTES = 4


class Encoder:
    def __init__(self, target, w, h, fps, bitrate, live=False, vertical=False, secret=""):
        self.target, self.live, self.fps, self.secret = target, live, fps, secret
        self.error = ""
        audio_read, self.audio_fd = os.pipe()
        command = [
            FFMPEG, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{w}x{h}", "-r", str(fps), "-i", "pipe:0",
            "-probesize", "32", "-analyzeduration", "0",
            "-f", "s16le", "-ar", str(RATE), "-ac", "2", "-i", f"pipe:{audio_read}",
            "-map", "0:v", "-map", "1:a",
        ]
        if vertical and w > h:
            command += ["-vf", "crop=trunc(ih*9/16/2)*2:ih"]
        command += [
            "-c:v", "h264_videotoolbox", "-b:v", f"{bitrate}k", "-g", str(fps * 2),
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
        ]
        command += ["-f", "flv", target] if live else ["-movflags", "+faststart", target]
        self.process = subprocess.Popen(
            command, stdin=subprocess.PIPE, stderr=subprocess.PIPE, stdout=subprocess.DEVNULL,
            pass_fds=(audio_read,),
        )
        os.close(audio_read)
        self.video, self.audio = queue.Queue(maxsize=8), queue.Queue(maxsize=400)
        self.started = time.monotonic()
        self.frames = self.samples = 0
        self.closed = False
        self.threads = [
            threading.Thread(target=self._pump, args=(self.video, self.process.stdin.fileno()), daemon=True),
            threading.Thread(target=self._pump, args=(self.audio, self.audio_fd), daemon=True),
            threading.Thread(target=self._errors, daemon=True),
        ]
        for thread in self.threads:
            thread.start()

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

    def _errors(self):
        for line in self.process.stderr:
            text = line.decode(errors="replace").strip()
            self.error = text.replace(self.secret, "[key]") if self.secret else text

    @property
    def alive(self):
        return self.process.poll() is None

    def push_video(self, frame):
        due = int((time.monotonic() - self.started) * self.fps) + 1 - self.frames
        if due < 1 or self.closed:
            return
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
        for source in (self.video, self.audio):
            while True:
                try:
                    source.put(None, timeout=5)
                    break
                except queue.Full:
                    if not self.alive:
                        source.get_nowait()
        try:
            self.process.wait(20)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.error = "The encoder stopped responding."
        return self.process.returncode == 0


def trim(source, start, end, target):
    done = subprocess.run(
        [FFMPEG, "-hide_banner", "-loglevel", "error", "-n", "-ss", str(start), "-to", str(end),
         "-i", source, "-c:v", "h264_videotoolbox", "-b:v", "8000k", "-c:a", "aac", target],
        capture_output=True, text=True,
    )
    if done.returncode:
        raise RuntimeError(done.stderr.strip() or "Trim failed.")
