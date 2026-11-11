"""Control panel: one row per UVC control the camera reports, built at runtime."""

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGridLayout,
    QLabel,
    QPushButton,
    QWidget,
)

from .theme import GelSlider
from .uvc_controls import AE_APERTURE_PRIORITY, AE_MANUAL, UvcCamera, UvcError

LABELS = {
    "exposure-time-abs": "Exposure time",
    "gain": "Gain",
    "brightness": "Brightness",
    "contrast": "Contrast",
    "saturation": "Saturation",
    "sharpness": "Sharpness",
    "white-balance-temp": "White balance (K)",
    "gamma": "Gamma",
    "hue": "Hue",
    "backlight-compensation": "Backlight compensation",
}

# Order sliders sensibly; anything the camera reports beyond this list is appended.
PREFERRED_ORDER = list(LABELS)

POWER_LINE_OPTIONS = ["Disabled", "50 Hz", "60 Hz"]
DEBOUNCE_MS = 50


class ControlPanel(QWidget):
    def __init__(self, camera: UvcCamera, status_cb, parent=None):
        super().__init__(parent)
        self._cam = camera
        self._status = status_cb
        self._sliders: dict[str, tuple[GelSlider, QLabel]] = {}
        self._debounce: dict[str, QTimer] = {}
        self._pending: dict[str, int] = {}

        controls = set(camera.list_controls())
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setColumnStretch(1, 1)
        row = 0

        self._ae_check = None
        if "auto-exposure-mode" in controls:
            self._ae_check = QCheckBox("Auto exposure")
            self._ae_check.toggled.connect(self._on_auto_exposure)
            grid.addWidget(self._ae_check, row, 0, 1, 3)
            row += 1

        self._awb_check = None
        if "auto-white-balance-temp" in controls:
            self._awb_check = QCheckBox("Auto white balance")
            self._awb_check.toggled.connect(self._on_auto_wb)
            grid.addWidget(self._awb_check, row, 0, 1, 3)
            row += 1

        slider_controls = [c for c in PREFERRED_ORDER if c in controls]
        slider_controls += sorted(
            controls
            - set(slider_controls)
            - {"auto-exposure-mode", "auto-white-balance-temp", "power-line-frequency"}
        )
        for name in slider_controls:
            row = self._add_slider_row(grid, row, name)

        self._plf_combo = None
        if "power-line-frequency" in controls:
            grid.addWidget(QLabel("Power line frequency"), row, 0)
            self._plf_combo = QComboBox()
            self._plf_combo.addItems(POWER_LINE_OPTIONS)
            self._plf_combo.currentIndexChanged.connect(
                lambda idx: self._set("power-line-frequency", idx)
            )
            grid.addWidget(self._plf_combo, row, 1, 1, 2)
            row += 1

        reset = QPushButton("Reset to defaults")
        reset.clicked.connect(self._on_reset)
        grid.addWidget(reset, row, 0, 1, 3)

        self.refresh()

    def _add_slider_row(self, grid, row, name) -> int:
        try:
            info = self._cam.get_info(name)
        except UvcError as e:
            self._status(str(e))
            return row
        if info.minimum is None or info.maximum is None:
            return row
        grid.addWidget(QLabel(LABELS.get(name, name)), row, 0)
        slider = GelSlider(name)
        slider.setAccessibleName(LABELS.get(name, name))
        slider.setRange(info.minimum, info.maximum)
        slider.setSingleStep(info.step or 1)
        value_label = QLabel()
        value_label.setMinimumWidth(48)
        value_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        slider.valueChanged.connect(
            lambda v, n=name, lbl=value_label: self._on_slider(n, v, lbl)
        )
        grid.addWidget(slider, row, 1)
        grid.addWidget(value_label, row, 2)
        self._sliders[name] = (slider, value_label)

        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(DEBOUNCE_MS)
        timer.timeout.connect(lambda n=name: self._flush(n))
        self._debounce[name] = timer
        return row + 1

    # -- writes ------------------------------------------------------------

    def _on_slider(self, name: str, value: int, label: QLabel):
        label.setText(str(value))
        self._pending[name] = value
        self._debounce[name].start()

    def _flush(self, name: str):
        if name in self._pending:
            self._set(name, self._pending.pop(name))

    def _set(self, name: str, value: int):
        try:
            self._cam.set(name, value)
            self._status("")
        except UvcError as e:
            self._status(str(e))

    def _on_auto_exposure(self, checked: bool):
        self._set(
            "auto-exposure-mode", AE_APERTURE_PRIORITY if checked else AE_MANUAL
        )
        self._set_slider_enabled("exposure-time-abs", not checked)
        if not checked:
            self._sync_slider("exposure-time-abs")

    def _on_auto_wb(self, checked: bool):
        self._set("auto-white-balance-temp", 1 if checked else 0)
        self._set_slider_enabled("white-balance-temp", not checked)
        if not checked:
            self._sync_slider("white-balance-temp")

    def _on_reset(self):
        try:
            self._cam.reset_all()
            self._status("Controls reset to defaults")
        except UvcError as e:
            self._status(str(e))
        self.refresh()

    # -- reads -------------------------------------------------------------

    def _set_slider_enabled(self, name: str, enabled: bool):
        if name in self._sliders:
            self._sliders[name][0].setEnabled(enabled)

    def _sync_slider(self, name: str):
        if name not in self._sliders:
            return
        try:
            value = self._cam.get(name)
        except UvcError as e:
            self._status(str(e))
            return
        slider, label = self._sliders[name]
        slider.blockSignals(True)
        slider.setValue(value)
        slider.blockSignals(False)
        label.setText(str(value))

    def refresh(self):
        """Pull every control's current value from the camera into the UI."""
        for name in self._sliders:
            self._sync_slider(name)
        if self._ae_check is not None:
            try:
                mode = self._cam.get("auto-exposure-mode")
                auto = mode != AE_MANUAL
                self._ae_check.blockSignals(True)
                self._ae_check.setChecked(auto)
                self._ae_check.blockSignals(False)
                self._set_slider_enabled("exposure-time-abs", not auto)
            except UvcError as e:
                self._status(str(e))
        if self._awb_check is not None:
            try:
                auto = bool(self._cam.get("auto-white-balance-temp"))
                self._awb_check.blockSignals(True)
                self._awb_check.setChecked(auto)
                self._awb_check.blockSignals(False)
                self._set_slider_enabled("white-balance-temp", not auto)
            except UvcError as e:
                self._status(str(e))
        if self._plf_combo is not None:
            try:
                idx = self._cam.get("power-line-frequency")
                self._plf_combo.blockSignals(True)
                self._plf_combo.setCurrentIndex(idx)
                self._plf_combo.blockSignals(False)
            except UvcError as e:
                self._status(str(e))
