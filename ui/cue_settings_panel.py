"""Cue Settings panel: editor for the cue currently selected on the timeline ruler.

Mirrors the reference's "Cue Settings" panel (name, colour, timestamp, action, and
the action's target - a sequence to play or another cue to jump to).
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QVBoxLayout, QWidget)

from vmapper.core.model import CUE_ACTIONS, JUMP_TO_START, Cue
from vmapper.ui.controller import SceneController

SWATCHES = ["#8b5cf6", "#3b82f6", "#22c55e", "#eab308", "#ef4444", "#ff9f0a", "#ec4899"]


class CueSettingsPanel(QWidget):
    deleted = Signal()
    changed = Signal()          # a field of the cue changed -> the timeline repaints

    def __init__(self, controller: SceneController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctl = controller
        self.cue: Cue | None = None
        self._loading = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)
        self.title = QLabel("Cue Settings")
        outer.addWidget(self.title)

        self._body = QWidget()
        form = QFormLayout(self._body)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.name = QLineEdit()
        self.name.editingFinished.connect(self._apply_name)
        form.addRow("Name", self.name)

        colors = QWidget()
        crow = QHBoxLayout(colors)
        crow.setContentsMargins(0, 0, 0, 0)
        crow.setSpacing(3)
        self._color_btns = []
        for hexcolor in SWATCHES:
            b = QPushButton()
            b.setFixedSize(16, 16)
            b.setStyleSheet(f"background-color: {hexcolor}; border-radius: 3px; border: none;")
            b.clicked.connect(lambda _c=False, c=hexcolor: self._apply_color(c))
            crow.addWidget(b)
            self._color_btns.append(b)
        self.auto_color = QPushButton("Auto")
        self.auto_color.setToolTip("Use the colour of the sequence this cue plays")
        self.auto_color.clicked.connect(lambda: self._apply_color(None))
        crow.addWidget(self.auto_color)
        form.addRow("Color", colors)

        self.timestamp = QDoubleSpinBox()
        self.timestamp.setRange(0.0, 24 * 3600.0)
        self.timestamp.setSuffix(" s")
        self.timestamp.setDecimals(3)
        self.timestamp.valueChanged.connect(self._apply_timestamp)
        form.addRow("Timestamp", self.timestamp)

        self.action = QComboBox()
        self.action.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.action.setMinimumContentsLength(8)
        self.action.addItems(list(CUE_ACTIONS))
        self.action.currentTextChanged.connect(self._apply_action)
        form.addRow("Action", self.action)

        self.duration = QDoubleSpinBox()
        self.duration.setRange(0.0, 24 * 3600.0)
        self.duration.setSuffix(" s")
        self.duration.setDecimals(2)
        self.duration.setToolTip("How long the scene stays visible before auto-blackout. "
                                 "0 = stays until another cue takes over.")
        self.duration.valueChanged.connect(self._apply_duration)
        form.addRow("Duration", self.duration)

        self.target = QComboBox()
        # long sequence / cue names must not widen the panel (and so the whole window)
        self.target.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.target.setMinimumContentsLength(8)
        self.target.currentIndexChanged.connect(self._apply_target)
        form.addRow("Target", self.target)

        remove = QPushButton("Delete cue")
        remove.clicked.connect(self._delete)
        form.addRow(remove)

        outer.addWidget(self._body)
        outer.addStretch(1)
        self._body.setVisible(False)
        self._placeholder = QLabel("No cue selected")
        outer.insertWidget(1, self._placeholder)

    def set_cue(self, cue_id: str | None) -> None:
        self.cue = None
        if cue_id is not None:
            self.cue = next((c for c in self.ctl.project.cues if c.id == cue_id), None)
        self._refresh()

    def _refresh(self) -> None:
        self._placeholder.setVisible(self.cue is None)
        self._body.setVisible(self.cue is not None)
        if self.cue is None:
            return
        self._loading = True
        self.name.setText(self.cue.name)
        self.timestamp.setValue(self.cue.timestamp)
        self.action.setCurrentText(self.cue.action)
        self.duration.setValue(self.cue.duration)
        self.duration.setEnabled(self.cue.action == "PlaySequence")
        self._refresh_target()
        self._loading = False

    def _refresh_target(self) -> None:
        self.target.blockSignals(True)
        self.target.clear()
        if self.cue.action == "PlaySequence":
            self.target.setEnabled(True)
            for sid, seq in self.ctl.project.sequences.items():
                self.target.addItem(seq.name, sid)
            idx = self.target.findData(self.cue.sequence_id)
            self.target.setCurrentIndex(max(0, idx))
        elif self.cue.action == "JumpToCue":
            self.target.setEnabled(True)
            self.target.addItem("Start", JUMP_TO_START)
            for c in self.ctl.project.cues:
                if c.id != self.cue.id:
                    self.target.addItem(c.name or f"Cue @ {c.timestamp:.1f}s", c.id)
            idx = self.target.findData(self.cue.jump_cue_id)
            self.target.setCurrentIndex(max(0, idx))
        else:
            self.target.setEnabled(False)
        self.target.blockSignals(False)

    def _apply_name(self) -> None:
        if self.cue is not None:
            self.cue.name = self.name.text()

    def _apply_color(self, hexcolor: str | None) -> None:
        if self.cue is not None:
            self.cue.color = hexcolor
            self.changed.emit()

    def _apply_timestamp(self, v: float) -> None:
        if self.cue is not None and not self._loading:
            self.cue.timestamp = v

    def _apply_duration(self, v: float) -> None:
        if self.cue is not None and not self._loading:
            self.cue.duration = v

    def _apply_action(self, action: str) -> None:
        if self.cue is None or self._loading:
            return
        self.cue.action = action
        self.duration.setEnabled(action == "PlaySequence")
        self._refresh_target()
        if self.target.isEnabled():
            self._apply_target(self.target.currentIndex())   # commit the combo's visible choice

    def _apply_target(self, idx: int) -> None:
        if self.cue is None or self._loading or idx < 0:
            return
        data = self.target.itemData(idx)
        if self.cue.action == "PlaySequence":
            self.cue.sequence_id = data
        elif self.cue.action == "JumpToCue":
            self.cue.jump_cue_id = data

    def _delete(self) -> None:
        if self.cue is None:
            return
        self.ctl.project.cues = [c for c in self.ctl.project.cues if c.id != self.cue.id]
        self.cue = None
        self._refresh()
        self.deleted.emit()
