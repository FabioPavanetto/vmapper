"""Audio Analysis: turns the audio that is playing (Timeline + Sequence tracks) into the
Bass / Mid / High levels (0..1) that `Show.audio` carries and parameters react to."""
from __future__ import annotations

import math
from typing import Callable

import numpy as np

WINDOW = 2048                 # samples analysed per frame (~46 ms at 44.1 kHz)
FLOOR_DB = -60.0              # level 0 at this loudness, level 1 at 0 dBFS
RELEASE_S = 0.18              # how fast a level falls back after a hit (attack is instant)
_HANN = np.hanning(WINDOW).astype(np.float32)
_HANN_SUM = float(_HANN.sum())


def spectrum(window: np.ndarray, rate: int) -> tuple[np.ndarray, np.ndarray]:
    """(frequencies, amplitudes) of one window. Amplitude is scaled so a full-scale sine
    reads ~1.0 at its own frequency."""
    n = len(window)
    if n != WINDOW:
        buf = np.zeros(WINDOW, dtype=np.float32)
        buf[-min(n, WINDOW):] = window[-WINDOW:]
        window = buf
    amp = 2.0 * np.abs(np.fft.rfft(window * _HANN)) / _HANN_SUM
    return np.fft.rfftfreq(WINDOW, 1.0 / rate), amp


def band_amplitude(freqs: np.ndarray, amp: np.ndarray, lo: float, hi: float) -> float:
    """Combined amplitude of everything between lo and hi Hz (root of summed power)."""
    sel = (freqs >= lo) & (freqs < hi)
    return float(math.sqrt(float(np.sum(amp[sel] ** 2)))) if sel.any() else 0.0


def amp_to_level(a: float) -> float:
    """Loudness -> 0..1 on a dB scale (-60 dB .. 0 dB), which tracks how we hear it."""
    if a <= 1e-9:
        return 0.0
    return min(1.0, max(0.0, (20.0 * math.log10(a) - FLOOR_DB) / -FLOOR_DB))


class AudioAnalyzer:
    """Each frame: mix what is audible right now, run the FFT, fill `show.audio`."""

    def __init__(self, project_getter: Callable, timeline_audio, sequence_audio) -> None:
        self._project = project_getter
        self._timeline = timeline_audio
        self._sequences = sequence_audio
        self.spectrum: tuple[np.ndarray, np.ndarray] | None = None   # last frame, for the UI
        self._levels = [0.0, 0.0, 0.0]

    def _window(self, show) -> tuple[np.ndarray, int] | None:
        mix = None
        rate = 44100
        sources = []
        tl = self._timeline.clip
        if tl is not None and show.play_state == "Playing":
            pos = show.playhead - self._project().timeline_audio_offset
            if 0.0 <= pos < tl.duration:
                sources.append((tl, pos))
        cur = self._sequences.current()
        if cur is not None:
            sources.append(cur)
        for clip, pos in sources:
            end = int(pos * clip.rate)
            seg = clip.samples[max(0, end - WINDOW):end]
            if len(seg) < WINDOW:
                seg = np.concatenate([np.zeros(WINDOW - len(seg), dtype=np.float32), seg])
            mix = seg.copy() if mix is None else mix + seg
            rate = clip.rate
        if mix is None:
            return None
        return np.clip(mix, -1.0, 1.0), rate

    def update(self, show, dt: float) -> None:
        cfg = self._project().audio_analysis
        if not cfg.enabled:
            show.audio = (0.0, 0.0, 0.0)
            self.spectrum = None
            self._levels = [0.0, 0.0, 0.0]
            return
        win = self._window(show)
        raw = [0.0, 0.0, 0.0]
        if win is None:
            self.spectrum = None
        else:
            freqs, amp = spectrum(*win[:1], win[1])
            self.spectrum = (freqs, amp)
            for i, (lo, hi) in enumerate((cfg.bass, cfg.mid, cfg.high)):
                raw[i] = min(1.0, amp_to_level(band_amplitude(freqs, amp, lo, hi)) * cfg.band_gains[i])
        fall = math.exp(-max(dt, 0.0) / RELEASE_S)
        self._levels = [max(r, prev * fall) for r, prev in zip(raw, self._levels)]
        show.audio = (self._levels[0], self._levels[1], self._levels[2])
