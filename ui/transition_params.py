"""Editor for the adjustable parameters of a sequence's transition (Sequence Settings)."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel,
                               QPushButton, QSlider, QWidget)

from vmapper.render import transitions as tr
from vmapper.ui.controller import SceneController

SLIDER_STEPS = 1000


class TransitionParamsEditor(QWidget):
    """One row per parameter of the edited sequence's transition. Values are stored per
    transition id in `Sequence.transition_params`; untouched parameters stay at their
    default (and are not written to the file)."""

    changed = Signal()

    def __init__(self, controller: SceneController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctl = controller
        self.form = QFormLayout(self)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.editors: dict[str, list[QWidget]] = {}
        self._building = False

    # ---- values ------------------------------------------------------------------
    def _tid(self) -> str:
        return tr.normalize_id(self.ctl.sequence.transition)

    def values(self) -> dict[str, tuple[float, ...]]:
        return tr.resolve_values(self._tid(), self.ctl.sequence.transition_params.get(self._tid()))

    def set_value(self, name: str, value, record: bool = True) -> None:
        tid = self._tid()
        p = next(p for p in tr.params_of(tid) if p.name == name)
        value = p.clamp(value)
        seq = self.ctl.sequence
        stored = seq.transition_params.setdefault(tid, {})
        if tuple(stored.get(name, p.default)) == value:
            return
        if record:
            self.ctl.begin_change()
        if value == p.default:
            stored.pop(name, None)
        else:
            stored[name] = list(value)
        if not stored:
            seq.transition_params.pop(tid, None)
        self.changed.emit()

    def reset(self) -> None:
        if self.ctl.sequence.transition_params.get(self._tid()):
            self.ctl.begin_change()
            self.ctl.sequence.transition_params.pop(self._tid(), None)
            self.rebuild()
            self.changed.emit()

    # ---- widgets -----------------------------------------------------------------
    def rebuild(self) -> None:
        self._building = True
        while self.form.rowCount():
            self.form.removeRow(0)
        self.editors = {}
        params = tr.params_of(self._tid())
        vals = self.values()
        for p in params:
            self.form.addRow(p.label, self._editor(p, vals[p.name]))
        if params:
            reset = QPushButton("Reset to defaults")
            reset.clicked.connect(self.reset)
            self.form.addRow(reset)
        self.setVisible(bool(params))
        self._building = False

    def _editor(self, p: tr.Param, value: tuple[float, ...]) -> QWidget:
        if p.kind == "color":
            btn = QPushButton()
            btn.setFixedSize(46, 20)
            self._paint_swatch(btn, value)
            btn.clicked.connect(lambda _c=False, p=p, b=btn: self._pick_color(p, b))
            self.editors[p.name] = [btn]
            return btn
        if p.kind == "bool":
            box = QCheckBox()
            box.setChecked(value[0] >= 0.5)
            box.toggled.connect(lambda on, p=p: self.set_value(p.name, (1.0 if on else 0.0,)))
            self.editors[p.name] = [box]
            return box
        if p.kind in ("vec2", "int2"):
            host = QWidget()
            lay = QHBoxLayout(host)
            lay.setContentsMargins(0, 0, 0, 0)
            spins = []
            for i, axis in enumerate(("x", "y") if p.kind == "vec2" else ("cols", "rows")):
                lay.addWidget(QLabel(axis))
                spin = self._spin(p, value[i])
                spins.append(spin)
                lay.addWidget(spin, 1)
            for spin in spins:
                spin.valueChanged.connect(lambda _v, p=p, s=spins: self.set_value(p.name, [x.value() for x in s]))
            self.editors[p.name] = spins
            return host
        # float / int: slider + spin box kept in step
        host = QWidget()
        lay = QHBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(0, SLIDER_STEPS)
        spin = self._spin(p, value[0])
        slider.setValue(self._to_slider(p, value[0]))
        lay.addWidget(slider, 1)
        lay.addWidget(spin)
        slider.sliderPressed.connect(self.ctl.begin_coalesced)        # one undo step per drag
        slider.sliderReleased.connect(self.ctl.end_coalesced)

        def from_slider(v: int, p=p, spin=spin) -> None:
            spin.blockSignals(True)
            spin.setValue(p.minimum + (p.maximum - p.minimum) * v / SLIDER_STEPS)
            spin.blockSignals(False)
            self.set_value(p.name, (spin.value(),))

        def from_spin(v: float, p=p, slider=slider) -> None:
            slider.blockSignals(True)
            slider.setValue(self._to_slider(p, v))
            slider.blockSignals(False)
            self.set_value(p.name, (v,))
        slider.valueChanged.connect(from_slider)
        spin.valueChanged.connect(from_spin)
        self.editors[p.name] = [slider, spin]
        return host

    @staticmethod
    def _to_slider(p: tr.Param, v: float) -> int:
        span = max(p.maximum - p.minimum, 1e-9)
        return int(round((v - p.minimum) / span * SLIDER_STEPS))

    @staticmethod
    def _spin(p: tr.Param, value: float) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        integer = p.kind in ("int", "int2")
        spin.setDecimals(0 if integer else (3 if p.maximum - p.minimum <= 1.0 else 2))
        spin.setRange(p.minimum, p.maximum)
        span = p.maximum - p.minimum
        spin.setSingleStep(1.0 if integer else max(span / 100.0, 0.001))
        spin.setKeyboardTracking(False)
        spin.setValue(value)
        return spin

    @staticmethod
    def _paint_swatch(btn: QPushButton, rgba) -> None:
        c = QColor.fromRgbF(*rgba[:3])
        btn.setStyleSheet(f"QPushButton {{ background: {c.name()}; border: 1px solid #555; border-radius: 3px; }}")
        btn.setToolTip(c.name())

    def _pick_color(self, p: tr.Param, btn: QPushButton) -> None:
        cur = self.values()[p.name]
        c = QColorDialog.getColor(QColor.fromRgbF(*cur[:3]), self, p.label)
        if c.isValid():
            value = (c.redF(), c.greenF(), c.blueF(), 1.0)
            self.set_value(p.name, value)
            self._paint_swatch(btn, value)
