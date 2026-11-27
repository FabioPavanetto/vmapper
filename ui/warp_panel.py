"""Output warp controls: grid size, soft-edge feather, reset."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QPushButton,
                               QSpinBox, QVBoxLayout, QWidget)

from vmapper.ui.controller import SceneController


class WarpPanel(QWidget):
    changed = Signal()

    def __init__(self, controller: SceneController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctl = controller
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addWidget(QLabel("Output warp"))
        form = QFormLayout()

        warp = controller.project.warp
        self.rows = QSpinBox()
        self.rows.setRange(1, 16)
        self.rows.setValue(warp.rows)
        self.cols = QSpinBox()
        self.cols.setRange(1, 16)
        self.cols.setValue(warp.cols)
        grid = QHBoxLayout()
        grid.addWidget(self.rows)
        grid.addWidget(QLabel("\u00d7"))
        grid.addWidget(self.cols)
        form.addRow("Grid (rows\u00d7cols)", _wrap(grid))
        self.rows.valueChanged.connect(self._resize)
        self.cols.valueChanged.connect(self._resize)

        self._edges = {}
        for key, name in (("L", "Left"), ("R", "Right"), ("T", "Top"), ("B", "Bottom")):
            s = QDoubleSpinBox()
            s.setRange(0.0, 0.5)
            s.setSingleStep(0.01)
            s.setDecimals(3)
            form.addRow(f"Soft edge {name}", s)
            self._edges[key] = s
            s.valueChanged.connect(self._soft_changed)
        self.gamma = QDoubleSpinBox()
        self.gamma.setRange(0.1, 4.0)
        self.gamma.setSingleStep(0.1)
        self.gamma.setValue(warp.soft_gamma)
        self.gamma.valueChanged.connect(self._soft_changed)
        form.addRow("Soft edge gamma", self.gamma)
        lay.addLayout(form)

        reset = QPushButton("Reset warp")
        reset.clicked.connect(self._reset)
        lay.addWidget(reset)
        lay.addStretch(1)
        self._load_edges()
        controller.projectChanged.connect(self._reload)

    def _reload(self) -> None:
        warp = self.ctl.project.warp
        self.rows.blockSignals(True); self.rows.setValue(warp.rows); self.rows.blockSignals(False)
        self.cols.blockSignals(True); self.cols.setValue(warp.cols); self.cols.blockSignals(False)
        self._load_edges()

    def _load_edges(self) -> None:
        se = self.ctl.project.warp.soft_edge
        for s, v in zip(self._edges.values(), se):
            s.blockSignals(True)
            s.setValue(v)
            s.blockSignals(False)

    def _resize(self) -> None:
        self.ctl.begin_change()
        self.ctl.project.warp.resize(self.rows.value(), self.cols.value())
        self.changed.emit()

    def _soft_changed(self) -> None:
        w = self.ctl.project.warp
        w.soft_edge = tuple(self._edges[k].value() for k in ("L", "R", "T", "B"))
        w.soft_gamma = self.gamma.value()
        self.changed.emit()

    def _reset(self) -> None:
        self.ctl.begin_change()
        self.ctl.project.warp.reset()
        self.changed.emit()


def _wrap(layout) -> QWidget:
    w = QWidget()
    w.setLayout(layout)
    layout.setContentsMargins(0, 0, 0, 0)
    return w
