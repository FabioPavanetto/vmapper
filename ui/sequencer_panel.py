"""Sequencer strip: sequence grid cells (draggable onto the Timeline ruler) + autopilot.

BPM/tap-tempo lives in AudioTempoPanel now, matching the reference's separate
"Audio Analysis & Tempo" panel.
"""
from __future__ import annotations

from PySide6.QtCore import QMimeData, QSize, Qt
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QInputDialog, QLabel, QPushButton,
                               QToolButton, QVBoxLayout, QWidget)

from vmapper.ui import icons
from vmapper.ui.controller import SceneController
from vmapper.ui.timeline_panel import SEQUENCE_MIME


class _SequenceTile(QPushButton):
    """A sequence cell that can be clicked (select) or dragged onto the timeline ruler
    (drop there creates a PlaySequence cue at that time)."""

    def __init__(self, text: str, sid: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.sid = sid
        self._press_pos = None

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._press_pos = e.position()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:
        if (self._press_pos is not None and e.buttons() & Qt.MouseButton.LeftButton
                and (e.position() - self._press_pos).manhattanLength()
                > QApplication.startDragDistance()):
            self._press_pos = None
            drag = QDrag(self)
            mime = QMimeData()
            mime.setData(SEQUENCE_MIME, self.sid.encode("utf-8"))
            drag.setMimeData(mime)
            drag.exec(Qt.DropAction.CopyAction)
            return
        super().mouseMoveEvent(e)


class SequencerPanel(QWidget):
    def __init__(self, controller: SceneController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctl = controller
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)

        top = QHBoxLayout()
        top.addWidget(QLabel("Sequences"))
        add = QPushButton("+")
        add.clicked.connect(self._add_sequence)
        top.addWidget(add)
        top.addStretch(1)

        self.ap = QPushButton("Autopilot")
        self.ap.setCheckable(True)
        self.ap.setChecked(controller.project.autopilot.active)
        self.ap.toggled.connect(self._toggle_autopilot)
        top.addWidget(self.ap)
        lay.addLayout(top)

        self.cells = QHBoxLayout()
        lay.addLayout(self.cells)
        lay.addStretch(1)

        controller.projectChanged.connect(self.rebuild)
        controller.sequenceChanged.connect(lambda _s: self.rebuild())
        controller.shapesChanged.connect(self.rebuild)
        self.rebuild()

    def rebuild(self) -> None:
        while self.cells.count():
            item = self.cells.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for sid in self.ctl.project.grid.ordered():
            seq = self.ctl.project.sequences[sid]
            active = sid == self.ctl.sequence_id
            btn = _SequenceTile(seq.name, sid)
            btn.setCheckable(True)
            btn.setChecked(active)
            btn.setFixedSize(90, 56)
            btn.setStyleSheet(_cell_style(seq.color, active))

            corner = QVBoxLayout(btn)
            corner.setContentsMargins(0, 0, 2, 2)
            corner.addStretch(1)
            row = QHBoxLayout()
            row.addStretch(1)
            pencil = QToolButton(btn)
            pencil.setIcon(icons.icon_pen("#141414" if active else "#9a9a9a"))
            pencil.setIconSize(QSize(12, 12))
            pencil.setFixedSize(16, 16)
            pencil.setToolTip("Rename")
            pencil.setStyleSheet("QToolButton { background: transparent; border: none; }")
            pencil.clicked.connect(lambda _c=False, s=sid: self._rename(s))
            row.addWidget(pencil)
            corner.addLayout(row)

            btn.clicked.connect(lambda _c=False, s=sid: self.ctl.set_sequence(s))
            self.cells.addWidget(btn)
        self.cells.addStretch(1)

    def _rename(self, sid: str) -> None:
        seq = self.ctl.project.sequences[sid]
        name, ok = QInputDialog.getText(self, "Rename sequence", "Name:", text=seq.name)
        if ok and name:
            seq.name = name
            self.ctl.shapesChanged.emit()

    def _add_sequence(self) -> None:
        self.ctl.project.add_sequence()
        self.rebuild()

    def _toggle_autopilot(self, on: bool) -> None:
        self.ctl.project.autopilot.active = on


def _cell_style(color: str, active: bool) -> str:
    if active:
        return ("QPushButton { background-color: #ff9f0a; color: #141414; font-weight: 600; "
                "border: none; border-radius: 5px; text-align: left; padding: 4px 6px; }")
    return (f"QPushButton {{ background-color: #2a2a2a; color: #cfcfcf; border: none; "
           f"border-radius: 5px; text-align: left; padding: 4px 6px; }}"
           f"QPushButton:hover {{ background-color: #343434; }}")
