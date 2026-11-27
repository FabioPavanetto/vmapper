"""Learnable parameter bindings (OSC / MIDI / Art-Net -> parameter value).

Pure Python so it can be tested headless. Qt managers feed events in via
`BindingHub.on_osc / on_midi / on_dmx`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Hashable

from vmapper.io.osc import as_float


@dataclass(frozen=True)
class Source:
    """Identifies an input control. Examples:
    Source("osc", "/layer1/opacity"), Source("midi", (ch, "cc", 7)), Source("artnet", (port_address, channel))
    """
    kind: str
    key: Hashable


@dataclass
class Parameter:
    id: str
    minimum: float = 0.0
    maximum: float = 1.0
    value: float = 0.0
    toggle: bool = False   # bool/toggle semantic: >=0.5 turns on, flips on press for toggles
    on_change: list[Callable[[str, float], None]] = field(default_factory=list)

    def set_normalized(self, n: float) -> None:
        n = min(1.0, max(0.0, n))
        self.set_value(self.minimum + n * (self.maximum - self.minimum))

    def set_value(self, v: float) -> None:
        if v == self.value:
            return
        self.value = v
        for cb in list(self.on_change):
            cb(self.id, v)

    @property
    def normalized(self) -> float:
        span = self.maximum - self.minimum
        return 0.0 if span == 0 else (self.value - self.minimum) / span


class BindingHub:
    def __init__(self) -> None:
        self._params: dict[str, Parameter] = {}
        self._bindings: dict[Source, str] = {}
        self._learning: str | None = None
        self._last_toggle_state: dict[Source, bool] = {}
        self.on_learned: list[Callable[[str, Source], None]] = []

    # ---- registry -------------------------------------------------------
    def add_parameter(self, p: Parameter) -> Parameter:
        self._params[p.id] = p
        return p

    def parameter(self, pid: str) -> Parameter:
        return self._params[pid]

    def bind(self, pid: str, source: Source) -> None:
        if pid not in self._params:
            raise KeyError(pid)
        self._bindings[source] = pid

    def unbind(self, source: Source) -> None:
        self._bindings.pop(source, None)

    def bindings(self) -> dict[Source, str]:
        return dict(self._bindings)

    # ---- learn ----------------------------------------------------------
    def start_learn(self, pid: str) -> None:
        if pid not in self._params:
            raise KeyError(pid)
        self._learning = pid

    def cancel_learn(self) -> None:
        self._learning = None

    @property
    def learning(self) -> str | None:
        return self._learning

    # ---- input ----------------------------------------------------------
    def _dispatch(self, source: Source, normalized: float) -> None:
        if self._learning is not None:
            pid, self._learning = self._learning, None
            # one source per parameter: drop previous mapping of this parameter
            for s in [s for s, p in self._bindings.items() if p == pid]:
                del self._bindings[s]
            self._bindings[source] = pid
            for cb in list(self.on_learned):
                cb(pid, source)
        pid = self._bindings.get(source)
        if pid is None:
            return
        p = self._params[pid]
        if p.toggle:
            on = normalized >= 0.5
            if on and not self._last_toggle_state.get(source, False):
                p.set_value(p.minimum if p.value >= (p.minimum + p.maximum) / 2 else p.maximum)
            self._last_toggle_state[source] = on
        else:
            p.set_normalized(normalized)

    def on_osc(self, address: str, args: tuple) -> None:
        if not args:
            return
        v = as_float(args[0])
        if v is None:
            return
        self._dispatch(Source("osc", address), v)

    def on_midi(self, channel: int, kind: str, number: int, value: int) -> None:
        self._dispatch(Source("midi", (channel, kind, number)), value / 127.0)

    def on_dmx(self, port_address: int, data: bytes) -> None:
        # Only channels with a binding (or the first changed one while learning) matter.
        if self._learning is not None:
            for ch, v in enumerate(data):
                if v:
                    self._dispatch(Source("artnet", (port_address, ch)), v / 255.0)
                    break
        for src in [s for s in self._bindings if s.kind == "artnet" and s.key[0] == port_address]:
            ch = src.key[1]
            if ch < len(data):
                self._dispatch(src, data[ch] / 255.0)
