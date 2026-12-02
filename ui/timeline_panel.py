"""Timeline panel: transport, playhead ruler and cue markers on the live Show."""
from __future__ import annotations

import dataclasses
import time
from pathlib import Path

from PySide6.QtCore import QLineF, QRectF, Qt, Signal
from PySide6.QtGui import (QColor, QDragEnterEvent, QDropEvent, QKeyEvent, QKeySequence, QMouseEvent,
                           QPainter, QPen, QWheelEvent)
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QSlider, QMenu, QMessageBox, QDoubleSpinBox, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QScrollBar, QSizePolicy, QVBoxLayout, QWidget)

from vmapper.core.model import JUMP_TO_START, Cue, new_id
from vmapper.core.playback import Show
from vmapper.ui.controller import SceneController

SEQUENCE_MIME = "application/x-vmapper-sequence"
TIME_TRACK_H = 22              # px: ruler / time labels on top
AUDIO_TRACK_H = 56             # px: waveform track at the bottom (only when audio is loaded)
CUE_HIT_PX = 7.0
RESIZE_HIT_PX = 8.0
DEFAULT_CUE_DURATION = 5.0     # seconds; how long a dropped/added scene stays visible by default
MIN_CUE_DURATION = 0.1
MAX_ZOOM = 2000.0
ZOOM_STEP = 1.25               # per wheel notch / zoom button press
NUDGE = 0.001                  # arrow keys move the cue / playhead by 1 ms
_TICK_STEPS = (0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60,
               120, 300, 600, 1800, 3600)


_cue_clipboard: Cue | None = None     # shared by every ruler: copy in one, paste in another


def format_time(t: float) -> str:
    """mm:ss.mmm (hours folded into minutes)."""
    t = max(0.0, t)
    ms = int(round(t * 1000))
    return f"{ms // 60000:02d}:{(ms // 1000) % 60:02d}.{ms % 1000:03d}"


def parse_time(text: str) -> float | None:
    """Accepts 'mm:ss.mmm', 'ss.mmm' or plain seconds; None if unparseable."""
    try:
        parts = text.strip().replace(",", ".").split(":")
        secs = 0.0
        for p in parts:
            secs = secs * 60 + float(p)
        return secs if secs >= 0 else None
    except ValueError:
        return None


class CueRuler(QWidget):
    seek = Signal(float)
    cueSelected = Signal(object)     # str (cue id) or None
    cueDropped = Signal(str)         # id of a cue just created by dropping a sequence tile
    viewChanged = Signal()           # zoom or horizontal scroll changed
    cueEdited = Signal(str)          # a cue was changed from the ruler (nudged) -> refresh panels

    def __init__(self, controller: SceneController, show: Show, parent=None) -> None:
        super().__init__(parent)
        self.ctl = controller
        self.show_obj = show
        self.setMinimumHeight(90)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.selected_cue_id: str | None = None
        self._resizing: Cue | None = None
        self._moving: tuple[Cue, float, float] | None = None   # (cue, press time, cue timestamp at press)
        self._scrubbing = False
        self._panning: tuple[float, float] | None = None   # (start x, start view_start)
        self.zoom = 1.0            # 1 = whole timeline fits the widget
        self.view_start = 0.0      # seconds at the left edge

    # ---- view (zoom / scroll) ---------------------------------------------------------
    def _duration(self) -> float:
        return max(self.ctl.project.timeline_duration, 1e-6)

    def visible_duration(self) -> float:
        return self._duration() / self.zoom

    def _clamp_view(self) -> None:
        self.zoom = min(max(self.zoom, 1.0), MAX_ZOOM)
        self.view_start = min(max(self.view_start, 0.0), self._duration() - self.visible_duration())

    def set_view(self, zoom: float | None = None, view_start: float | None = None,
                 anchor_x: float | None = None) -> None:
        """Change zoom and/or left edge. With `anchor_x`, the time under that
        widget x stays put while zooming (zoom towards the cursor)."""
        if zoom is not None:
            anchor = self.view_start + (anchor_x if anchor_x is not None else self.width() / 2) \
                / max(self.width(), 1) * self.visible_duration()
            frac = (anchor_x if anchor_x is not None else self.width() / 2) / max(self.width(), 1)
            self.zoom = zoom
            self.zoom = min(max(self.zoom, 1.0), MAX_ZOOM)
            self.view_start = anchor - frac * self.visible_duration()
        if view_start is not None:
            self.view_start = view_start
        self._clamp_view()
        self.viewChanged.emit()
        self.update()

    def zoom_by(self, factor: float, anchor_x: float | None = None) -> None:
        self.set_view(zoom=self.zoom * factor, anchor_x=anchor_x)

    def ensure_visible(self, t: float) -> None:
        """Scroll (not zoom) so time `t` is inside the view -- 'scroll follows playhead'."""
        vis = self.visible_duration()
        if t < self.view_start or t > self.view_start + vis:
            self.set_view(view_start=t - vis * 0.1)

    def _x_to_t(self, x: float) -> float:
        t = self.view_start + x / max(self.width(), 1) * self.visible_duration()
        return min(max(0.0, t), self._duration())

    def _t_to_x(self, t: float) -> float:
        return (t - self.view_start) / self.visible_duration() * self.width()

    def _audio_h(self) -> int:
        return AUDIO_TRACK_H if self.ctl.timeline_audio.clip is not None else 0

    def _cue_track(self) -> tuple[float, float]:
        """(top, bottom) y of the cue track: between the time ruler and the waveform."""
        return float(TIME_TRACK_H), float(self.height() - self._audio_h() - 2)

    def _cue_rect(self, cue: Cue) -> QRectF:
        x0 = self._t_to_x(cue.timestamp)
        x1 = self._t_to_x(cue.timestamp + cue.duration) if cue.duration > 0 else x0
        top, bottom = self._cue_track()
        return QRectF(x0, top, max(x1 - x0, 1.0), bottom - top)

    def _cue_at(self, x: float, y: float) -> Cue | None:
        for cue in self.ctl.project.cues:
            r = self._cue_rect(cue)
            if cue.duration > 0:
                if r.left() - CUE_HIT_PX <= x <= r.right() + CUE_HIT_PX:
                    return cue
            elif abs(self._t_to_x(cue.timestamp) - x) <= CUE_HIT_PX:
                return cue
        return None

    def _resize_handle_at(self, x: float) -> Cue | None:
        for cue in self.ctl.project.cues:
            if cue.duration > 0 and abs(self._t_to_x(cue.timestamp + cue.duration) - x) <= RESIZE_HIT_PX:
                return cue
        return None

    def select_cue(self, cid: str | None) -> None:
        self.selected_cue_id = cid
        self.cueSelected.emit(cid)
        self.update()

    def paintEvent(self, _e) -> None:
        qp = QPainter(self)
        qp.fillRect(self.rect(), QColor("#1a1a1a"))
        qp.fillRect(QRectF(0, 0, self.width(), TIME_TRACK_H), QColor("#141414"))
        self._paint_waveform(qp)
        dur = self.ctl.project.timeline_duration
        qp.setPen(QPen(QColor("#555")))
        # smallest "nice" step that keeps labels at least ~70 px apart at this zoom
        px_per_s = self.width() / self.visible_duration()
        step = next((s_ for s_ in _TICK_STEPS if s_ * px_per_s >= 70), _TICK_STEPS[-1])
        t = int(self.view_start / step) * step
        end = min(dur, self.view_start + self.visible_duration())
        while t <= end + step:
            x = self._t_to_x(t)
            if t <= dur:
                qp.drawLine(int(x), TIME_TRACK_H - 8, int(x), TIME_TRACK_H)
                label = format_time(t) if step < 1 else format_time(t)[:5]
                qp.drawText(int(x) + 2, TIME_TRACK_H - 10, label)
            t += step
        for cue in self.ctl.project.cues:
            selected = cue.id == self.selected_cue_id
            color = QColor(cue.display_color(self.ctl.project))
            if not cue.is_active(self.ctl.project):
                color = QColor("#6a6a6a")        # target deleted: only a marker now
            if cue.duration > 0:
                # a resizable block spanning [timestamp, timestamp + duration] -- this is
                # "how long the scene stays visible" that the user can drag the right edge of
                r = self._cue_rect(cue)
                fill = QColor(color)
                fill.setAlpha(110 if selected else 70)
                qp.setPen(QPen(color, 2 if selected else 1))
                qp.setBrush(fill)
                qp.drawRect(r)
                # resize grip on the right edge
                qp.setBrush(QColor("#ffffff") if selected else color)
                qp.setPen(Qt.PenStyle.NoPen)
                qp.drawRect(QRectF(r.right() - 2, r.top(), 4, r.height()))
            else:
                x = self._t_to_x(cue.timestamp)
                qp.setPen(QPen(color, 3 if selected else 2))
                top, bottom = self._cue_track()
                qp.drawLine(int(x), int(top), int(x), int(bottom))
                size = 10 if selected else 8
                qp.setBrush(color)
                qp.drawRect(QRectF(x - size / 2, top, size, size))
            if cue.name:
                qp.setPen(QColor("#dddddd"))
                r_ = self._cue_rect(cue)
                lx = r_.left() + 8 if cue.duration <= 0 else r_.left() + 4
                qp.drawText(int(lx), int(r_.bottom()) - 4, cue.name)
            if selected:
                qp.setPen(QPen(QColor("#ffffff"), 1.5))
                qp.setBrush(Qt.BrushStyle.NoBrush)
                br = self._cue_rect(cue) if cue.duration > 0 else QRectF(
                    self._t_to_x(cue.timestamp) - 6, self._cue_track()[0] - 2, 12, 12)
                qp.drawRect(br.adjusted(-2, -2, 2, 2))
        x = self._t_to_x(self.show_obj.playhead)
        qp.setPen(QPen(QColor("#ffffff"), 1))
        qp.drawLine(int(x), 0, int(x), self.height())

    def _paint_waveform(self, qp: QPainter) -> None:
        clip = self.ctl.timeline_audio.clip
        if clip is None:
            return
        h = AUDIO_TRACK_H
        top = self.height() - h
        qp.fillRect(QRectF(0, top, self.width(), h), QColor("#101820"))
        mid = top + h / 2
        qp.setPen(QPen(QColor("#2a3a4a"), 1))
        qp.drawLine(0, int(mid), self.width(), int(mid))
        offset = self.ctl.project.timeline_audio_offset
        cols = max(1, self.width())
        t0 = self.view_start - offset
        lo, hi = clip.waveform_columns(t0, t0 + self.visible_duration(), cols)
        scale = (h / 2 - 3) / clip.peak_level
        qp.setPen(QPen(QColor("#4aa3ff"), 1))
        lines = [QLineF(i + 0.5, mid - hi[i] * scale, i + 0.5, mid - lo[i] * scale)
                 for i in range(cols) if hi[i] != 0.0 or lo[i] != 0.0]
        qp.drawLines(lines)
        # clip start / end markers
        qp.setPen(QPen(QColor("#2b6cb0"), 1, Qt.PenStyle.DashLine))
        for t in (offset, offset + clip.duration):
            x = self._t_to_x(t)
            if 0 <= x <= self.width():
                qp.drawLine(int(x), int(top), int(x), self.height())

    def mousePressEvent(self, e: QMouseEvent) -> None:
        self.setFocus()
        pos = e.position()
        if e.button() == Qt.MouseButton.MiddleButton:
            self._panning = (pos.x(), self.view_start)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        handle_cue = self._resize_handle_at(pos.x())
        if handle_cue is not None:
            self.select_cue(handle_cue.id)
            self._resizing = handle_cue
            return
        cue = self._cue_at(pos.x(), pos.y())
        if cue is not None:
            self.select_cue(cue.id)
            if e.button() == Qt.MouseButton.LeftButton:
                self._moving = (cue, self._x_to_t(pos.x()), cue.timestamp)
            return
        self.select_cue(None)
        self._scrubbing = True
        self.seek.emit(self._x_to_t(pos.x()))

    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if self._panning is not None:
            x0, start0 = self._panning
            dt = (x0 - e.position().x()) / max(self.width(), 1) * self.visible_duration()
            self.set_view(view_start=start0 + dt)
            return
        if self._scrubbing:
            self.seek.emit(self._x_to_t(e.position().x()))
            return
        if self._moving is not None:
            # drag the whole cue (block or marker) along the timeline, keeping its duration
            cue, t_press, ts0 = self._moving
            new_ts = ts0 + self._x_to_t(e.position().x()) - t_press
            lo, hi = self._move_bounds(cue, ts0)
            cue.timestamp = min(max(lo, new_ts), hi)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self.cueEdited.emit(cue.id)
            self.update()
            return
        if self._resizing is not None:
            t = self._x_to_t(e.position().x())
            cue = self._resizing
            limit = self._next_block_start(cue, cue.timestamp) - cue.timestamp   # never over the next block
            cue.duration = min(max(MIN_CUE_DURATION, t - cue.timestamp), max(limit, MIN_CUE_DURATION))
            self.update()
            return
        if self._resize_handle_at(e.position().x()) is not None:
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        elif (hover := self._cue_at(e.position().x(), e.position().y())) is not None:
            self.setCursor(Qt.CursorShape.OpenHandCursor)        # grab to move it
            self.setToolTip("" if hover.is_active(self.ctl.project)
                            else "Inactive: the sequence / cue this cue targets was deleted")
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:
        self._resizing = None
        self._scrubbing = False
        if self._moving is not None:
            self._moving = None
            self.setCursor(Qt.CursorShape.ArrowCursor)
        if self._panning is not None:
            self._panning = None
            self.setCursor(Qt.CursorShape.ArrowCursor)

    def wheelEvent(self, e: QWheelEvent) -> None:
        """Vertical wheel zooms around the cursor; Shift+wheel or a horizontal
        wheel/trackpad swipe scrolls sideways."""
        dx, dy = e.angleDelta().x(), e.angleDelta().y()
        if e.modifiers() & Qt.KeyboardModifier.ShiftModifier or abs(dx) > abs(dy):
            delta = dx if abs(dx) > abs(dy) else dy
            self.set_view(view_start=self.view_start - delta / 120.0 * self.visible_duration() * 0.1)
        elif dy:
            self.zoom_by(ZOOM_STEP if dy > 0 else 1 / ZOOM_STEP, anchor_x=e.position().x())
        e.accept()

    def keyPressEvent(self, e: QKeyEvent) -> None:
        """Left/Right nudge the selected cue by 1 ms (or the playhead if no cue is selected)."""
        if e.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            sign = -1.0 if e.key() == Qt.Key.Key_Left else 1.0
            cue = next((c for c in self.ctl.project.cues if c.id == self.selected_cue_id), None)
            if cue is not None:
                lo, hi = self._move_bounds(cue, cue.timestamp)
                cue.timestamp = min(max(lo, cue.timestamp + sign * NUDGE), hi)
                self.cueEdited.emit(cue.id)
                self.update()
            else:
                self.seek.emit(min(max(0.0, self.show_obj.playhead + sign * NUDGE), self._duration()))
            e.accept()
            return
        if e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_selected()
            e.accept()
            return
        if e.matches(QKeySequence.StandardKey.Copy):
            self.copy_selected()
        elif e.matches(QKeySequence.StandardKey.Cut):
            self.copy_selected()
            self.delete_selected()
        elif e.matches(QKeySequence.StandardKey.Paste):
            self.paste_at(self.show_obj.playhead)
        else:
            super().keyPressEvent(e)
            return
        e.accept()

    # ---- cue editing -------------------------------------------------------------------
    def _selected(self) -> Cue | None:
        return next((c for c in self.ctl.project.cues if c.id == self.selected_cue_id), None)

    # ---- scene blocks never overlap ---------------------------------------------------
    def _blocks(self, exclude: Cue | None = None) -> list[Cue]:
        return sorted((c for c in self.ctl.project.cues if c.duration > 0 and c is not exclude),
                      key=lambda c: c.timestamp)

    def _next_block_start(self, cue: Cue, ts: float) -> float:
        return min((b.timestamp for b in self._blocks(cue) if b.timestamp >= ts), default=self._duration())

    def _move_bounds(self, cue: Cue, ts0: float) -> tuple[float, float]:
        """Where `cue` may go while dragged from `ts0`: a scene block stops against the end
        of the block before it and the start of the block after it (no overlapping, no
        jumping over); a marker can go anywhere on the timeline."""
        if cue.duration <= 0:
            return 0.0, self._duration()
        others = self._blocks(cue)
        lo = max((b.timestamp + b.duration for b in others if b.timestamp < ts0), default=0.0)
        hi = min((b.timestamp for b in others if b.timestamp >= ts0), default=self._duration()) - cue.duration
        lo = min(lo, ts0)
        return lo, max(hi, lo)

    def free_slot(self, t: float, duration: float) -> tuple[float, float] | None:
        """(start, duration) for a new scene block wanted at `t`: inside an existing block it
        starts at that block's end; it is shortened to fit before the next block. None if
        there is no room at all from there on."""
        t = min(max(0.0, t), self._duration())
        blocks = self._blocks()
        for b in blocks:
            if b.timestamp <= t < b.timestamp + b.duration:
                t = b.timestamp + b.duration
        while True:
            nxt = min((b.timestamp for b in blocks if b.timestamp >= t), default=self._duration())
            room = nxt - t
            if room >= MIN_CUE_DURATION:
                return t, min(duration, room)
            after = [b for b in blocks if b.timestamp >= t]
            if not after:
                return None
            t = after[0].timestamp + after[0].duration       # try the gap after that block

    def add_cue(self, t: float, action: str = "None", **kw) -> Cue | None:
        if kw.get("duration", 0.0) > 0:
            slot = self.free_slot(t, kw["duration"])
            if slot is None:
                return None
            t, kw["duration"] = slot
        cue = Cue(new_id("cue"), min(max(0.0, t), self._duration()), action, **kw)
        self.ctl.project.cues.append(cue)
        self.select_cue(cue.id)
        return cue

    def delete_selected(self) -> None:
        cue = self._selected()
        if cue is None:
            return
        self.ctl.project.cues = [c for c in self.ctl.project.cues if c.id != cue.id]
        self.select_cue(None)

    def copy_selected(self) -> None:
        global _cue_clipboard
        cue = self._selected()
        if cue is not None:
            _cue_clipboard = dataclasses.replace(cue)

    def paste_at(self, t: float) -> Cue | None:
        if _cue_clipboard is None:
            return None
        t, dur = min(max(0.0, t), self._duration()), _cue_clipboard.duration
        if dur > 0:
            slot = self.free_slot(t, dur)
            if slot is None:
                return None
            t, dur = slot
        cue = dataclasses.replace(_cue_clipboard, id=new_id("cue"), timestamp=t, duration=dur)
        self.ctl.project.cues.append(cue)
        self.select_cue(cue.id)
        return cue

    def mouseDoubleClickEvent(self, e: QMouseEvent) -> None:
        """Double-click on empty track: drop a "None" marker there."""
        if e.button() != Qt.MouseButton.LeftButton:
            return
        if self._cue_at(e.position().x(), e.position().y()) is None:
            self.add_cue(self._x_to_t(e.position().x()), "None")

    def build_context_menu(self, x: float, y: float) -> QMenu:
        """Right-click menu: on a cue -> Copy/Cut/Delete; on empty track -> add a cue
        of any action at that time. Built separately from `contextMenuEvent` so it can be
        inspected without running a modal menu."""
        menu = QMenu(self)

        def submenu(parent: QMenu, title: str) -> QMenu:
            # parented explicitly: `addMenu(title)` can hand ownership to the Python wrapper,
            # which would delete the submenu as soon as this function's locals go away
            m = QMenu(title, parent)
            parent.addMenu(m)
            return m
        t = self._x_to_t(x)
        cue = self._cue_at(x, y)
        if cue is not None:
            self.select_cue(cue.id)
            menu.addAction("Copy", self.copy_selected)
            menu.addAction("Cut", lambda: (self.copy_selected(), self.delete_selected()))
            menu.addAction("Delete", self.delete_selected)
            if _cue_clipboard is not None:
                menu.addAction("Paste", lambda: self.paste_at(t))
            return menu
        add = submenu(menu, "Add cue")
        play = submenu(add, "Play")
        play.addAction("Blackout", lambda: self.add_cue(t, "PlaySequence", sequence_id=None, name="Blackout"))
        for sid, seq in self.ctl.project.sequences.items():
            play.addAction(seq.name, lambda _=False, s_=sid, n=seq.name: self.add_cue(
                t, "PlaySequence", sequence_id=s_, name=n, duration=DEFAULT_CUE_DURATION))
        add.addAction("Pause", lambda: self.add_cue(t, "Pause"))
        add.addAction("Stop", lambda: self.add_cue(t, "Stop"))
        jump = submenu(add, "Jump to")
        jump.addAction("Start", lambda: self.add_cue(t, "JumpToCue", jump_cue_id=JUMP_TO_START))
        for c in self.ctl.project.cues:
            jump.addAction(c.name or f"Cue @ {c.timestamp:.3f}s",
                           lambda _=False, cid=c.id: self.add_cue(t, "JumpToCue", jump_cue_id=cid))
        add.addAction("None (marker)", lambda: self.add_cue(t, "None"))
        if _cue_clipboard is not None:
            menu.addAction("Paste", lambda: self.paste_at(t))
        return menu

    def contextMenuEvent(self, e) -> None:
        self.build_context_menu(e.pos().x(), e.pos().y()).exec(e.globalPos())

    # ---- drop a Sequence tile from the Sequencer panel to add a PlaySequence cue -------
    def dragEnterEvent(self, e: QDragEnterEvent) -> None:
        if e.mimeData().hasFormat(SEQUENCE_MIME):
            e.acceptProposedAction()

    def dragMoveEvent(self, e: QDragEnterEvent) -> None:
        if e.mimeData().hasFormat(SEQUENCE_MIME):
            e.acceptProposedAction()

    def dropEvent(self, e: QDropEvent) -> None:
        if not e.mimeData().hasFormat(SEQUENCE_MIME):
            return
        sid = bytes(e.mimeData().data(SEQUENCE_MIME)).decode("utf-8")
        if sid not in self.ctl.project.sequences:
            return
        cue = self.add_cue(self._x_to_t(e.position().x()), "PlaySequence", sequence_id=sid,
                           name=self.ctl.project.sequences[sid].name, duration=DEFAULT_CUE_DURATION)
        if cue is None:
            return                                   # no free room left on the timeline there
        self.cueDropped.emit(cue.id)
        e.acceptProposedAction()


class TimelinePanel(QWidget):
    heightToggleRequested = Signal()

    def __init__(self, controller: SceneController, show: Show, parent=None) -> None:
        super().__init__(parent)
        self.ctl = controller
        self.show_obj = show
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)

        from vmapper.ui.flow_layout import flow_host
        # transport / tools wrap onto a second line when the panel is narrow, instead of
        # forcing the panel -- and the whole window -- wider
        bar_host, bar = flow_host(6)
        bar.addWidget(QLabel("Timeline"))
        self.play_btn = QPushButton("\u25b6")
        self.play_btn.clicked.connect(self._play)
        self.stop_btn = QPushButton("\u25a0")
        self.stop_btn.clicked.connect(self._stop)
        self.prev_btn = QPushButton("\u23ee")
        self.prev_btn.setToolTip("Previous cue")
        self.prev_btn.clicked.connect(lambda: self._jump_cue(-1))
        self.next_btn = QPushButton("\u23ed")
        self.next_btn.setToolTip("Next cue")
        self.next_btn.clicked.connect(lambda: self._jump_cue(1))
        bar.addWidget(self.prev_btn)
        bar.addWidget(self.play_btn)
        bar.addWidget(self.stop_btn)
        bar.addWidget(self.next_btn)
        bar.addStretch(1)

        bar.addWidget(QLabel("Add cue:"))
        self.cue_action = QComboBox()
        self.cue_action.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cue_action.setMinimumContentsLength(8)
        self.cue_action.addItems(["PlaySequence", "Pause", "Stop", "JumpToCue", "None"])
        bar.addWidget(self.cue_action)
        add = QPushButton("+ at playhead")
        add.clicked.connect(self._add_cue)
        bar.addWidget(add)
        self.position = QLineEdit("00:00.000")
        self.position.setFixedWidth(84)
        self.position.setToolTip("Playhead position (mm:ss.mmm) - type a time and press Enter")
        self.position.editingFinished.connect(self._position_edited)
        bar.addWidget(self.position)
        bar.addStretch(1)
        self.zoom_out_btn = QPushButton("\u2212")
        self.zoom_out_btn.setFixedWidth(28)
        self.zoom_out_btn.setToolTip("Zoom out")
        bar.addWidget(self.zoom_out_btn)
        self.zoom_in_btn = QPushButton("+")
        self.zoom_in_btn.setFixedWidth(28)
        self.zoom_in_btn.setToolTip("Zoom in")
        bar.addWidget(self.zoom_in_btn)
        self.settings_btn = QPushButton("\u2699")
        self.settings_btn.setFixedWidth(30)
        self.settings_btn.setToolTip("Timeline settings")
        self.settings_btn.clicked.connect(self.open_settings)
        bar.addWidget(self.settings_btn)
        self.height_btn = QPushButton("\u21d5")
        self.height_btn.setFixedWidth(30)
        self.height_btn.setToolTip("Expand / shrink the Timeline height")
        self.height_btn.clicked.connect(self.heightToggleRequested.emit)
        bar.addWidget(self.height_btn)
        self._build_settings_dialog()
        lay.addWidget(bar_host)

        abar_host, abar = flow_host(6)
        abar.addWidget(QLabel("Audio"))
        self.add_audio_btn = QPushButton("Add audio\u2026")
        self.add_audio_btn.clicked.connect(self._add_audio)
        abar.addWidget(self.add_audio_btn)
        self.audio_name = QLabel("")
        # a long file name is clipped instead of widening the panel (full path in the tooltip)
        self.audio_name.setMaximumWidth(240)
        abar.addWidget(self.audio_name)
        abar.addSpacing(12)
        abar.addWidget(QLabel("Start at"))
        self.audio_offset = QLineEdit("00:00.000")
        self.audio_offset.setFixedWidth(84)
        self.audio_offset.setToolTip("Where on the Timeline the audio starts (mm:ss.mmm)")
        self.audio_offset.editingFinished.connect(self._audio_offset_edited)
        abar.addWidget(self.audio_offset)
        self.remove_audio_btn = QPushButton("Remove")
        self.remove_audio_btn.clicked.connect(self._remove_audio)
        abar.addWidget(self.remove_audio_btn)
        abar.addStretch(1)
        lay.addWidget(abar_host)

        self.ruler = CueRuler(controller, show)
        self.ruler.seek.connect(self._seek)
        lay.addWidget(self.ruler, 1)
        self.scroll = QScrollBar(Qt.Orientation.Horizontal)
        self.scroll.valueChanged.connect(self._scrolled)
        lay.addWidget(self.scroll)
        self.zoom_in_btn.clicked.connect(lambda: self.ruler.zoom_by(ZOOM_STEP))
        self.zoom_out_btn.clicked.connect(lambda: self.ruler.zoom_by(1 / ZOOM_STEP))
        self.ruler.viewChanged.connect(self._sync_scrollbar)
        self._sync_scrollbar()
        controller.projectChanged.connect(self._refresh_audio_bar)
        self._refresh_audio_bar()

    # ---- timeline audio ------------------------------------------------------------
    def load_audio(self, path: str | None) -> bool:
        """Put an audio file on the timeline (None removes it). False if it can't be decoded."""
        self.ctl.begin_change()
        if path:
            from vmapper.ui.busy import busy
            with busy(self, f"Loading audio \u201c{Path(path).name}\u201d\u2026"):
                ok = self.ctl.timeline_audio.set_file(path)
        else:
            ok = self.ctl.timeline_audio.set_file(path)
        if path and not ok:
            self.ctl.timeline_audio.set_file(None)
        self._refresh_audio_bar()
        return ok or path is None

    def _add_audio(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Add audio", "", "Audio (*.wav *.mp3 *.aif *.aiff *.flac *.ogg *.m4a *.aac);;All files (*)")
        if path and not self.load_audio(path):
            QMessageBox.warning(self, "Add audio", "That file could not be decoded as audio.")

    def _remove_audio(self) -> None:
        self.load_audio(None)

    def _audio_offset_edited(self) -> None:
        t = parse_time(self.audio_offset.text())
        if t is not None:
            self.ctl.begin_change()
            self.ctl.project.timeline_audio_offset = t
        self._refresh_audio_bar()
        self.ruler.update()
        self.audio_offset.clearFocus()

    def _refresh_audio_bar(self) -> None:
        clip = self.ctl.timeline_audio.clip
        path = self.ctl.project.timeline_audio
        text = f"{Path(path).name}  ({format_time(clip.duration)})" if clip is not None else "(no audio)"
        self.audio_name.setText(self.audio_name.fontMetrics().elidedText(
            text, Qt.TextElideMode.ElideMiddle, self.audio_name.maximumWidth()))
        self.audio_name.setToolTip(path or "")
        self.audio_offset.setText(format_time(self.ctl.project.timeline_audio_offset))
        self.audio_offset.setEnabled(clip is not None)
        self.remove_audio_btn.setEnabled(clip is not None)
        self.ruler.update()

    # ---- settings dialog ---------------------------------------------------------
    def _build_settings_dialog(self) -> None:
        p = self.ctl.project
        self.settings_dialog = dlg = QDialog(self)
        dlg.setWindowTitle("Timeline Settings")
        form = QFormLayout(dlg)
        self.length = QDoubleSpinBox()
        self.length.setRange(1.0, 24 * 3600.0)
        self.length.setDecimals(3)
        self.length.setSuffix(" s")
        self.length.setValue(p.timeline_duration)
        self.length.setToolTip("One loop of the timeline; at the end the playhead starts over")
        self.length.valueChanged.connect(self._set_length)
        form.addRow("Timeline length", self.length)
        prow = QWidget()
        pl = QHBoxLayout(prow)
        pl.setContentsMargins(0, 0, 0, 0)
        self.pause_override = QCheckBox()
        self.pause_override.setToolTip("While the timeline is paused, temporarily replace the output's master opacity")
        self.pause_opacity = QSlider(Qt.Orientation.Horizontal)
        self.pause_opacity.setRange(0, 100)
        self.pause_opacity_label = QLabel()
        pl.addWidget(self.pause_override)
        pl.addWidget(self.pause_opacity, 1)
        pl.addWidget(self.pause_opacity_label)
        self.pause_override.toggled.connect(self._apply_pause_opacity)
        self.pause_opacity.valueChanged.connect(self._apply_pause_opacity)
        form.addRow("Master opacity when paused", prow)
        self.follow = QCheckBox()
        self.follow.setChecked(True)
        self.follow.setToolTip("Scroll follows the playhead")
        form.addRow("Scroll follows playhead", self.follow)
        close = QPushButton("Close")
        close.clicked.connect(dlg.accept)
        form.addRow(close)
        self._load_settings()

    def _load_settings(self) -> None:
        p = self.ctl.project
        for w in (self.length, self.pause_override, self.pause_opacity):
            w.blockSignals(True)
        self.length.setValue(p.timeline_duration)
        self.pause_override.setChecked(p.timeline_pause_opacity is not None)
        self.pause_opacity.setValue(int(round((p.timeline_pause_opacity if p.timeline_pause_opacity is not None
                                               else 0.0) * 100)))
        for w in (self.length, self.pause_override, self.pause_opacity):
            w.blockSignals(False)
        self.pause_opacity.setEnabled(self.pause_override.isChecked())
        self.pause_opacity_label.setText(f"{self.pause_opacity.value()} %")

    def open_settings(self) -> None:
        self._load_settings()
        self.settings_dialog.show()
        self.settings_dialog.raise_()

    def _apply_pause_opacity(self, *_a) -> None:
        on = self.pause_override.isChecked()
        self.ctl.project.timeline_pause_opacity = self.pause_opacity.value() / 100.0 if on else None
        self.pause_opacity.setEnabled(on)
        self.pause_opacity_label.setText(f"{self.pause_opacity.value()} %")

    def _play(self) -> None:
        self.show_obj.play() if self.show_obj.play_state != "Playing" else self.show_obj.pause()

    def _stop(self) -> None:
        self.show_obj.stop()

    def _jump_cue(self, direction: int) -> None:
        cue = self.show_obj.jump_to_adjacent_cue(direction)
        if cue is not None:
            self.ruler.ensure_visible(cue.timestamp)
            self.ruler.update()

    def _seek(self, t: float) -> None:
        self.show_obj.seek(t)
        self.ruler.update()

    def _set_length(self, v: float) -> None:
        self.ctl.project.timeline_duration = v
        for cue in self.ctl.project.cues:          # cues cut off by a shorter timeline go to its end
            if cue.timestamp > v:
                cue.timestamp = v
        if self.show_obj.playhead > v:
            self.show_obj.seek(v)
        self.ruler.set_view()       # re-clamp the view to the new length
        self.ruler.update()

    def _position_edited(self) -> None:
        t = parse_time(self.position.text())
        if t is not None:
            self._seek(min(t, self.ctl.project.timeline_duration))
        self.position.clearFocus()

    # scrollbar works in milliseconds; page = the visible window
    def _sync_scrollbar(self) -> None:
        r = self.ruler
        vis_ms = int(r.visible_duration() * 1000)
        total_ms = int(r._duration() * 1000)
        self.scroll.blockSignals(True)
        self.scroll.setRange(0, max(0, total_ms - vis_ms))
        self.scroll.setPageStep(max(1, vis_ms))
        self.scroll.setSingleStep(max(1, vis_ms // 20))
        self.scroll.setValue(int(r.view_start * 1000))
        self.scroll.setEnabled(r.zoom > 1.0)
        self.scroll.blockSignals(False)

    def _scrolled(self, ms: int) -> None:
        self.ruler.set_view(view_start=ms / 1000.0)

    def _add_cue(self) -> None:
        action = self.cue_action.currentText()
        sid = self.ctl.sequence_id if action == "PlaySequence" else None
        duration = DEFAULT_CUE_DURATION if action == "PlaySequence" else 0.0
        self.ruler.add_cue(self.show_obj.playhead, action, sequence_id=sid, duration=duration)
        self.ruler.update()

    def _paint_play_button(self) -> None:
        """Play/Pause has 3 looks: stopped (play icon), playing (pause icon), paused
        (pause icon blinking) -- so a paused timeline can't be mistaken for a stopped one."""
        state = self.show_obj.play_state
        self.play_btn.setText("\u25b6" if state == "Stopped" else "\u2016")
        blink_on = state == "Paused" and int(time.monotonic() * 2) % 2 == 0
        css = "QPushButton { background: #ff9f0a; color: #141414; }" if blink_on else ""
        if self.play_btn.styleSheet() != css:
            self.play_btn.setStyleSheet(css)
        self.play_btn.setToolTip({"Stopped": "Play", "Playing": "Pause", "Paused": "Resume (paused)"}[state])

    def refresh(self) -> None:
        t = self.show_obj.playhead
        if not self.position.hasFocus():
            self.position.setText(format_time(t))
        if self.follow.isChecked() and self.show_obj.play_state == "Playing":
            self.ruler.ensure_visible(t)
        self._paint_play_button()
        self.ruler.update()
