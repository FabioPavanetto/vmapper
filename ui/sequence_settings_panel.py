"""Sequence Settings panel: editor for the currently active sequence.

Mirrors the reference's "Sequence Settings" panel: name, comment, colour swatch,
source map, and the transition used when this sequence becomes displayed.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from pathlib import Path

from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QPushButton, QVBoxLayout, QWidget)

from vmapper.render import transitions
from vmapper.ui.controller import SceneController

SWATCHES = ["#8b5cf6", "#3b82f6", "#22c55e", "#eab308", "#ef4444", "#ff9f0a", "#ec4899"]


class SequenceSettingsPanel(QWidget):
    previewRequested = Signal(str)      # replay this sequence's entry transition on the output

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

        self.transition_btn = QPushButton()
        self.transition_btn.setToolTip("Choose the transition played when this sequence starts")
        self.transition_btn.setStyleSheet("QPushButton { text-align: left; padding: 3px 8px; }")
        self.transition_btn.clicked.connect(self._pick_transition)
        form.addRow("Transition", self.transition_btn)

        self.transition_duration = QDoubleSpinBox()
        self.transition_duration.setRange(0.0, 60.0)
        self.transition_duration.setSingleStep(0.05)
        self.transition_duration.setSuffix(" s")
        self.transition_duration.valueChanged.connect(self._apply_transition_duration)
        form.addRow("Duration", self.transition_duration)

        from vmapper.ui.transition_params import TransitionParamsEditor
        self.transition_params = TransitionParamsEditor(controller)
        form.addRow(self.transition_params)
        self.preview_btn = QPushButton("\u25b6 Preview transition")
        self.preview_btn.setToolTip("Play this sequence on the output now, with its transition")
        self.preview_btn.clicked.connect(lambda: self.previewRequested.emit(self.ctl.sequence.id))
        form.addRow(self.preview_btn)

        audio = QWidget()
        arow = QHBoxLayout(audio)
        arow.setContentsMargins(0, 0, 0, 0)
        self.audio_label = QLabel("(none)")
        arow.addWidget(self.audio_label, 1)
        self.audio_pick = QPushButton("\u2026")
        self.audio_pick.setToolTip("Choose an audio file: it plays while this sequence is displayed")
        self.audio_pick.clicked.connect(self._pick_audio)
        arow.addWidget(self.audio_pick)
        self.audio_clear = QPushButton("\u00d7")
        self.audio_clear.setToolTip("Remove this sequence's audio")
        self.audio_clear.clicked.connect(lambda: self.set_audio(None))
        arow.addWidget(self.audio_clear)
        form.addRow("Audio", audio)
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
        self.transition_btn.setText(f"{transitions.label(seq.transition)}   \u25be")
        self.transition_duration.setValue(seq.transition_duration)
        self.transition_params.rebuild()
        self.preview_btn.setEnabled(not seq.draft and transitions.normalize_id(seq.transition) != "none")
        self.audio_label.setText(Path(seq.audio).name if seq.audio else "(none)")
        self.audio_label.setToolTip(seq.audio or "")
        self.audio_clear.setEnabled(bool(seq.audio))
        self._loading = False

    def _apply_name(self) -> None:
        if self.name.text() and self.name.text() != self.ctl.sequence.name:
            self.ctl.begin_change()
            self.ctl.sequence.name = self.name.text()
            self.ctl.shapesChanged.emit()          # Sequencer tiles redraw with the new name

    def _apply_comment(self) -> None:
        self.ctl.sequence.comment = self.comment.text()

    def _apply_color(self, hexcolor: str) -> None:
        if hexcolor != self.ctl.sequence.color:
            self.ctl.begin_change()
            self.ctl.sequence.color = hexcolor
            self.ctl.shapesChanged.emit()          # Sequencer tiles redraw with the new colour

    def set_transition(self, tid: str) -> None:
        tid = transitions.normalize_id(tid)
        if tid != self.ctl.sequence.transition:
            self.ctl.begin_change()
            self.ctl.sequence.transition = tid
        self._refresh()

    def _pick_transition(self) -> None:
        from vmapper.ui.transition_picker import pick_transition
        tid = pick_transition(self.ctl.sequence.transition, self)
        if tid is not None:
            self.set_transition(tid)

    def _apply_transition_duration(self, value: float) -> None:
        if not self._loading:
            self.ctl.sequence.transition_duration = value

    def set_audio(self, path: str | None) -> bool:
        """Give the active sequence an audio file (None clears it). False if undecodable."""
        sid = self.ctl.sequence.id
        self.ctl.begin_change()
        if path:
            from vmapper.ui.busy import busy
            with busy(self, f"Loading audio \u201c{Path(path).name}\u201d\u2026"):
                ok = self.ctl.sequence_audio.set_file(sid, path)
        else:
            ok = self.ctl.sequence_audio.set_file(sid, path)
        if path and not ok:
            self.ctl.sequence_audio.set_file(sid, None)
        self._refresh()
        return ok or path is None

    def _pick_audio(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Sequence audio", "", "Audio (*.wav *.mp3 *.aif *.aiff *.flac *.ogg *.m4a *.aac);;All files (*)")
        if path and not self.set_audio(path):
            QMessageBox.warning(self, "Sequence audio", "That file could not be decoded as audio.")
