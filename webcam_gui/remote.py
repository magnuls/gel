import ctypes
import json
import os
import sys

from PyQt6.QtCore import QObject
from PyQt6.QtNetwork import QLocalServer, QLocalSocket

ADDRESS = f"webcam-control-{os.getuid()}"
HELP = """Usage: ./run.sh ctl COMMAND

  status              Show what is running
  show                Open the window
  record              Start or stop recording
  pause               Pause or resume the picture
  camera              Turn the virtual camera on or off
  live                Start or stop streaming
  scene NAME          Switch scene
  filter NAME         Switch filter
  profile NAME        Switch size and frame rate
  set PATH VALUE      Change a setting, such as: set look.warmth 20
"""


def send(command, wait=3000):
    socket = QLocalSocket()
    socket.connectToServer(ADDRESS)
    if not socket.waitForConnected(500):
        return None
    socket.write(json.dumps(command).encode() + b"\n")
    socket.waitForBytesWritten(1000)
    data = b""
    while not data.endswith(b"\n") and socket.waitForReadyRead(wait):
        data += bytes(socket.readAll())
    return data.decode().strip()


def command_line(args):
    if not args or args[0] in ("help", "-h", "--help"):
        print(HELP)
        return 0
    reply = send(args)
    if reply is None:
        print("Webcam Control is not running. Open it first.", file=sys.stderr)
        return 1
    print(reply)
    return 1 if reply.startswith("Error") else 0


class Remote(QObject):
    def __init__(self, handler):
        super().__init__()
        self.handler = handler
        QLocalServer.removeServer(ADDRESS)
        self.server = QLocalServer()
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.newConnection.connect(self.accept)
        self.server.listen(ADDRESS)

    def accept(self):
        socket = self.server.nextPendingConnection()

        def read():
            if not socket.canReadLine():
                return
            try:
                reply = self.handler(json.loads(bytes(socket.readLine())))
            except (ValueError, KeyError, IndexError, TypeError) as e:
                reply = f"Error: {e}"
            socket.write((reply or "OK").replace("\n", " ").encode() + b"\n")
            socket.flush()
            socket.disconnectFromServer()

        socket.readyRead.connect(read)
        read()


class EventType(ctypes.Structure):
    _fields_ = [("kind", ctypes.c_uint32), ("number", ctypes.c_uint32)]


class HotKeyID(ctypes.Structure):
    _fields_ = [("signature", ctypes.c_uint32), ("id", ctypes.c_uint32)]


HANDLER = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
CONTROL_OPTION_COMMAND = 0x1000 | 0x0800 | 0x0100


class HotKeys:
    def __init__(self, actions):
        self.carbon = ctypes.CDLL("/System/Library/Frameworks/Carbon.framework/Carbon")
        self.carbon.GetApplicationEventTarget.restype = ctypes.c_void_p
        target = ctypes.c_void_p(self.carbon.GetApplicationEventTarget())
        self.calls = [call for _, call in actions]
        self.callback = HANDLER(self.pressed)
        kind = EventType(0x6B657962, 5)
        self.carbon.InstallEventHandler(target, self.callback, 1, ctypes.byref(kind), None, None)
        self.failed = []
        for number, (code, _) in enumerate(actions):
            ref = ctypes.c_void_p()
            status = self.carbon.RegisterEventHotKey(
                code, CONTROL_OPTION_COMMAND, HotKeyID(0x57434D31, number), target, 0, ctypes.byref(ref)
            )
            if status:
                self.failed.append(code)

    def pressed(self, _, event, __):
        found = HotKeyID()
        self.carbon.GetEventParameter(
            ctypes.c_void_p(event), 0x2D2D2D2D, 0x686B6964, None, ctypes.sizeof(found), None, ctypes.byref(found)
        )
        if found.id < len(self.calls):
            self.calls[found.id]()
        return 0
