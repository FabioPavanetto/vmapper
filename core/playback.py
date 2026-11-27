"""Show playback: displayed sequence + transition, autopilot, timeline cues, tempo.

Pure Python; the UI calls `tick(dt)` once per frame and reads `layers()`.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Callable

from vmapper.core.anim import Clock, TempoClock
from vmapper.core.model import Cue, Project


@dataclass
class Layer:
    sequence_id: str
    opacity: float


class Show:
    def __init__(self, project: Project, rng: random.Random | None = None) -> None:
        self.project = project
        self.tempo = TempoClock(bpm=project.bpm)
        self.audio = (0.0, 0.0, 0.0)
        self.displayed: str | None = None
        self._previous: str | None = None
        self._transition_t = 1.0         # 0 -> 1 progress of the current transition
        self._transition_len = 0.0
        self._rng = rng or random.Random()
        # autopilot
        self._ap_elapsed_s = 0.0
        self._ap_elapsed_beats = 0.0
        # timeline
        self.playhead = 0.0
        self.play_state = "Stopped"      # Playing | Paused | Stopped
        self._pending_manual: Cue | None = None
        self._active_cue: Cue | None = None   # PlaySequence cue governing an auto-blackout deadline
        self.on_displayed_changed: list[Callable[[str | None], None]] = []
        ordered = project.grid.ordered()
        if ordered:
            self.display(ordered[0], immediate=True)

    # ---------------------------------------------------------- sequences
    def display(self, sid: str | None, immediate: bool = False) -> None:
        if sid is not None and sid not in self.project.sequences:
            raise KeyError(sid)
        if sid == self.displayed:
            return
        self._previous = self.displayed
        self.displayed = sid
        dur = 0.0 if (immediate or sid is None) else self.project.sequences[sid].transition_duration
        self._transition_len = dur
        self._transition_t = 1.0 if dur <= 0 else 0.0
        self._ap_elapsed_s = self._ap_elapsed_beats = 0.0
        self._active_cue = None   # any explicit display() (manual, autopilot, blackout) cancels
                                  # a pending auto-blackout from whatever cue was showing before
        for cb in list(self.on_displayed_changed):
            cb(sid)

    def blackout(self) -> None:
        self.display(None)

    def _ordered(self) -> list[str]:
        return [s for s in self.project.grid.ordered() if not self.project.sequences[s].draft]

    def next(self) -> None:
        seqs = self._ordered()
        if not seqs:
            return
        if self.project.autopilot.direction == "Random" and len(seqs) > 1:
            self.display(self._rng.choice([s for s in seqs if s != self.displayed]))
            return
        if self.displayed not in seqs:
            self.display(seqs[0])
            return
        i = seqs.index(self.displayed) + 1
        if i >= len(seqs):
            if not self.project.autopilot.loop and self.project.autopilot.active:
                self.project.autopilot.active = False
                return
            i = 0
        self.display(seqs[i])

    def previous(self) -> None:
        seqs = self._ordered()
        if not seqs:
            return
        i = seqs.index(self.displayed) - 1 if self.displayed in seqs else 0
        self.display(seqs[i % len(seqs)])

    def layers(self) -> list[Layer]:
        """Sequences to draw this frame with their transition opacity (fade)."""
        out: list[Layer] = []
        t = self._transition_t
        if t < 1.0 and self._previous is not None and self._previous in self.project.sequences:
            out.append(Layer(self._previous, 1.0 - t))
        if self.displayed is not None:
            out.append(Layer(self.displayed, t))
        return out

    # ---------------------------------------------------------- timeline
    def play(self) -> None:
        if self._pending_manual is not None:
            cue, self._pending_manual = self._pending_manual, None
            self._apply_cue(cue)
        self.play_state = "Playing"

    def pause(self) -> None:
        self.play_state = "Paused"

    def stop(self) -> None:
        self.play_state = "Stopped"
        self.playhead = 0.0

    def seek(self, t: float) -> None:
        self.playhead = min(max(0.0, t), self.project.timeline_duration)

    def _apply_cue(self, cue: Cue) -> None:
        if cue.action == "PlaySequence":
            if cue.sequence_id is None:
                self.blackout()
            elif cue.sequence_id in self.project.sequences:
                self.display(cue.sequence_id)
            if cue.duration > 0:
                self._active_cue = cue      # display() just cleared it; re-arm the deadline
        elif cue.action == "Pause":
            self.play_state = "Paused"
        elif cue.action == "Stop":
            self.stop()
        elif cue.action == "JumpToCue":
            target = next((c for c in self.project.cues if c.id == cue.jump_cue_id), None)
            if target is not None:
                self.playhead = target.timestamp
                self._apply_cue(target) if target.action != "JumpToCue" else None

    def _advance_timeline(self, dt: float) -> None:
        if self.play_state != "Playing":
            return
        start, end = self.playhead, self.playhead + dt
        self.playhead = min(end, self.project.timeline_duration)
        for cue in sorted(self.project.cues, key=lambda c: c.timestamp):
            if start < cue.timestamp <= end or (start == 0.0 and cue.timestamp == 0.0):
                if cue.trigger == "Manual":
                    self._pending_manual = cue
                    self.playhead = cue.timestamp
                    self.play_state = "Paused"
                    return
                before = self.playhead
                self._apply_cue(cue)
                if self.play_state != "Playing" or self.playhead != before:
                    return
        # a PlaySequence cue with a duration auto-blackouts once it elapses, unless some
        # other cue already took over in the meantime (which would have cleared _active_cue)
        active = self._active_cue
        if active is not None and start < active.timestamp + active.duration <= end:
            self.blackout()
        if self.playhead >= self.project.timeline_duration:
            self.play_state = "Stopped"

    # ---------------------------------------------------------- autopilot
    def _advance_autopilot(self, dt: float) -> None:
        ap = self.project.autopilot
        if not ap.active or ap.trigger != "Duration":
            return
        self._ap_elapsed_s += dt
        self._ap_elapsed_beats += dt * self.tempo.bpm / 60.0
        due = (self._ap_elapsed_s * 1000 >= ap.duration_ms) if ap.uses_time \
            else (self._ap_elapsed_beats >= ap.duration_beats)
        if due:
            self.next()

    # ---------------------------------------------------------- frame
    def tick(self, dt: float) -> None:
        dt = max(0.0, dt)
        self.tempo.bpm = self.project.bpm
        self.tempo.advance(dt)
        if self._transition_t < 1.0:
            self._transition_t = min(1.0, self._transition_t + dt / max(self._transition_len, 1e-6))
        self._advance_timeline(dt)
        self._advance_autopilot(dt)

    def clock(self) -> Clock:
        b, m, h = self.audio
        return Clock(self.tempo.seconds, self.tempo.beats, b, m, h)
