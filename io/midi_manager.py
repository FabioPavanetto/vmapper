"""MIDI input via python-rtmidi if available; otherwise a no-op stub.

Emits (channel, kind, number, value) where kind is "cc" or "note" and value is 0..127.
"""
from __future__ import annotations

import logging

from PySide6.QtCore import QObject, QTimer, Signal

log = logging.getLogger(__name__)

try:
    import rtmidi  # type: ignore
    _HAVE_RTMIDI = True
except Exception:       # pragma: no cover - optional dependency
    _HAVE_RTMIDI = False


class MidiManager(QObject):
    midiEvent = Signal(int, str, int, int)     # channel, kind, number, value
    devicesChanged = Signal(list)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._in = rtmidi.MidiIn() if _HAVE_RTMIDI else None
        self._poll = QTimer(self)
        self._poll.setInterval(4)
        self._poll.timeout.connect(self._drain)

    @property
    def available(self) -> bool:
        return self._in is not None

    def ports(self) -> list[str]:
        return list(self._in.get_ports()) if self._in else []

    def open(self, index: int) -> bool:
        if not self._in:
            return False
        try:
            self._in.open_port(index)
        except Exception as exc:                 # pragma: no cover
            log.error("MIDI open failed: %s", exc)
            return False
        self._poll.start()
        return True

    def close(self) -> None:
        if self._in and self._in.is_port_open():
            self._in.close_port()
        self._poll.stop()

    def _drain(self) -> None:                    # pragma: no cover - needs hardware
        if not self._in:
            return
        while True:
            msg = self._in.get_message()
            if msg is None:
                break
            data, _dt = msg
            self._emit(data)

    def feed(self, data: list[int]) -> None:
        """Inject a raw MIDI message (used by tests)."""
        self._emit(data)

    def _emit(self, data: list[int]) -> None:
        if len(data) < 3:
            return
        status, d1, d2 = data[0], data[1], data[2]
        channel = status & 0x0F
        high = status & 0xF0
        if high == 0xB0:
            self.midiEvent.emit(channel, "cc", d1, d2)
        elif high == 0x90:
            self.midiEvent.emit(channel, "note", d1, d2)
        elif high == 0x80:
            self.midiEvent.emit(channel, "note", d1, 0)
