"""Editable row for one scalar AnimParam: value spin, animate popup, input binding.

The animate popup exposes the AnimParam fields the reconstructed model uses:
mode, time mode (beats/seconds), tempo multiplier / speed, left & right range, invert.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout,
                               QHBoxLayout, QLabel, QPushButton, QWidget)

from vmapper.core.anim import AnimMode, AnimParam, TimeMode
from vmapper.ui.param_binding import ParamBindings


class AnimateDialog(QDialog):
    def __init__(self, param: AnimParam, lo: float, hi: float, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Animate parameter")
        self.param = param
        form = QFormLayout(self)

        self.mode = QComboBox()
        for m in AnimMode:
            self.mode.addItem(m.value, m)
        self.mode.setCurrentIndex([m for m in AnimMode].index(param.mode))
        form.addRow("Mode", self.mode)

        self.time_mode = QComboBox()
        for tm in TimeMode:
            self.time_mode.addItem(tm.value, tm)
        self.time_mode.setCurrentIndex([tm for tm in TimeMode].index(param.time_mode))
        form.addRow("Sync", self.time_mode)

        self.tempo = _spin(0.01, 64.0, param.tempo_multiplier, 2)
        form.addRow("Cycles / beat", self.tempo)
        self.speed = _spin(-16.0, 16.0, param.speed, 2)
        form.addRow("Cycles / second", self.speed)

        self.left = _spin(lo, hi, _scalar(param.left, lo), 3)
        self.right = _spin(lo, hi, _scalar(param.right, hi), 3)
        form.addRow("Left value", self.left)
        form.addRow("Right value", self.right)

        self.invert = QCheckBox()
        self.invert.setChecked(param.invert)
        form.addRow("Invert", self.invert)

        btns = QHBoxLayout()
        ok = QPushButton("OK")
        ok.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        btns.addStretch(1)
        btns.addWidget(cancel)
        btns.addWidget(ok)
        form.addRow(btns)

    def apply(self) -> None:
        self.param.mode = AnimMode(self.mode.currentData())
        self.param.time_mode = TimeMode(self.time_mode.currentData())
        self.param.tempo_multiplier = self.tempo.value()
        self.param.speed = self.speed.value()
        self.param.left = self.left.value()
        self.param.right = self.right.value()
        self.param.invert = self.invert.isChecked()


class ParamRow(QWidget):
    changed = Signal()

    def __init__(self, label: str, target_id: str, param: AnimParam, lo: float, hi: float,
                 is_int: bool, bindings: ParamBindings | None = None, parent=None) -> None:
        super().__init__(parent)
        self.param = param
        self.lo, self.hi = lo, hi
        self.target_id = target_id
        self.bindings = bindings
        if bindings is not None:
            bindings.register(target_id, param, lo, hi)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.spin = _spin(lo, hi, _scalar(param.value, lo), 0 if is_int else 3)
        self.spin.setEnabled(param.mode is AnimMode.FIXED)
        self.spin.valueChanged.connect(self._on_spin)
        self.spin.setMinimumWidth(44)
        lay.addWidget(self.spin, 1)

        # Inline animation-mode picker: Fixed keeps the spin box in control; any
        # other mode switches the param to oscillate between `lo`/`hi` right away
        # (no detour through the dialog just to get *some* animation going), while
        # the "..." button next to it still opens AnimateDialog for the advanced
        # fields (explicit left/right, Beats/Seconds sync, tempo, phase, invert).
        self.mode_combo = QComboBox()
        # size to a short width rather than the longest mode name, so the row can shrink
        # with a narrow panel (the full name is still shown in the open list)
        self.mode_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.mode_combo.setMinimumContentsLength(3)
        for m in AnimMode:
            self.mode_combo.addItem(m.value, m)
        self.mode_combo.setCurrentIndex([m for m in AnimMode].index(param.mode))
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        lay.addWidget(self.mode_combo)

        self.anim_btn = QPushButton("\u2026")
        self.anim_btn.setFixedWidth(22)
        self.anim_btn.setToolTip("Advanced animation settings")
        self.anim_btn.clicked.connect(self._open_animate)
        lay.addWidget(self.anim_btn)

        if bindings is not None:
            self.bind_btn = QPushButton("\u2b24")
            self.bind_btn.setFixedWidth(22)
            self.bind_btn.setToolTip("Learn OSC/MIDI/Art-Net")
            self.bind_btn.setCheckable(True)
            self.bind_btn.setChecked(bindings.binding_for(target_id) is not None)
            self.bind_btn.clicked.connect(self._learn)
            lay.addWidget(self.bind_btn)
            bindings.on_learned.append(self._on_learned)

    # ---- value ----------------------------------------------------------
    def _on_spin(self, v: float) -> None:
        self.param.value = int(v) if self.spin.decimals() == 0 else float(v)
        self.changed.emit()

    def refresh_from_param(self) -> None:
        """Pull the current param value back into the spin (e.g. after live input)."""
        val = _scalar(self.param.value, self.lo)
        if abs(val - self.spin.value()) > 1e-6:
            self.spin.blockSignals(True)
            self.spin.setValue(val)
            self.spin.blockSignals(False)

    # ---- animate --------------------------------------------------------
    def _on_mode_changed(self, index: int) -> None:
        mode = AnimMode(self.mode_combo.itemData(index))
        self.param.mode = mode
        if mode is not AnimMode.FIXED:
            # a bare mode pick (no trip through the dialog) still needs a usable
            # oscillation range -- fall back to this parameter's own min/max.
            self.param.left = self.lo
            self.param.right = self.hi
        self.spin.setEnabled(mode is AnimMode.FIXED)
        self.changed.emit()

    def _open_animate(self) -> None:
        dlg = AnimateDialog(self.param, self.lo, self.hi, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            dlg.apply()
        self._sync_mode_combo()
        self.spin.setEnabled(self.param.mode is AnimMode.FIXED)
        self.changed.emit()

    def _sync_mode_combo(self) -> None:
        self.mode_combo.blockSignals(True)
        self.mode_combo.setCurrentIndex([m for m in AnimMode].index(self.param.mode))
        self.mode_combo.blockSignals(False)

    # ---- binding --------------------------------------------------------
    def _learn(self, on: bool) -> None:
        if self.bindings is None:
            return
        if on and self.bindings.binding_for(self.target_id) is None:
            self.bindings.start_learn(self.target_id)
        else:
            self.bindings.unbind(self.target_id)
            self.bindings.cancel_learn()
            self.bind_btn.setChecked(False)

    def _on_learned(self, target_id: str, source) -> None:
        if target_id == self.target_id:
            self.bind_btn.setChecked(True)
            self.bind_btn.setToolTip(f"Bound to {source.label()}")


def _spin(lo: float, hi: float, val: float, decimals: int) -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(decimals)
    s.setSingleStep(1 if decimals == 0 else max((hi - lo) / 100, 0.001))
    s.setValue(val)
    return s


def _scalar(v, default: float) -> float:
    if isinstance(v, (int, float)):
        return float(v)
    return default
