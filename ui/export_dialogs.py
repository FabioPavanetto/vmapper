"""File > Export As Video / Export As Image option dialogs."""
from __future__ import annotations

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QSpinBox, QWidget)

from vmapper.render.exporter import VideoSettings, export_size, rect_pixel_size


def _width_spin(project, parent) -> QSpinBox:
    sp = QSpinBox(parent)
    sp.setRange(16, 7680)
    sp.setSingleStep(2)
    sp.setSuffix(" px")
    sp.setValue(min(rect_pixel_size(project)[0], 3840))
    return sp


class _PathRow(QWidget):
    def __init__(self, default: str, caption: str, filt: str, parent=None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit(default)
        btn = QPushButton("Browse\u2026")
        btn.clicked.connect(lambda: self._browse(caption, filt))
        lay.addWidget(self.edit, 1)
        lay.addWidget(btn)

    def _browse(self, caption: str, filt: str) -> None:
        name, _ = QFileDialog.getSaveFileName(self, caption, self.edit.text(), filt)
        if name:
            self.edit.setText(name)


class _SizeLabel(QLabel):
    def __init__(self, project, spin: QSpinBox) -> None:
        super().__init__()
        self._project = project
        spin.valueChanged.connect(self._update)
        self._update(spin.value())

    def _update(self, width: int) -> None:
        w, h = export_size(self._project, width)
        self.setText(f"{w} \u00d7 {h} (the scene rectangle; outside it is black)")


class ExportVideoDialog(QDialog):
    """Options for exporting the scene rectangle as an MP4 (H.264 + AAC)."""

    def __init__(self, project, current_sequence: str | None, default_path: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export As Video")
        self._project = project
        self._sequence = current_sequence
        form = QFormLayout(self)
        self.path = _PathRow(default_path, "Export as video", "MP4 video (*.mp4)")
        form.addRow("File", self.path)
        self.width_spin = _width_spin(project, self)
        form.addRow("Width", self.width_spin)
        form.addRow("", _SizeLabel(project, self.width_spin))
        self.fps = QComboBox()
        self.fps.addItems(["24", "25", "30", "50", "60"])
        self.fps.setCurrentText("30")
        form.addRow("Frame rate", self.fps)
        self.source = QComboBox()
        self.source.addItem("Timeline (plays from 00:00, cues + autopilot)", True)
        seq = project.sequences.get(current_sequence) if current_sequence else None
        self.source.addItem(f"Current sequence: {seq.name if seq else '-'}", False)
        if seq is None:
            self.source.model().item(1).setEnabled(False)
        elif not project.cues:
            self.source.setCurrentIndex(1)      # no cues: the Timeline would render only black
        form.addRow("Content", self.source)
        self.duration = QDoubleSpinBox()
        self.duration.setRange(0.1, 24 * 3600)
        self.duration.setDecimals(1)
        self.duration.setSuffix(" s")
        self.duration.setValue(min(float(project.timeline_duration), 60.0))
        form.addRow("Duration", self.duration)
        self.audio = QCheckBox("Include audio (Timeline + sequence audio)")
        self.audio.setChecked(True)
        form.addRow("", self.audio)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Export")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def _accept(self) -> None:
        if self.path.edit.text().strip():
            self.accept()

    def settings(self) -> VideoSettings:
        path = self.path.edit.text().strip()
        if not path.lower().endswith(".mp4"):
            path += ".mp4"
        use_tl = bool(self.source.currentData())
        return VideoSettings(path=path, width=self.width_spin.value(), fps=int(self.fps.currentText()),
                             duration=self.duration.value(), use_timeline=use_tl,
                             sequence_id=None if use_tl else self._sequence,
                             audio=self.audio.isChecked())


class ExportImageDialog(QDialog):
    """Options for exporting the scene rectangle as a PNG."""

    def __init__(self, project, default_path: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export As Image")
        form = QFormLayout(self)
        self.path = _PathRow(default_path, "Export as image", "PNG (*.png)")
        form.addRow("File", self.path)
        self.width_spin = _width_spin(project, self)
        form.addRow("Width", self.width_spin)
        form.addRow("", _SizeLabel(project, self.width_spin))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Export")
        buttons.accepted.connect(lambda: self.accept() if self.path.edit.text().strip() else None)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def file_path(self) -> str:
        path = self.path.edit.text().strip()
        return path if path.lower().endswith(".png") else path + ".png"
