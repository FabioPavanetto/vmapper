"""Scene size: the real-world width x height (cm) of the area the objects are mapped on."""
from __future__ import annotations

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QWidget


class SceneSizeDialog(QDialog):
    def __init__(self, width_cm: float, height_cm: float, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Scene size")
        form = QFormLayout(self)
        self.width = self._spin(width_cm)
        self.height = self._spin(height_cm)
        form.addRow("Width", self.width)
        form.addRow("Height", self.height)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    @staticmethod
    def _spin(value: float) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(1.0, 100000.0)
        spin.setDecimals(1)
        spin.setSuffix(" cm")
        spin.setValue(value)
        return spin

    def size_cm(self) -> tuple[float, float]:
        return self.width.value(), self.height.value()
