import sys

from PyQt6.QtCore import QCameraPermission, Qt
from PyQt6.QtGui import QImage, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QLabel,
    QMainWindow,
    QMessageBox,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .camera_preview import PreviewThread, find_capture_index
from .control_panel import ControlPanel
from .uvc_controls import UvcCamera, UvcError

CAMERA_NAME = "W1"


class MainWindow(QMainWindow):
    def __init__(self, camera: UvcCamera):
        super().__init__()
        self.setWindowTitle(f"Webcam Control — {CAMERA_NAME}")

        self._preview = QLabel("Starting preview…")
        self._preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._preview.setMinimumSize(480, 270)

        panel = ControlPanel(camera, self._set_status)
        scroll = QScrollArea()
        scroll.setWidget(panel)
        scroll.setWidgetResizable(True)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.addWidget(self._preview, stretch=1)
        layout.addWidget(scroll)
        self.setCentralWidget(central)
        self._set_status(f"Connected to {CAMERA_NAME}")
        self._thread = None

    def start_preview(self):
        self._thread = PreviewThread(find_capture_index(CAMERA_NAME))
        self._thread.frame_ready.connect(self._show_frame)
        self._thread.error.connect(self._set_status)
        self._thread.start()

    def _show_frame(self, image: QImage):
        pixmap = QPixmap.fromImage(image).scaled(
            self._preview.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._preview.setPixmap(pixmap)

    def _set_status(self, message: str):
        self.statusBar().showMessage(message)

    def preview_denied(self):
        self._preview.setText(
            "Camera permission denied.\nEnable it in System Settings → "
            "Privacy & Security → Camera, then relaunch."
        )

    def closeEvent(self, event):
        if self._thread is not None:
            self._thread.stop()
        super().closeEvent(event)


def main() -> int:
    app = QApplication(sys.argv)
    try:
        camera = UvcCamera()
        camera.list_controls()  # fail fast if the camera is unplugged
    except UvcError as e:
        QMessageBox.critical(None, "Webcam Control", str(e))
        return 1
    window = MainWindow(camera)
    window.resize(720, 780)
    window.show()

    # macOS requires the camera-permission prompt to run on the main thread,
    # so the preview thread only starts once permission is granted.
    permission = QCameraPermission()
    status = app.checkPermission(permission)
    if status == Qt.PermissionStatus.Granted:
        window.start_preview()
    else:

        def on_permission(result):
            if app.checkPermission(permission) == Qt.PermissionStatus.Granted:
                window.start_preview()
            else:
                window.preview_denied()

        app.requestPermission(permission, on_permission)
    return app.exec()
