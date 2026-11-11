"""Backend for reading/writing UVC camera controls via the vendored uvc-util CLI.

OpenCV's AVFoundation backend on macOS ignores exposure/gain property sets,
so all control traffic goes through uvc-util (IOKit), which works while the
camera is streaming.
"""

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

UVC_UTIL = Path(__file__).resolve().parent.parent / "vendor" / "uvc-util"

# The W1 webcam. Change (or set to None to use the first UVC device found)
# if you swap cameras.
VENDOR_PRODUCT = "0x32e6:0x9228"

# UVC auto-exposure-mode is a bitmap, not a range.
AE_MANUAL = 1
AE_APERTURE_PRIORITY = 8


class UvcError(RuntimeError):
    pass


@dataclass
class ControlInfo:
    name: str
    minimum: int | None
    maximum: int | None
    step: int | None
    default: int | None
    current: int | None


def find_vendor_product(name: str) -> str | None:
    if not UVC_UTIL.exists():
        return None
    out = subprocess.run([str(UVC_UTIL), "-d"], capture_output=True, text=True, timeout=5).stdout
    for line in out.splitlines():
        m = re.match(r"\d+\s+(0x\w+:0x\w+)\s+\S+\s+\S+\s+(.+)$", line.strip())
        if m and m.group(2).strip() == name:
            return m.group(1)
    return None


class UvcCamera:
    def __init__(self, vendor_product: str | None = VENDOR_PRODUCT):
        if not UVC_UTIL.exists():
            raise UvcError(
                f"uvc-util binary not found at {UVC_UTIL} — see README for the build step"
            )
        self._target = (
            ["-V", vendor_product] if vendor_product else ["-I", "0"]
        )

    def _run(self, *args: str) -> str:
        result = subprocess.run(
            [str(UVC_UTIL), *self._target, *args],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode != 0:
            msg = (result.stderr or result.stdout).strip() or "unknown error"
            raise UvcError(f"uvc-util {' '.join(args)}: {msg}")
        return result.stdout

    def list_controls(self) -> list[str]:
        out = self._run("-c")
        return [
            line.strip()
            for line in out.splitlines()
            if line.startswith("  ") and line.strip()
        ]

    def get_info(self, name: str) -> ControlInfo:
        out = self._run("-S", name)
        fields = {}
        for key in ("minimum", "maximum", "step-size", "default-value", "current-value"):
            m = re.search(rf"^\s*{key}:\s*(-?\d+)\s*$", out, re.MULTILINE)
            fields[key] = int(m.group(1)) if m else None
        return ControlInfo(
            name=name,
            minimum=fields["minimum"],
            maximum=fields["maximum"],
            step=fields["step-size"],
            default=fields["default-value"],
            current=fields["current-value"],
        )

    def get(self, name: str) -> int:
        out = self._run("-o", name).strip()
        if out in ("true", "false"):
            return int(out == "true")
        try:
            return int(out)
        except ValueError as e:
            raise UvcError(f"unexpected value for {name}: {out!r}") from e

    def set(self, name: str, value: int | str) -> None:
        self._run("-s", f"{name}={value}")

    def reset_all(self) -> None:
        """Reset every control to its default.

        The camera rejects writes to auto-gated controls (e.g. white-balance-temp
        while auto-white-balance is on), so switch autos to manual first, reset
        the manual controls, then restore the auto modes' defaults.
        """
        controls = self.list_controls()
        auto_controls = [c for c in controls if c.startswith("auto-")]
        for name in auto_controls:
            self.set(name, AE_MANUAL if name == "auto-exposure-mode" else 0)
        errors = []
        for name in controls:
            if name in auto_controls:
                continue
            try:
                self.set(name, "default")
            except UvcError as e:
                errors.append(str(e))
        for name in auto_controls:
            self.set(name, "default")
        if errors:
            raise UvcError("; ".join(errors))
