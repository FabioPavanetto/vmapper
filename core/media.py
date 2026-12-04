"""Media sources that produce RGBA frames for the `media.texture` effect.

A source exposes `frame()` -> (width, height, bytes RGBA8888) or None, and `kind`.
Image and test sources are pure; VideoSource uses QtMultimedia when available.
Sources are referenced by shapes/groups through the project model (media_id).
"""
from __future__ import annotations

import struct
import time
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
    """Receives frames from a Syphon server (macOS texture sharing: Resolume, OBS with the
    Syphon plugin, Max, TouchDesigner, ...).

    Uses `syphon-python`, which ships Syphon.framework. `server_name` / `app_name` pick the
    server (blank = the first one found). Raises RuntimeError if the package is missing,
    or if no matching server is running. Syphon is macOS-only.
    """
    kind = "syphon"
    _directory = None                    # one shared SyphonServerDirectory for the whole app
    MTL_RGBA8, MTL_BGRA8 = 70, 80        # MTLPixelFormat values Syphon servers publish

    def __init__(self, server_name: str = "", app_name: str = "") -> None:
        try:
            import syphon
        except ImportError as exc:
            raise RuntimeError("Syphon support needs the 'syphon-python' package (macOS only): "
                               "pip install syphon-python") from exc
        desc = None
        for _ in range(15):              # servers answer the directory's request a moment later
            found = [d for d in self._servers() if (not server_name or d.name == server_name)
                     and (not app_name or d.app_name == app_name)]
            if found:
                desc = found[0]
                break
        if desc is None:
            what = f"\u201c{server_name}\u201d" if server_name else "any server"
            raise RuntimeError(f"Syphon server {what} not found. Is the sending app running?")
        self.server_name, self.app_name = desc.name, desc.app_name
        self._client = syphon.SyphonMetalClient(desc)
        self._latest: tuple[int, int, bytes] | None = None

    @classmethod
    def _servers(cls) -> list:
        import syphon
        if cls._directory is None:
            cls._directory = syphon.SyphonServerDirectory()
            cls._directory.run_loop_interval = 0.2    # `servers` pumps the run loop this long
        return list(cls._directory.servers)

    @staticmethod
    def available() -> bool:
        import sys
        if sys.platform != "darwin":
            return False
        try:
            import syphon  # noqa: F401
            return True
        except ImportError:
            return False

    @classmethod
    def available_servers(cls) -> list[tuple[str, str]]:
        """(server name, application name) of every Syphon server running now."""
        if not cls.available():
            return []
        try:
            return sorted({(d.name, d.app_name) for d in cls._servers()})
        except Exception:
            return []

    @classmethod
    def to_rgba(cls, img, pixel_format: int) -> bytes:
        """(h, w, 4) texture pixels -> RGBA bytes (Syphon servers usually publish BGRA)."""
        import numpy as np
        if pixel_format == cls.MTL_BGRA8:
            img = img[..., [2, 1, 0, 3]]
        return np.ascontiguousarray(img).tobytes()

    def frame(self):
        if not self._client.has_new_frame:
            return self._latest
        tex = self._client.new_frame_image
        if tex is None:
            return self._latest
        try:
            from syphon.utils.numpy import copy_mtl_texture_to_image
            img = copy_mtl_texture_to_image(tex)              # (h, w, 4) uint8
            self._latest = (int(tex.width()), int(tex.height()), self.to_rgba(img, int(tex.pixelFormat())))
        except Exception:
            pass
        return self._latest

    def stop(self) -> None:
        try:
            self._client.stop()
        except Exception:
            pass


class NDISource(MediaSource):
    """Receives frames from an NDI sender on the local network (OBS, vMix, other apps...).

    Uses `cyndilib`, which ships its own NDI library: no separate NDI Runtime install.
    `source_name` is the sender's full name as listed by `available_sources()`, e.g.
    "MACBOOKPRO (OBS Preview)". `frame()` never blocks: it returns the newest frame
    received so far (None until the first one arrives).
    """
    kind = "ndi"
    _finder = None                       # one shared Finder for the whole app

    def __init__(self, source_name: str) -> None:
        try:
            import cyndilib  # noqa: F401
        except ImportError as exc:
            raise RuntimeError("NDI support needs the 'cyndilib' package: pip install cyndilib") from exc
        from cyndilib.receiver import Receiver
        from cyndilib.video_frame import VideoRecvFrame
        from cyndilib.wrapper.ndi_recv import RecvBandwidth, RecvColorFormat
        finder = self._get_finder()
        source = None
        for _ in range(30):              # senders show up a moment after the finder starts
            source = finder.get_source(source_name)
            if source is not None:
                break
            finder.wait_for_sources(0.2)
        if source is None:
            raise RuntimeError(f"NDI source \u201c{source_name}\u201d not found on the network")
        self.source_name = source_name
        self._receiver = Receiver(color_format=RecvColorFormat.RGBX_RGBA, bandwidth=RecvBandwidth.highest)
        self._video = VideoRecvFrame()
        self._receiver.set_video_frame(self._video)
        self._receiver.set_source(source)
        self._latest: tuple[int, int, bytes] | None = None
        self._running = True
        # frames are pulled on their own thread (blocking receive), so the UI thread
        # only ever swaps in the newest one
        import threading
        self._thread = threading.Thread(target=self._pump, name=f"ndi-{source_name}", daemon=True)
        self._thread.start()

    def _pump(self) -> None:
        import numpy as np
        from cyndilib.receiver import ReceiveFrameType
        while self._running:
            try:
                got = self._receiver.receive(ReceiveFrameType.recv_video, 100)
            except Exception:
                time.sleep(0.1)
                continue
            if got != ReceiveFrameType.recv_video or not (self._video.xres and self._video.yres):
                continue
            arr = np.frombuffer(self._video, np.uint8).copy()
            arr[3::4] = 255                  # RGBX leaves the alpha byte undefined: force opaque
            self._latest = (self._video.xres, self._video.yres, arr.tobytes())

    @classmethod
    def _get_finder(cls):
        if cls._finder is None:
            from cyndilib.finder import Finder
            f = Finder()
            f.open()
            f.wait_for_sources(1.0)
            cls._finder = f
        return cls._finder

    @staticmethod
    def available() -> bool:
        try:
            import cyndilib  # noqa: F401
            return True
        except ImportError:
            return False

    @classmethod
    def available_sources(cls, wait: float = 1.0) -> list[str]:
        """Names of the NDI senders currently visible on the network."""
        if not cls.available():
            return []
        try:
            finder = cls._get_finder()
            finder.wait_for_sources(wait)
            finder.update_sources()
            return sorted(finder.get_source_names())
        except Exception:
            return []

    def frame(self):
        return self._latest

    def stop(self) -> None:
        self._running = False
        self._thread.join(timeout=1.0)
        try:
            self._receiver.disconnect()
        except Exception:
            pass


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
