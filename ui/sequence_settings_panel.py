"""Sequence Settings panel: editor for the currently active sequence.

Mirrors the reference's "Sequence Settings" panel: name, comment, colour swatch,
source map, and the transition used when this sequence becomes displayed.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QVBoxLayout, QWidget)

from vmapper.ui.controller import SceneController

SWATCHES = ["#8b5cf6", "#3b82f6", "#22c55e", "#eab308", "#ef4444", "#ff9f0a"]
TRANSITIONS = ["cut", "fade"]


class SequenceSettingsPanel(QWidget):
    def __init__(self, controller: SceneController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctl = controller
        self._loading = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)
        self.title = QLabel("Sequence Settings")
        outer.addWidget(self.title)

        form = QFormLayout()
        self.name = QLineEdit()
        self.name.editingFinished.connect(self._apply_name)
        form.addRow("Name", self.name)

        self.comment = QLineEdit()
        self.comment.editingFinished.connect(self._apply_comment)
        form.addRow("Comment", self.comment)

        colors = QWidget()
        crow = QHBoxLayout(colors)
        crow.setContentsMargins(0, 0, 0, 0)
        for hexcolor in SWATCHES:
            b = QPushButton()
            b.setFixedSize(18, 18)
            b.setStyleSheet(f"background-color: {hexcolor}; border-radius: 3px; border: none;")
            b.clicked.connect(lambda _c=False, c=hexcolor: self._apply_color(c))
            crow.addWidget(b)
        form.addRow("Color", colors)

        self.map_label = QLabel()
        form.addRow("Map", self.map_label)

        self.transition_type = QComboBox()
        self.transition_type.addItems(TRANSITIONS)
        self.transition_type.currentTextChanged.connect(self._apply_transition_type)
        form.addRow("Transition", self.transition_type)

        self.transition_duration = QDoubleSpinBox()
        self.transition_duration.setRange(0.0, 60.0)
        self.transition_duration.setSingleStep(0.05)
        self.transition_duration.setSuffix(" s")
        self.transition_duration.valueChanged.connect(self._apply_transition_duration)
        form.addRow("Duration", self.transition_duration)

        outer.addLayout(form)
        outer.addStretch(1)

        controller.sequenceChanged.connect(lambda _s: self._refresh())
        controller.projectChanged.connect(self._refresh)
        self._refresh()

    def _refresh(self) -> None:
        self._loading = True
        seq = self.ctl.sequence
        self.name.setText(seq.name)
        self.comment.setText(seq.comment)
        self.map_label.setText(self.ctl.project.maps[seq.map_id].name)
        self.transition_type.setCurrentText(seq.transition)
        self.transition_duration.setValue(seq.transition_duration)
        self._loading = False

    def _apply_name(self) -> None:
        self.ctl.sequence.name = self.name.text()

    def _apply_comment(self) -> None:
        self.ctl.sequence.comment = self.comment.text()

    def _apply_color(self, hexcolor: str) -> None:
        self.ctl.sequence.color = hexcolor

    def _apply_transition_type(self, value: str) -> None:
        if not self._loading:
            self.ctl.sequence.transition = value

    def _apply_transition_duration(self, value: float) -> None:
        if not self._loading:
            self.ctl.sequence.transition_duration = value
