"""Live camera feed for the editor background (Image Settings > Source: Camera).

Only the editor shows it (inside the scene rectangle), to frame and trace what the
projector will light. The camera runs only while it's the visible background.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage


def camera_devices() -> list[tuple[str, str]]:
    """(id, description) of every video input connected to the computer."""
    from PySide6.QtMultimedia import QMediaDevices
    return [(bytes(d.id().data()).decode(errors="replace"), d.description())
            for d in QMediaDevices.videoInputs()]


class BackgroundCamera(QObject):
    frameChanged = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.device_id: str | None = None     # running device ("" = default), None = stopped
        self.image: QImage | None = None      # latest frame
        self.error: str = ""
        self._camera = self._session = self._sink = None

    @property
    def running(self) -> bool:
        return self.device_id is not None

    def start(self, device_id: str = "") -> None:
        if self.device_id == device_id:
            return
        self.stop()
        from PySide6.QtMultimedia import QCamera, QMediaCaptureSession, QMediaDevices, QVideoSink
        devices = QMediaDevices.videoInputs()
        device = next((d for d in devices if bytes(d.id().data()).decode(errors="replace") == device_id),
                      None) if device_id else QMediaDevices.defaultVideoInput()
        if device is None or device.isNull():
            self.error = "camera not found" if devices else "no camera connected"
            self.device_id = device_id          # remembered, so it isn't retried every repaint
            return
        self.error = ""
        self._camera = QCamera(device)
        self._camera.errorOccurred.connect(lambda _e, msg: setattr(self, "error", msg))
        self._sink = QVideoSink()
        self._sink.videoFrameChanged.connect(self._on_frame)
        self._session = QMediaCaptureSession()
        self._session.setCamera(self._camera)
        self._session.setVideoSink(self._sink)
        self.device_id = device_id
        self._camera.start()

    def stop(self) -> None:
        if self._camera is not None:
            self._camera.stop()
        self._camera = self._session = self._sink = None
        self.device_id = None
        self.image = None

    def _on_frame(self, frame) -> None:
        if not frame.isValid():
            return
        img = frame.toImage()
        if img.isNull():
            return
        self.image = img
        self.frameChanged.emit()
