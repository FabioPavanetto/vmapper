"""Animable parameters: a value that is either fixed or oscillates between left/right.

Mode names follow the reference app's AnimationModeType (Fixed, Sine, Triangle,
TrapezoidFixed, Square, SawUp, SawDown, Noise, Bass, Mid, High). Waveform shapes
and timing semantics are our own implementation.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class AnimMode(str, Enum):
    FIXED = "Fixed"
    SINE = "Sine"
    TRIANGLE = "Triangle"
    TRAPEZOID = "TrapezoidFixed"
    SQUARE = "Square"
    SAW_UP = "SawUp"
    SAW_DOWN = "SawDown"
    NOISE = "Noise"
    BASS = "Bass"
    MID = "Mid"
    HIGH = "High"


class TimeMode(str, Enum):
    BEATS = "Beats"      # cycles per beat = tempo_multiplier
    SECONDS = "Seconds"  # cycles per second = speed


@dataclass
class Clock:
    seconds: float = 0.0
    beats: float = 0.0
    bass: float = 0.0
    mid: float = 0.0
    high: float = 0.0


def _hash01(n: int) -> float:
    n = (n * 374761393 + 668265263) & 0xFFFFFFFF
    n = ((n ^ (n >> 13)) * 1274126177) & 0xFFFFFFFF
    return (n ^ (n >> 16)) / 0xFFFFFFFF


def value_noise(x: float) -> float:
    """Smooth 1-D value noise in [0, 1]."""
    i = math.floor(x)
    f = x - i
    u = f * f * (3 - 2 * f)
    return _hash01(i) * (1 - u) + _hash01(i + 1) * u


def waveform(mode: AnimMode, phase: float) -> float:
    """Normalised waveform in [0, 1] for a cycle position `phase` (cycles)."""
    p = phase - math.floor(phase)
    if mode is AnimMode.SINE:
        return 0.5 - 0.5 * math.cos(2 * math.pi * p)
    if mode is AnimMode.TRIANGLE:
        return 1 - abs(2 * p - 1)
    if mode is AnimMode.TRAPEZOID:
        # rise 0-0.25, hold high 0.25-0.5, fall 0.5-0.75, hold low 0.75-1
        if p < 0.25:
            return p * 4
        if p < 0.5:
            return 1.0
        if p < 0.75:
            return 1 - (p - 0.5) * 4
        return 0.0
    if mode is AnimMode.SQUARE:
        return 1.0 if p < 0.5 else 0.0
    if mode is AnimMode.SAW_UP:
        return p
    if mode is AnimMode.SAW_DOWN:
        return 1 - p
    if mode is AnimMode.NOISE:
        return value_noise(phase * 4)
    raise ValueError(mode)


@dataclass
class AnimParam:
    """One animable scalar/colour/point parameter.

    `value` may be a float or a tuple (colour vec4 / point vec2); left/right must
    have the same shape. In FIXED mode `value` is returned unchanged.
    """
    value: Any = 0.0
    left: Any = None
    right: Any = None
    mode: AnimMode = AnimMode.FIXED
    time_mode: TimeMode = TimeMode.BEATS
    tempo_multiplier: float = 1.0     # cycles per beat
    speed: float = 1.0                # cycles per second
    invert: bool = False
    phase: float = 0.0                # cycle offset 0..1
    minimum: float | None = None
    maximum: float | None = None

    def __post_init__(self) -> None:
        if self.left is None:
            self.left = self.minimum if self.minimum is not None and not isinstance(self.value, tuple) else self.value
        if self.right is None:
            self.right = self.maximum if self.maximum is not None and not isinstance(self.value, tuple) else self.value

    def cycle(self, clock: Clock) -> float:
        if self.time_mode is TimeMode.BEATS:
            return clock.beats * self.tempo_multiplier + self.phase
        return clock.seconds * self.speed + self.phase

    def amount(self, clock: Clock) -> float:
        """Normalised position in [0, 1] between left and right."""
        if self.mode is AnimMode.BASS:
            w = clock.bass
        elif self.mode is AnimMode.MID:
            w = clock.mid
        elif self.mode is AnimMode.HIGH:
            w = clock.high
        else:
            w = waveform(self.mode, self.cycle(clock))
        w = min(1.0, max(0.0, w))
        return 1.0 - w if self.invert else w

    def evaluate(self, clock: Clock) -> Any:
        if self.mode is AnimMode.FIXED:
            return self.value
        a = self.amount(clock)
        if isinstance(self.left, (tuple, list)):
            return tuple(l + (r - l) * a for l, r in zip(self.left, self.right))
        return float(self.left) + (float(self.right) - float(self.left)) * a

    # ---- serialisation --------------------------------------------------
    def to_json(self) -> dict:
        d: dict[str, Any] = {"value": _jsonable(self.value)}
        if self.mode is not AnimMode.FIXED:
            d.update(mode=self.mode.value, left=_jsonable(self.left), right=_jsonable(self.right),
                     timeMode=self.time_mode.value, tempoMultiplier=self.tempo_multiplier,
                     speed=self.speed, invert=self.invert, phase=self.phase)
        return d

    @classmethod
    def from_json(cls, d: dict, minimum=None, maximum=None) -> "AnimParam":
        v = _tuplify(d.get("value", 0.0))
        p = cls(value=v, left=_tuplify(d.get("left", v)), right=_tuplify(d.get("right", v)),
                mode=AnimMode(d.get("mode", "Fixed")), time_mode=TimeMode(d.get("timeMode", "Beats")),
                tempo_multiplier=float(d.get("tempoMultiplier", 1.0)), speed=float(d.get("speed", 1.0)),
                invert=bool(d.get("invert", False)), phase=float(d.get("phase", 0.0)),
                minimum=minimum, maximum=maximum)
        return p


def _jsonable(v):
    return list(v) if isinstance(v, tuple) else v


def _tuplify(v):
    return tuple(v) if isinstance(v, list) else v


@dataclass
class TempoClock:
    """Beat clock with BPM, tap tempo and bar reset."""
    bpm: float = 120.0
    beats_per_bar: int = 4
    _beats: float = 0.0
    _seconds: float = 0.0
    _taps: list[float] = field(default_factory=list)

    def advance(self, dt: float) -> None:
        self._seconds += dt
        self._beats += dt * self.bpm / 60.0

    @property
    def beats(self) -> float:
        return self._beats

    @property
    def seconds(self) -> float:
        return self._seconds

    def reset_bar(self) -> None:
        self._beats = math.floor(self._beats / self.beats_per_bar + 0.5) * self.beats_per_bar

    def set_bpm(self, bpm: float) -> None:
        self.bpm = min(999.0, max(1.0, float(bpm)))

    def tap(self, now: float) -> float | None:
        """Register a tap at time `now` (s). Returns new BPM once 2+ taps within 2 s gaps."""
        if self._taps and now - self._taps[-1] > 2.0:
            self._taps.clear()
        self._taps.append(now)
        self._taps = self._taps[-8:]
        if len(self._taps) < 2:
            return None
        gaps = [b - a for a, b in zip(self._taps, self._taps[1:])]
        self.set_bpm(60.0 / (sum(gaps) / len(gaps)))
        return self.bpm
