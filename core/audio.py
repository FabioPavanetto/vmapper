"""Timeline audio: decoding to a mono PCM clip (for the waveform and, later, the
audio analysis) and an engine that keeps a player in step with the Show's playhead.

`decode_audio_file` and `QtAudioPlayer` need Qt Multimedia; everything else here
(`AudioClip`, `TimelineAudio`) is plain Python/numpy and takes an injectable player,
so the sync logic is testable without any audio hardware.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol

import numpy as np

log = logging.getLogger(__name__)

SAMPLE_RATE = 44100
PEAK_BIN = 44                 # samples per waveform peak bin (~1 ms at 44.1 kHz)
DRIFT_MS = 250                # re-seek only on real jumps: QMediaPlayer.position() is coarse (~100 ms)
SEEK_GRACE_FRAMES = 10        # frames to wait after a seek before judging drift again


@dataclass
class AudioClip:
    samples: np.ndarray          # mono float32, -1..1
    rate: int = SAMPLE_RATE
    _peaks: tuple[np.ndarray, np.ndarray] | None = field(default=None, repr=False)

    @property
    def duration(self) -> float:
        return len(self.samples) / self.rate

    def peaks(self) -> tuple[np.ndarray, np.ndarray]:
        """(mins, maxs) per `PEAK_BIN` samples, computed once."""
        if self._peaks is None:
            n = len(self.samples) // PEAK_BIN * PEAK_BIN
            if n == 0:
                empty = np.zeros(1, dtype=np.float32)
                self._peaks = (empty, empty)
            else:
                body = self.samples[:n].reshape(-1, PEAK_BIN)
                self._peaks = (body.min(axis=1), body.max(axis=1))
        return self._peaks

    @property
    def peak_level(self) -> float:
        mins, maxs = self.peaks()
        return float(max(abs(mins).max(), abs(maxs).max(), 1e-6))

    def waveform_columns(self, t0: float, t1: float, columns: int) -> tuple[np.ndarray, np.ndarray]:
        """Per-column (min, max) over the time window [t0, t1] (seconds, clip-relative).
        Columns falling outside the clip are 0/0."""
        mins, maxs = self.peaks()
        lo = np.zeros(columns, dtype=np.float32)
        hi = np.zeros(columns, dtype=np.float32)
        if columns <= 0 or t1 <= t0:
            return lo, hi
        bin_dur = PEAK_BIN / self.rate
        edges = np.linspace(t0, t1, columns + 1) / bin_dur       # in peak-bin units
        n = len(mins)
        for i in range(columns):
            a = int(np.floor(edges[i]))
            b = max(int(np.ceil(edges[i + 1])), a + 1)
            if b <= 0 or a >= n:
                continue
            a, b = max(a, 0), min(b, n)
            lo[i], hi[i] = mins[a:b].min(), maxs[a:b].max()
        return lo, hi


def _decode_in_current_thread(path: str, timeout_ms: int) -> AudioClip | None:
    """Run a QAudioDecoder to completion on a local event loop in the calling thread."""
    from PySide6.QtCore import QEventLoop, QTimer, QUrl
    from PySide6.QtMultimedia import QAudioDecoder, QAudioFormat

    fmt = QAudioFormat()
    fmt.setSampleRate(SAMPLE_RATE)
    fmt.setChannelCount(1)
    fmt.setSampleFormat(QAudioFormat.SampleFormat.Float)
    dec = QAudioDecoder()
    dec.setAudioFormat(fmt)
    dec.setSource(QUrl.fromLocalFile(str(path)))
    chunks: list[np.ndarray] = []
    state = {"ok": True}
    loop = QEventLoop()

    def on_buffer() -> None:
        while dec.bufferAvailable():
            buf = dec.read()
            if not buf.isValid():
                break
            chunks.append(np.frombuffer(bytes(buf.constData())[:buf.byteCount()], dtype=np.float32).copy())

    def on_error(*_a) -> None:
        state["ok"] = False
        log.warning("audio decode failed for %s: %s", path, dec.errorString())
        loop.quit()

    dec.bufferReady.connect(on_buffer)
    dec.finished.connect(loop.quit)
    dec.error.connect(on_error)
    QTimer.singleShot(timeout_ms, lambda: (state.update(ok=False), loop.quit()))
    dec.start()
    loop.exec()
    dec.stop()
    if not state["ok"] or not chunks:
        return None
    return AudioClip(np.concatenate(chunks), SAMPLE_RATE)


def decode_audio_file(path: str | Path, timeout_ms: int = 120_000) -> AudioClip | None:
    """Decode any file Qt Multimedia (FFmpeg) understands into a mono 44.1 kHz clip,
    or None on failure.

    The decoder delivers its buffers as queued signals, one per ~20 ms chunk. On the GUI
    thread those queue up behind every repaint (the canvas renders continuously, vsync-
    paced), so a 3-minute song (~7000 chunks) could take minutes. Decoding therefore runs
    on its own thread with its own event loop; the caller just waits for the result
    (well under a second for a typical song)."""
    from PySide6.QtCore import QCoreApplication, QThread

    if QCoreApplication.instance() is None or QThread.currentThread() is not QCoreApplication.instance().thread():
        return _decode_in_current_thread(str(path), timeout_ms)

    class _Worker(QThread):
        result: AudioClip | None = None

        def run(self) -> None:
            self.result = _decode_in_current_thread(str(path), timeout_ms)

    from PySide6.QtCore import QDeadlineTimer, QEventLoop
    worker = _Worker()
    worker.start()
    # keep repainting (a busy indicator, the canvas) while waiting -- but never handle
    # user input meanwhile, so nothing can re-enter the code that asked for this decode
    deadline = QDeadlineTimer(timeout_ms + 5000)
    while not worker.wait(30):
        QCoreApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        if deadline.hasExpired():
            break
    if not worker.isFinished():
        log.warning("audio decode of %s did not finish in time", path)
        worker.terminate()
        worker.wait()
        return None
    return worker.result


class AudioPlayer(Protocol):
    def load(self, path: str) -> None: ...
    def play(self) -> None: ...
    def pause(self) -> None: ...
    def set_position_ms(self, ms: int) -> None: ...
    def position_ms(self) -> int: ...
    def is_playing(self) -> bool: ...


class QtAudioPlayer:
    """QMediaPlayer + QAudioOutput behind the small `AudioPlayer` interface."""

    def __init__(self) -> None:
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
        self._out = QAudioOutput()
        self._player = QMediaPlayer()
        self._player.setAudioOutput(self._out)

    def load(self, path: str) -> None:
        from PySide6.QtCore import QUrl
        self._player.setSource(QUrl.fromLocalFile(path))

    def play(self) -> None:
        self._player.play()

    def pause(self) -> None:
        self._player.pause()

    def set_position_ms(self, ms: int) -> None:
        self._player.setPosition(max(0, int(ms)))

    def position_ms(self) -> int:
        return int(self._player.position())

    def is_playing(self) -> bool:
        from PySide6.QtMultimedia import QMediaPlayer
        return self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState


class TimelineAudio:
    """The audio file on the Timeline: owns its decoded clip and a player, and
    `sync(show)` (called once per frame) keeps the player in step with the playhead."""

    def __init__(self, project_getter: Callable, player_factory: Callable[[], AudioPlayer] = QtAudioPlayer,
                 decoder: Callable[[str], AudioClip | None] = decode_audio_file) -> None:
        self._project = project_getter
        self._player_factory = player_factory
        self._decoder = decoder
        self.player: AudioPlayer | None = None
        self.clip: AudioClip | None = None
        self.path: str | None = None
        self._grace = 0

    # ---- file management ---------------------------------------------------------
    def reload(self) -> bool:
        """Make the loaded clip match `project.timeline_audio`. True if audio is present."""
        path = self._project().timeline_audio
        if path == self.path:
            return self.clip is not None
        self.path = path
        self.clip = None
        if self.player is not None and self.player.is_playing():
            self.player.pause()
        if path and Path(path).is_file():
            self.clip = self._decoder(path)
            if self.clip is not None:
                if self.player is None:
                    self.player = self._player_factory()
                self.player.load(path)
        return self.clip is not None

    def set_file(self, path: str | None) -> bool:
        self._project().timeline_audio = path
        return self.reload()

    # ---- per-frame sync ------------------------------------------------------------
    def sync(self, show) -> None:
        if self.clip is None or self.player is None:
            return
        pos = show.playhead - self._project().timeline_audio_offset     # seconds into the audio
        active = show.play_state == "Playing" and 0.0 <= pos < self.clip.duration
        if not active:
            if self.player.is_playing():
                self.player.pause()
            self._grace = 0
            return
        target = int(pos * 1000)
        if not self.player.is_playing():
            self.player.set_position_ms(target)
            self.player.play()
            self._grace = SEEK_GRACE_FRAMES
            return
        if self._grace > 0:
            self._grace -= 1
            return
        if abs(self.player.position_ms() - target) > DRIFT_MS:       # jump / drift -> re-seek
            self.player.set_position_ms(target)
            self._grace = SEEK_GRACE_FRAMES


class SequenceAudio:
    """Per-sequence audio: while a sequence is the displayed one, its audio file plays.
    Changing the displayed sequence stops the old audio and starts the new one from the
    beginning (every return to a sequence restarts its track). Register `on_displayed`
    with `Show.on_displayed_changed`."""

    def __init__(self, project_getter: Callable, player_factory: Callable[[], AudioPlayer] = QtAudioPlayer,
                 decoder: Callable[[str], AudioClip | None] = decode_audio_file,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._project = project_getter
        self._player_factory = player_factory
        self._decoder = decoder
        self._clock = clock
        self._started_at: float | None = None      # clock() when the current track began
        self.player: AudioPlayer | None = None
        self.clips: dict[str, AudioClip] = {}      # decoded once per file path
        self.displayed: str | None = None          # sequence id currently showing
        self.playing_path: str | None = None       # file the player is currently set to

    def clip_for(self, path: str | None) -> AudioClip | None:
        if not path or not Path(path).is_file():
            return None
        if path not in self.clips:
            clip = self._decoder(path)
            if clip is None:
                return None
            self.clips[path] = clip
        return self.clips[path]

    def reload(self) -> None:
        """Project changed: stop whatever plays and (re)decode every sequence's file."""
        self._stop()
        self.displayed = None
        paths = {s.audio for s in self._project().sequences.values() if s.audio}
        self.clips = {p: c for p, c in self.clips.items() if p in paths}
        for p in paths:
            self.clip_for(p)

    def set_file(self, sid: str, path: str | None) -> bool:
        """Assign (or clear) a sequence's audio. True if it now has playable audio."""
        seq = self._project().sequences[sid]
        seq.audio = path
        ok = path is None or self.clip_for(path) is not None
        if sid == self.displayed:
            self.on_displayed(sid, restart=True)
        return path is not None and ok

    def on_displayed(self, sid: str | None, restart: bool = False) -> None:
        if sid == self.displayed and not restart:
            return
        self._stop()
        self.displayed = sid
        seq = self._project().sequences.get(sid) if sid is not None else None
        path = seq.audio if seq is not None else None
        if self.clip_for(path) is None:
            return
        if self.player is None:
            self.player = self._player_factory()
        if self.playing_path != path:
            self.player.load(path)
            self.playing_path = path
        self.player.set_position_ms(0)
        self.player.play()
        self._started_at = self._clock()

    def _stop(self) -> None:
        self._started_at = None
        if self.player is not None and self.player.is_playing():
            self.player.pause()

    def current(self) -> tuple[AudioClip, float] | None:
        """(clip, seconds into it) of the track playing now, or None. The position is
        wall-clock based (QMediaPlayer.position() is too coarse for frame-rate analysis)."""
        if self._started_at is None or self.playing_path is None:
            return None
        clip = self.clips.get(self.playing_path)
        pos = self._clock() - self._started_at
        if clip is None or pos >= clip.duration:
            return None
        return clip, pos
