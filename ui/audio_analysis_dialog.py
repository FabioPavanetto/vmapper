"""Audio Analysis settings: source, on/off switch, a live spectrum with draggable
Bass / Mid / High band handles, and a gain per band."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QPushButton,
                               QSlider, QVBoxLayout, QWidget)

from vmapper.core.analysis import amp_to_level
from vmapper.core.model import AudioAnalysisSettings
from vmapper.ui.controller import SceneController

F_MIN, F_MAX = 20.0, 20000.0
SOURCE = "HeavyM Timeline & Sequences Audio"
BAND_NAMES = ("Bass", "Mid", "High")
BAND_COLORS = ("#f97316", "#3b82f6", "#22c55e")
GRAB_PX = 7.0
MIN_RATIO = 1.1          # a band's top edge stays at least this far above its bottom edge


def freq_to_x(f: float, width: float) -> float:
    return width * math.log(max(f, F_MIN) / F_MIN) / math.log(F_MAX / F_MIN)


def x_to_freq(x: float, width: float) -> float:
    return F_MIN * (F_MAX / F_MIN) ** (min(max(x / max(width, 1.0), 0.0), 1.0))


class SpectrumView(QWidget):
    bandsChanged = Signal()

    def __init__(self, controller: SceneController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctl = controller
        self.setMinimumSize(420, 150)
        self.setMouseTracking(True)
        # edges being dragged: (band index, 0 = low edge / 1 = high edge). Several when bands
        # share a boundary (Mid's top == High's bottom): they move together.
        self._drag: list[tuple[int, int]] | None = None

    # ---- band edges <-> settings -------------------------------------------------
    def _bands(self) -> list[tuple[float, float]]:
        s = self.ctl.project.audio_analysis
        return [s.bass, s.mid, s.high]

    def _set_edge(self, band: int, edge: int, f: float) -> None:
        s = self.ctl.project.audio_analysis
        lo, hi = self._bands()[band]
        f = min(max(f, F_MIN), F_MAX)
        if edge == 0:
            lo = min(f, hi / MIN_RATIO)
        else:
            hi = max(f, lo * MIN_RATIO)
        new = (lo, hi)
        if band == 0:
            s.bass = new
        elif band == 1:
            s.mid = new
        else:
            s.high = new

    def _edge_at(self, x: float) -> list[tuple[int, int]] | None:
        found = [(abs(freq_to_x(f, self.width()) - x), (bi, ei))
                 for bi, (lo, hi) in enumerate(self._bands()) for ei, f in enumerate((lo, hi))]
        nearest = min(d for d, _ in found)
        if nearest > GRAB_PX:
            return None
        return [edge for d, edge in found if d <= nearest + 0.5]

    def mousePressEvent(self, e: QMouseEvent) -> None:
        self._drag = self._edge_at(e.position().x())

    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if self._drag is not None:
            f = x_to_freq(e.position().x(), self.width())
            for band, edge in self._drag:
                self._set_edge(band, edge, f)
            self.bandsChanged.emit()
            self.update()
        else:
            self.setCursor(Qt.CursorShape.SizeHorCursor if self._edge_at(e.position().x()) is not None
                           else Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:
        self._drag = None

    # ---- painting ----------------------------------------------------------------
    def paintEvent(self, _e) -> None:
        qp = QPainter(self)
        w, h = self.width(), self.height()
        qp.fillRect(self.rect(), QColor("#101010"))
        # frequency grid
        qp.setPen(QPen(QColor("#2a2a2a"), 1))
        for f in (50, 100, 200, 500, 1000, 2000, 5000, 10000):
            x = freq_to_x(f, w)
            qp.drawLine(int(x), 0, int(x), h)
            qp.setPen(QColor("#666"))
            qp.drawText(int(x) + 2, h - 3, f"{f // 1000}k" if f >= 1000 else str(f))
            qp.setPen(QPen(QColor("#2a2a2a"), 1))
        # bands
        for (lo, hi), color in zip(self._bands(), BAND_COLORS):
            c = QColor(color)
            c.setAlpha(45)
            x0, x1 = freq_to_x(lo, w), freq_to_x(hi, w)
            qp.fillRect(QRectF(x0, 0, x1 - x0, h), c)
            qp.setPen(QPen(QColor(color), 2))
            qp.drawLine(int(x0), 0, int(x0), h)
            qp.drawLine(int(x1), 0, int(x1), h)
        # live spectrum (one column per pixel, loudest bin wins)
        spec = self.ctl.audio_analyzer.spectrum
        if spec is not None:
            freqs, amp = spec
            qp.setPen(QPen(QColor("#d0d0d0"), 1))
            edges = [x_to_freq(x, w) for x in range(int(w) + 1)]
            idx = [int(i) for i in (freqs.searchsorted(edges))]
            for x in range(int(w)):
                a, b = idx[x], max(idx[x + 1], idx[x] + 1)
                seg = amp[a:b]
                if len(seg):
                    level = amp_to_level(float(seg.max()))
                    qp.drawLine(x, h, x, int(h - level * (h - 4)))


class AudioAnalysisDialog(QDialog):
    def __init__(self, controller: SceneController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctl = controller
        self.setWindowTitle("Audio Analysis")
        lay = QVBoxLayout(self)

        head = QHBoxLayout()
        self.source = QComboBox()
        self.source.addItem(SOURCE)
        head.addWidget(self.source, 1)
        self.enabled = QCheckBox("On")
        self.enabled.toggled.connect(self._set_enabled)
        head.addWidget(self.enabled)
        lay.addLayout(head)

        self.spectrum = SpectrumView(controller)
        lay.addWidget(self.spectrum, 1)
        legend = QHBoxLayout()
        for name, color in zip(BAND_NAMES, BAND_COLORS):
            tag = QLabel(f"\u25a0 {name}")
            tag.setStyleSheet(f"color: {color};")
            legend.addWidget(tag)
        legend.addStretch(1)
        reset = QPushButton("Reset bands")
        reset.clicked.connect(self._reset_bands)
        legend.addWidget(reset)
        lay.addLayout(legend)

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.gain_sliders: list[QSlider] = []
        for i, name in enumerate(BAND_NAMES):
            s = QSlider(Qt.Orientation.Horizontal)
            s.setRange(0, 200)
            s.valueChanged.connect(lambda v, i=i: self._set_band_gain(i, v / 100.0))
            self.gain_sliders.append(s)
            form.addRow(f"{name} gain", s)
        lay.addLayout(form)

        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self.spectrum.update)
        self.load()

    def showEvent(self, e) -> None:
        self.load()
        self._timer.start()
        super().showEvent(e)

    def hideEvent(self, e) -> None:
        self._timer.stop()
        super().hideEvent(e)

    def load(self) -> None:
        s = self.ctl.project.audio_analysis
        self.enabled.blockSignals(True)
        self.enabled.setChecked(s.enabled)
        self.enabled.blockSignals(False)
        for slider, g in zip(self.gain_sliders, s.band_gains):
            slider.blockSignals(True)
            slider.setValue(int(round(g * 100)))
            slider.blockSignals(False)
        self.spectrum.update()

    def _set_enabled(self, on: bool) -> None:
        self.ctl.project.audio_analysis.enabled = on

    def _set_band_gain(self, i: int, g: float) -> None:
        s = self.ctl.project.audio_analysis
        gains = list(s.band_gains)
        gains[i] = g
        s.band_gains = tuple(gains)

    def _reset_bands(self) -> None:
        d = AudioAnalysisSettings()
        s = self.ctl.project.audio_analysis
        s.bass, s.mid, s.high = d.bass, d.mid, d.high
        self.spectrum.update()
