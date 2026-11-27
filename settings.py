"""Typed access to QSettings using the same key names as the reference app."""
from __future__ import annotations

from PySide6.QtCore import QSettings

DEFAULTS: dict[str, object] = {
    "osc/enabled": False,
    "osc/inputPort": 7000,
    "osc/outputPort": 9000,
    "osc/outputIp": "127.0.0.1",
    "artnet/subnet": 0,
    "artnet/universe": 0,
    "artnet/networkIp": "",
    "midi/lastUsedDevice": "",
    "midi/feedbackEnabled": False,
    "ndi/enabled": False,
}


class Settings:
    def __init__(self, qsettings: QSettings | None = None) -> None:
        self._q = qsettings or QSettings("vmapper", "vmapper")

    def get(self, key: str):
        default = DEFAULTS[key]
        return self._q.value(key, default, type=type(default))

    def set(self, key: str, value) -> None:
        if key not in DEFAULTS:
            raise KeyError(key)
        self._q.setValue(key, value)

    def sync(self) -> None:
        self._q.sync()
