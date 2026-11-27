"""Bridge between live input (OSC/MIDI/Art-Net) and effect AnimParams.

A ParamBindings hub keeps, per (effect-id, uniform) target, an optional input
Source. When input arrives it writes the normalised value into the AnimParam's
`value` (scalar params only) and requests a repaint. Learn mode captures the next
input source for the target being learned.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Hashable

from vmapper.core.anim import AnimParam
from vmapper.io.osc import as_float


@dataclass(frozen=True)
class Source:
    kind: str          # "osc" | "midi" | "artnet"
    key: Hashable

    def label(self) -> str:
        if self.kind == "osc":
            return f"OSC {self.key}"
        if self.kind == "midi":
            ch, typ, num = self.key
            return f"MIDI ch{ch} {typ} {num}"
        if self.kind == "artnet":
            pa, ch = self.key
            return f"Art-Net {pa}/{ch}"
        return f"{self.kind} {self.key}"


@dataclass
class Target:
    param: AnimParam
    minimum: float
    maximum: float

    def set_normalized(self, n: float) -> None:
        n = 0.0 if n < 0 else 1.0 if n > 1 else n
        self.param.value = self.minimum + n * (self.maximum - self.minimum)


class ParamBindings:
    def __init__(self) -> None:
        self._targets: dict[str, Target] = {}
        self._bindings: dict[Source, str] = {}
        self._learning: str | None = None
        self.on_changed: list[Callable[[], None]] = []       # repaint hook
        self.on_learned: list[Callable[[str, Source], None]] = []

    # ---- registry -------------------------------------------------------
    def register(self, target_id: str, param: AnimParam, minimum: float, maximum: float) -> None:
        self._targets[target_id] = Target(param, minimum, maximum)

    def binding_for(self, target_id: str) -> Source | None:
        for src, tid in self._bindings.items():
            if tid == target_id:
                return src
        return None

    def bind(self, target_id: str, source: Source) -> None:
        for s in [s for s, t in self._bindings.items() if t == target_id]:
            del self._bindings[s]
        self._bindings[source] = target_id

    def unbind(self, target_id: str) -> None:
        for s in [s for s, t in self._bindings.items() if t == target_id]:
            del self._bindings[s]

    # ---- learn ----------------------------------------------------------
    def start_learn(self, target_id: str) -> None:
        self._learning = target_id

    def cancel_learn(self) -> None:
        self._learning = None

    @property
    def learning(self) -> str | None:
        return self._learning

    # ---- input ----------------------------------------------------------
    def _dispatch(self, source: Source, normalized: float) -> None:
        if self._learning is not None:
            tid, self._learning = self._learning, None
            self.bind(tid, source)
            for cb in list(self.on_learned):
                cb(tid, source)
        tid = self._bindings.get(source)
        if tid is None:
            return
        target = self._targets.get(tid)
        if target is None:
            return
        target.set_normalized(normalized)
        for cb in list(self.on_changed):
            cb()

    def on_osc(self, address: str, args: tuple) -> None:
        if not args:
            return
        v = as_float(args[0])
        if v is not None:
            self._dispatch(Source("osc", address), v)

    def on_midi(self, channel: int, kind: str, number: int, value: int) -> None:
        self._dispatch(Source("midi", (channel, kind, number)), value / 127.0)

    def on_dmx(self, port_address: int, data: bytes) -> None:
        if self._learning is not None:
            for ch, v in enumerate(data):
                if v:
                    self._dispatch(Source("artnet", (port_address, ch)), v / 255.0)
                    return
        for src in [s for s in self._bindings if s.kind == "artnet" and s.key[0] == port_address]:
            ch = src.key[1]
            if ch < len(data):
                self._dispatch(src, data[ch] / 255.0)
