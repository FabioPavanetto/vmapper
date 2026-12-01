"""Media sources that produce RGBA frames for the `media.texture` effect.

A source exposes `frame()` -> (width, height, bytes RGBA8888) or None, and `kind`.
Image and test sources are pure; VideoSource uses QtMultimedia when available.
Sources are referenced by shapes/groups through the project model (media_id).
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path


class MediaSource:
    kind = "none"
    # how many times this source reached the end of its media (looping or not). Still
    # images / cameras never end. Autopilot's "Source" trigger watches this counter.
    ended_count = 0

    def frame(self) -> tuple[int, int, bytes] | None:
        return None

    def advance(self, dt: float) -> None:
        pass


class SolidSource(MediaSource):
    kind = "solid"

    def __init__(self, rgba=(255, 255, 255, 255), size=(2, 2)) -> None:
        self._w, self._h = size
        self._data = bytes(bytearray(rgba) * (self._w * self._h))

    def frame(self):
        return (self._w, self._h, self._data)


class CheckerSource(MediaSource):
    """Deterministic test pattern, handy for tests and as a placeholder."""
    kind = "checker"

    def __init__(self, size=(4, 4), a=(0, 0, 0, 255), b=(255, 255, 255, 255)) -> None:
        self._w, self._h = size
        rows = bytearray()
        for y in range(self._h):
            for x in range(self._w):
                rows += bytes(a if (x + y) % 2 == 0 else b)
        self._data = bytes(rows)

    def frame(self):
        return (self._w, self._h, self._data)


class ImageSource(MediaSource):
    kind = "image"

    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        self._cached: tuple[int, int, bytes] | None = None

    def frame(self):
        if self._cached is None:
            self._cached = _load_image_rgba(self.path)
        return self._cached


def _load_image_rgba(path: str) -> tuple[int, int, bytes] | None:
    from PySide6.QtGui import QImage
    img = QImage(path)
    if img.isNull():
        return None
    img = img.convertToFormat(QImage.Format.Format_RGBA8888)
    w, h = img.width(), img.height()
    ptr = img.constBits()
    data = bytes(ptr)[: w * h * 4]
    return (w, h, data)


class VideoSource(MediaSource):
    """Plays a video file via QtMultimedia, exposing the latest frame as RGBA.

    Loops by default. Needs a running QApplication. `frame()` returns the most
    recent decoded frame, or None until the first frame arrives.
    """
    kind = "video"

    def __init__(self, path: str, loop: bool = True, audio: bool = False) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink
        self.path = str(path)
        self._latest: tuple[int, int, bytes] | None = None
        self._sink = QVideoSink()
        self._sink.videoFrameChanged.connect(self._on_frame)
        self._player = QMediaPlayer()
        self._player.setVideoSink(self._sink)
        if audio:
            self._audio = QAudioOutput()
            self._player.setAudioOutput(self._audio)
        self._player.setSource(QUrl.fromLocalFile(self.path))
        self.ended_count = 0
        self._last_pos = 0
        self._player.positionChanged.connect(self._on_position)
        self._player.mediaStatusChanged.connect(self._on_status)
        if loop:
            self._player.setLoops(QMediaPlayer.Loops.Infinite)
        self._player.play()

    def _on_position(self, pos: int) -> None:
        # with infinite looping there is no EndOfMedia: a jump back to the start is a loop
        dur = self._player.duration()
        if dur > 0 and self._last_pos > dur * 0.5 and pos < dur * 0.25:
            self.ended_count += 1
        self._last_pos = pos

    def _on_status(self, status) -> None:
        from PySide6.QtMultimedia import QMediaPlayer
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            self.ended_count += 1
            self._last_pos = 0

    def _on_frame(self, frame) -> None:
        if not frame.isValid():
            return
        img = frame.toImage()
        if img.isNull():
            return
        from PySide6.QtGui import QImage
        img = img.convertToFormat(QImage.Format.Format_RGBA8888)
        w, h = img.width(), img.height()
        self._latest = (w, h, bytes(img.constBits())[: w * h * 4])

    def frame(self):
        return self._latest

    def play(self) -> None:
        self._player.play()

    def pause(self) -> None:
        self._player.pause()

    def stop(self) -> None:
        self._player.stop()


class CameraSource(MediaSource):
    """Captures a live camera via QtMultimedia, exposing the latest frame as RGBA.

    Needs a running QApplication. `device_id` is a `QCameraDevice.id()` (empty
    string picks the system default camera). `frame()` returns None until the
    first frame arrives, or if the camera failed to start.
    """
    kind = "camera"

    def __init__(self, device_id: str = "") -> None:
        from PySide6.QtMultimedia import QCamera, QMediaCaptureSession, QMediaDevices, QVideoSink
        self.device_id = device_id
        self._latest: tuple[int, int, bytes] | None = None
        device = next((d for d in QMediaDevices.videoInputs() if d.id() == device_id.encode()),
                      None) if device_id else QMediaDevices.defaultVideoInput()
        self._camera = QCamera(device) if device is not None and not device.isNull() else QCamera()
        self._sink = QVideoSink()
        self._sink.videoFrameChanged.connect(self._on_frame)
        self._session = QMediaCaptureSession()
        self._session.setCamera(self._camera)
        self._session.setVideoSink(self._sink)
        self._camera.start()

    @staticmethod
    def available_devices() -> list[tuple[str, str]]:
        """List (id, description) for every system video input, for a device picker."""
        from PySide6.QtMultimedia import QMediaDevices
        return [(d.id().data().decode(), d.description()) for d in QMediaDevices.videoInputs()]

    def _on_frame(self, frame) -> None:
        if not frame.isValid():
            return
        img = frame.toImage()
        if img.isNull():
            return
        from PySide6.QtGui import QImage
        img = img.convertToFormat(QImage.Format.Format_RGBA8888)
        w, h = img.width(), img.height()
        self._latest = (w, h, bytes(img.constBits())[: w * h * 4])

    def frame(self):
        return self._latest

    def stop(self) -> None:
        self._camera.stop()


class SyphonSource(MediaSource):
    """Receives frames from a Syphon server (open macOS texture-sharing protocol).

    Requires the optional `syphon-python` dependency (`pip install vmapper[syphon]`),
    installed in an isolated environment: in this project's conda/venv its pinned
    PyObjC requirement (~=12.2.2) conflicted with another installed tool (`bleak`,
    which needs <11.0), so it is not installed by default. Raises RuntimeError with
    setup instructions if the package isn't importable.
    """
    kind = "syphon"

    def __init__(self, server_name: str = "", app_name: str = "") -> None:
        try:
            import syphon  # noqa: F401
        except ImportError as exc:
            raise RuntimeError(
                "Syphon support needs the 'syphon-python' package, best installed in its own "
                "virtual environment (its PyObjC pin can conflict with other tools): "
                "python3 -m venv .venv && .venv/bin/pip install 'vmapper[syphon]'"
            ) from exc
        self._client = syphon.SyphonMetalClient(syphon.SyphonServerDirectory().servers_matching_name(
            app_name=app_name or None, name=server_name or None)[0])
        self._latest: tuple[int, int, bytes] | None = None

    @staticmethod
    def available() -> bool:
        try:
            import syphon  # noqa: F401
            return True
        except ImportError:
            return False

    def frame(self):
        if not self._client.has_new_frame:
            return self._latest
        image = self._client.new_frame_image
        if image is None:
            return self._latest
        w, h = image.texture.width, image.texture.height
        self._latest = (w, h, bytes(image.to_bytes()))
        return self._latest


class NDISource(MediaSource):
    """Receives frames from an NDI sender on the local network.

    Requires the optional `cyndilib` dependency AND the separately-installed,
    free NDI Runtime (ndi.video) that every NDI application shares on a system.
    Neither is installed by default: see `pip install vmapper[ndi]`.
    """
    kind = "ndi"

    def __init__(self, source_name: str) -> None:
        try:
            import cyndilib  # noqa: F401
        except ImportError as exc:
            raise RuntimeError(
                "NDI support needs the 'cyndilib' package and the free NDI Runtime "
                "(install from https://ndi.video, shared system-wide by all NDI apps): "
                "python3 -m venv .venv && .venv/bin/pip install 'vmapper[ndi]'"
            ) from exc
        from cyndilib.receiver import Receiver
        from cyndilib.finder import Finder
        finder = Finder()
        finder.open()
        source = finder.get_source(source_name)
        self._receiver = Receiver(color_format="RGBA")
        self._receiver.set_source(source)
        self._latest: tuple[int, int, bytes] | None = None

    @staticmethod
    def available() -> bool:
        try:
            import cyndilib  # noqa: F401
            return True
        except ImportError:
            return False

    def frame(self):
        vf = self._receiver.frame_sync.capture_video()
        if vf is None:
            return self._latest
        self._latest = (vf.xres, vf.yres, bytes(vf.get_buffer()))
        return self._latest


@dataclass
class MediaLibrary:
    """Project-scoped registry of media sources, keyed by media id."""
    sources: dict[str, MediaSource] = field(default_factory=dict)

    def add(self, media_id: str, source: MediaSource) -> None:
        self.remove(media_id)     # stop whatever was previously at this id, if anything
        self.sources[media_id] = source

    def get(self, media_id: str) -> MediaSource | None:
        return self.sources.get(media_id)

    def remove(self, media_id: str) -> None:
        """Stop (if the source supports it, e.g. camera/video) and drop one source."""
        src = self.sources.pop(media_id, None)
        if src is not None:
            stop = getattr(src, "stop", None)
            if stop is not None:
                try:
                    stop()
                except Exception:
                    pass

    def gc(self, referenced_ids) -> None:
        """Stop and drop every source whose id isn't in `referenced_ids` -- otherwise a
        camera/video kept running after its shape's effect is disabled or deleted."""
        for media_id in [m for m in self.sources if m not in referenced_ids]:
            self.remove(media_id)

    def advance(self, dt: float) -> None:
        for s in self.sources.values():
            s.advance(dt)
