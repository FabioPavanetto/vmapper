"""Export the scene rectangle as an image or a video (with the Timeline + Sequence audio).

Both render the project offline through a hidden SceneView framed exactly on the scene
rectangle's bounding box, with everything outside the rectangle masked to black (the same
projection clip the output uses). Video frames are produced on a fixed time step -- the
Show (timeline, cues, transitions, autopilot) is ticked by 1/fps per frame -- so the file
plays at the right speed however long rendering takes.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Callable

import numpy as np

from vmapper.core.geometry import bbox

AUDIO_RATE = 44100


def rect_pixel_size(project) -> tuple[int, int]:
    """Scene rectangle bounding box in canvas pixels."""
    rect = project.scene_rect.ensure(project.canvas)
    cw, ch = project.canvas
    x0, y0, x1, y1 = bbox(rect.corners)
    return max(1, round((x1 - x0) * cw)), max(1, round((y1 - y0) * ch))


def export_size(project, width: int) -> tuple[int, int]:
    """(w, h) keeping the rectangle's proportions; even numbers (H.264 needs them)."""
    rw, rh = rect_pixel_size(project)
    w = max(16, int(width) // 2 * 2)
    h = max(16, int(round(w * rh / rw)) // 2 * 2)
    return w, h


def frame_view(project, w: int, h: int) -> tuple[float, tuple[float, float]]:
    """(zoom, centre) that makes a w x h SceneView show exactly the rectangle's bbox."""
    rect = project.scene_rect.ensure(project.canvas)
    cw, ch = project.canvas
    aspect = cw / max(ch, 1)
    x0, y0, x1, y1 = bbox(rect.corners)
    base_w = w if w / h <= aspect else h * aspect          # canvas width (px) at zoom 1
    zoom = w / (max(x1 - x0, 1e-6) * base_w)
    return zoom, ((x0 + x1) / 2, (y0 + y1) / 2)


class ExportRenderer:
    """A hidden SceneView framed on the scene rectangle, rendering on demand."""

    def __init__(self, project, show, media, width: int, height: int,
                 sequence_id: str | None = None) -> None:
        from PySide6.QtCore import Qt
        from vmapper.render.scene_view import SceneView
        self.project = project
        self.view = SceneView(project, sequence_id, animate=False, fixed_time=0.0, show=show, media=media,
                              clip_to_scene="always")
        self.view.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        self.view.resize(width, height)
        zoom, center = frame_view(project, width, height)
        self.view.set_view(zoom, center)
        self.view.show()
        self._pump(0.2)

    @staticmethod
    def _pump(seconds: float) -> None:
        from PySide6.QtWidgets import QApplication
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            QApplication.processEvents()

    def render(self, t: float):
        """QImage of the frame at effect time `t` (seconds)."""
        from PySide6.QtGui import QImage
        self.view._fixed_time = t
        img = self.view.grabFramebuffer()
        return img.convertToFormat(QImage.Format.Format_ARGB32)

    def close(self) -> None:
        self.view.close()
        self.view.deleteLater()


def export_image(project, show, media, path: str, width: int, t: float = 0.0,
                 sequence_id: str | None = None) -> bool:
    """Save the scene rectangle as an image `width` px wide. `show` (live playback) or,
    if None, `sequence_id` (the edited sequence) decides what is drawn."""
    w, h = export_size(project, width)
    r = ExportRenderer(project, show, media, w, h, sequence_id)
    try:
        img = r.render(t)
        if img.width() != w or img.height() != h:      # Retina: the framebuffer is in device px
            from PySide6.QtCore import Qt
            img = img.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        return img.save(path)
    finally:
        r.close()


# ---------------------------------------------------------------- audio mixdown
@dataclass
class _SeqStart:
    sid: str | None
    t: float


class AudioMixer:
    """Offline mix of what would be heard: the Timeline audio (following the playhead,
    including jumps / loops) plus the displayed sequence's own audio (restarting each time
    the sequence starts), one video frame at a time."""

    def __init__(self, project, timeline_clip, seq_clip_for: Callable[[str], object | None]) -> None:
        self.project = project
        self.tl = timeline_clip
        self.seq_clip_for = seq_clip_for
        self.current = _SeqStart(None, 0.0)

    def on_displayed(self, sid: str | None, now: float) -> None:
        self.current = _SeqStart(sid, now)

    @staticmethod
    def _segment(clip, start_s: float, n: int) -> np.ndarray:
        out = np.zeros(n, dtype=np.float32)
        if clip is None:
            return out
        i0 = int(round(start_s * clip.rate))
        if i0 >= len(clip.samples) or i0 + n <= 0:
            return out
        a, b = max(i0, 0), min(i0 + n, len(clip.samples))
        out[a - i0:b - i0] = clip.samples[a:b]
        return out

    def frame(self, show, now: float, n: int) -> np.ndarray:
        mix = np.zeros(n, dtype=np.float32)
        if self.tl is not None and show is not None and show.play_state == "Playing":
            mix += self._segment(self.tl, show.playhead - self.project.timeline_audio_offset, n)
        seq = self.project.sequences.get(self.current.sid) if self.current.sid else None
        if seq is not None and seq.audio:
            mix += self._segment(self.seq_clip_for(seq.audio), now - self.current.t, n)
        return np.clip(mix, -1.0, 1.0)


# ---------------------------------------------------------------- video
@dataclass
class VideoSettings:
    path: str
    width: int = 1280
    fps: int = 30
    duration: float = 10.0          # seconds
    use_timeline: bool = True       # play the Timeline from 00:00 (else: just show `sequence_id`)
    sequence_id: str | None = None
    audio: bool = True


def export_video(project, media, settings: VideoSettings, timeline_clip=None,
                 seq_clip_for: Callable[[str], object | None] = lambda p: None,
                 progress: Callable[[int, int], bool] | None = None) -> tuple[bool, str]:
    """Render and encode. `progress(done, total)` may return False to cancel.
    Returns (ok, message)."""
    from PySide6.QtCore import QEventLoop, QSize, QTimer, QUrl
    from PySide6.QtMultimedia import (QAudioBuffer, QAudioBufferInput, QAudioFormat, QMediaCaptureSession,
                                      QMediaFormat, QMediaRecorder, QVideoFrame, QVideoFrameInput)
    from vmapper.core.playback import Show

    w, h = export_size(project, settings.width)
    fps = max(1, int(settings.fps))
    total = max(1, int(math.ceil(settings.duration * fps)))
    spf = AUDIO_RATE / fps

    mixer = AudioMixer(project, timeline_clip, seq_clip_for)
    clock = {"now": 0.0}
    if settings.use_timeline:
        # a private Show, replayed deterministically from 00:00
        show = Show(project)
        show.seek(0.0)
        show.play()
        mixer.on_displayed(show.displayed, 0.0)
        show.on_displayed_changed.append(lambda sid: mixer.on_displayed(sid, clock["now"]))
        show.on_sequence_replayed.append(lambda sid: mixer.on_displayed(sid, clock["now"]))
    else:
        show = None                     # just the one sequence (drafts too), with its audio
        mixer.on_displayed(settings.sequence_id, 0.0)

    renderer = ExportRenderer(project, show, media, w, h, settings.sequence_id)
    vin = QVideoFrameInput()
    afmt = QAudioFormat()
    afmt.setSampleRate(AUDIO_RATE)
    afmt.setChannelCount(2)
    afmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
    # no format argument (like QVideoFrameInput()): with an explicit format the Qt 6.11 ffmpeg
    # backend never becomes ready and refuses every buffer; the first buffer sets it instead
    ain = QAudioBufferInput() if settings.audio else None
    session = QMediaCaptureSession()
    session.setVideoFrameInput(vin)
    if ain is not None:
        session.setAudioBufferInput(ain)
    rec = QMediaRecorder()
    session.setRecorder(rec)
    fmt = QMediaFormat(QMediaFormat.FileFormat.MPEG4)
    fmt.setVideoCodec(QMediaFormat.VideoCodec.H264)
    if ain is not None:
        fmt.setAudioCodec(QMediaFormat.AudioCodec.AAC)
    rec.setMediaFormat(fmt)
    rec.setQuality(QMediaRecorder.Quality.VeryHighQuality)
    rec.setVideoFrameRate(fps)
    rec.setVideoResolution(QSize(w, h))
    rec.setOutputLocation(QUrl.fromLocalFile(settings.path))
    errors: list[str] = []
    rec.errorOccurred.connect(lambda _e, msg: errors.append(msg))

    state = {"i": 0, "video": None, "audio": None, "cancelled": False, "stopping": False}
    loop = QEventLoop()

    def next_frame() -> None:
        i = state["i"]
        t = i / fps
        clock["now"] = t
        if i > 0 and show is not None:
            show.tick(1.0 / fps)
        img = renderer.render(t)
        if img.width() != w or img.height() != h:
            from PySide6.QtCore import Qt
            img = img.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        frame = QVideoFrame(img)
        frame.setStartTime(int(i * 1e6 / fps))
        frame.setEndTime(int((i + 1) * 1e6 / fps))
        state["video"] = frame
        if ain is not None:
            a0, a1 = int(round(i * spf)), int(round((i + 1) * spf))
            mono = mixer.frame(show, t, a1 - a0)
            pcm = np.repeat((mono * 32767.0).astype(np.int16), 2)
            state["audio"] = QAudioBuffer(pcm.tobytes(), afmt, int(a0 * 1e6 / AUDIO_RATE))

    def pump() -> None:
        if state["stopping"]:
            if rec.recorderState() == QMediaRecorder.RecorderState.StoppedState:
                loop.quit()
            return
        if errors:
            state["stopping"] = True
            rec.stop()
            return
        if rec.recorderState() != QMediaRecorder.RecorderState.RecordingState:
            return
        for _ in range(4):                       # a few frames per tick, inputs permitting
            if state["video"] is None and state["audio"] is None:
                if state["i"] >= total:
                    state["stopping"] = True
                    rec.stop()
                    return
                if progress is not None and progress(state["i"], total) is False:
                    state["cancelled"] = True
                    state["stopping"] = True
                    rec.stop()
                    return
                next_frame()
            if state["video"] is not None:
                if not vin.sendVideoFrame(state["video"]):
                    return                       # encoder busy: retry on the next tick
                state["video"] = None
            if state["audio"] is not None:
                if not ain.sendAudioBuffer(state["audio"]):
                    return
                state["audio"] = None
            state["i"] += 1

    timer = QTimer()
    timer.setInterval(1)
    timer.timeout.connect(pump)
    rec.record()
    timer.start()
    loop.exec()
    timer.stop()
    renderer.close()
    if errors:
        return False, "; ".join(errors)
    if state["cancelled"]:
        return False, "Export cancelled."
    return True, f"Exported {total} frames ({w}\u00d7{h}, {fps} fps) to {settings.path}"
