"""Timeline panel: transport, playhead ruler and cue markers on the live Show."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QDragEnterEvent, QDropEvent, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout, QWidget)

from vmapper.core.model import Cue, new_id
from vmapper.core.playback import Show
from vmapper.ui.controller import SceneController

SEQUENCE_MIME = "application/x-vmapper-sequence"
CUE_HIT_PX = 7.0
RESIZE_HIT_PX = 8.0
DEFAULT_CUE_DURATION = 5.0     # seconds; how long a dropped/added scene stays visible by default
MIN_CUE_DURATION = 0.1


class CueRuler(QWidget):
    seek = Signal(float)
    cueSelected = Signal(object)     # str (cue id) or None
    cueDropped = Signal(str)         # id of a cue just created by dropping a sequence tile

    def __init__(self, controller: SceneController, show: Show, parent=None) -> None:
        super().__init__(parent)
        self.ctl = controller
        self.show_obj = show
        self.setMinimumHeight(60)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.selected_cue_id: str | None = None
        self._resizing: Cue | None = None

    def _x_to_t(self, x: float) -> float:
        return max(0.0, x / max(self.width(), 1)) * self.ctl.project.timeline_duration

    def _t_to_x(self, t: float) -> float:
        dur = max(self.ctl.project.timeline_duration, 1e-6)
        return t / dur * self.width()

    def _cue_rect(self, cue: Cue) -> QRectF:
        x0 = self._t_to_x(cue.timestamp)
        x1 = self._t_to_x(cue.timestamp + cue.duration) if cue.duration > 0 else x0
        return QRectF(x0, 10, max(x1 - x0, 1.0), self.height() - 12)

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
        dur = self.ctl.project.timeline_duration
        qp.setPen(QPen(QColor("#555")))
        step = 30.0 if dur > 120 else 10.0
        t = 0.0
        while t <= dur:
            x = self._t_to_x(t)
            qp.drawLine(int(x), 0, int(x), 8)
            qp.drawText(int(x) + 2, 20, f"{int(t // 60):02d}:{int(t % 60):02d}")
            t += step
        for cue in self.ctl.project.cues:
            selected = cue.id == self.selected_cue_id
            color = QColor(cue.color)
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
                qp.drawLine(int(x), 10, int(x), self.height())
                size = 10 if selected else 8
                qp.setBrush(color)
                qp.drawRect(QRectF(x - size / 2, 10, size, size))
            if selected:
                qp.setPen(QPen(QColor("#ffffff"), 1.5))
                qp.setBrush(Qt.BrushStyle.NoBrush)
                br = self._cue_rect(cue) if cue.duration > 0 else QRectF(
                    self._t_to_x(cue.timestamp) - 6, 8, 12, 12)
                qp.drawRect(br.adjusted(-2, -2, 2, 2))
        x = self._t_to_x(self.show_obj.playhead)
        qp.setPen(QPen(QColor("#ffffff"), 1))
        qp.drawLine(int(x), 0, int(x), self.height())

    def mousePressEvent(self, e: QMouseEvent) -> None:
        pos = e.position()
        handle_cue = self._resize_handle_at(pos.x())
        if handle_cue is not None:
            self.select_cue(handle_cue.id)
            self._resizing = handle_cue
            return
        cue = self._cue_at(pos.x(), pos.y())
        if cue is not None:
            self.select_cue(cue.id)
            return
        self.select_cue(None)
        self.seek.emit(self._x_to_t(pos.x()))

    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if self._resizing is not None:
            t = self._x_to_t(e.position().x())
            self._resizing.duration = max(MIN_CUE_DURATION, t - self._resizing.timestamp)
            self.update()
            return
        if self._resize_handle_at(e.position().x()) is not None:
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:
        self._resizing = None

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
        t = self._x_to_t(e.position().x())
        cue = Cue(new_id("cue"), t, "PlaySequence", sequence_id=sid,
                 name=self.ctl.project.sequences[sid].name, duration=DEFAULT_CUE_DURATION)
        self.ctl.project.cues.append(cue)
        self.select_cue(cue.id)
        self.cueDropped.emit(cue.id)
        e.acceptProposedAction()


class TimelinePanel(QWidget):
    def __init__(self, controller: SceneController, show: Show, parent=None) -> None:
        super().__init__(parent)
        self.ctl = controller
        self.show_obj = show
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)

        bar = QHBoxLayout()
        bar.addWidget(QLabel("Timeline"))
        self.play_btn = QPushButton("\u25b6")
        self.play_btn.clicked.connect(self._play)
        self.stop_btn = QPushButton("\u25a0")
        self.stop_btn.clicked.connect(self._stop)
        bar.addWidget(self.play_btn)
        bar.addWidget(self.stop_btn)
        bar.addStretch(1)

        bar.addWidget(QLabel("Add cue:"))
        self.cue_action = QComboBox()
        self.cue_action.addItems(["PlaySequence", "Pause", "Stop", "JumpToCue"])
        bar.addWidget(self.cue_action)
        add = QPushButton("+ at playhead")
        add.clicked.connect(self._add_cue)
        bar.addWidget(add)
        self.time_label = QLabel("00:00.0")
        bar.addWidget(self.time_label)
        bar.addStretch(1)
        bar.addWidget(QLabel("Length"))
        self.length = QDoubleSpinBox()
        self.length.setRange(1.0, 24 * 3600.0)
        self.length.setSuffix(" s")
        self.length.setValue(controller.project.timeline_duration)
        self.length.valueChanged.connect(self._set_length)
        bar.addWidget(self.length)
        lay.addLayout(bar)

        self.ruler = CueRuler(controller, show)
        self.ruler.seek.connect(self._seek)
        lay.addWidget(self.ruler, 1)

    def _play(self) -> None:
        self.show_obj.play() if self.show_obj.play_state != "Playing" else self.show_obj.pause()

    def _stop(self) -> None:
        self.show_obj.stop()

    def _seek(self, t: float) -> None:
        self.show_obj.seek(t)
        self.ruler.update()

    def _set_length(self, v: float) -> None:
        self.ctl.project.timeline_duration = v
        self.ruler.update()

    def _add_cue(self) -> None:
        action = self.cue_action.currentText()
        sid = self.ctl.sequence_id if action == "PlaySequence" else None
        duration = DEFAULT_CUE_DURATION if action == "PlaySequence" else 0.0
        self.ctl.project.cues.append(Cue(new_id("cue"), self.show_obj.playhead, action, sequence_id=sid,
                                        duration=duration))
        self.ruler.update()

    def refresh(self) -> None:
        t = self.show_obj.playhead
        self.time_label.setText(f"{int(t // 60):02d}:{t % 60:04.1f}")
        self.play_btn.setText("\u2016" if self.show_obj.play_state == "Playing" else "\u25b6")
        self.ruler.update()
