"""Audio Analysis & Tempo panel: gain + bass/mid/high level meters, BPM/tap, resync.

Mirrors the reference's panel layout. There is no live audio-capture/FFT engine
in vmapper yet (out of scope for this pass) -- the three meters read
`Show.audio` (bass, mid, high in 0..1), which stays at (0, 0, 0) until a future
audio backend feeds it; wiring one in only needs to call `show.audio = (b, m, h)`
once per analysis frame, this panel already reads and displays it live.
"""
from __future__ import annotations

import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QDoubleSpinBox, QHBoxLayout, QLabel, QProgressBar, QPushButton,
                               QSlider, QVBoxLayout, QWidget)

from vmapper.core.playback import Show
from vmapper.ui.controller import SceneController


class _Meter(QProgressBar):
    def __init__(self, label: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setOrientation(Qt.Orientation.Vertical)
        self.setRange(0, 100)
        self.setTextVisible(False)
        self.setFixedWidth(18)
        self.setToolTip(label)


class AudioTempoPanel(QWidget):
    def __init__(self, controller: SceneController, show: Show, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctl = controller
        self.show_obj = show
        self.gain = 1.0
        self._taps: list[float] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)
        head = QHBoxLayout()
        head.addWidget(QLabel("Audio & Tempo"), 1)
        self.analysis_on = QCheckBox("On")
        self.analysis_on.setToolTip("Analyse the audio playing on the Timeline and Sequences")
        self.analysis_on.setChecked(controller.project.audio_analysis.enabled)
        self.analysis_on.toggled.connect(lambda on: setattr(self.ctl.project.audio_analysis, "enabled", on))
        head.addWidget(self.analysis_on)
        self.settings_btn = QPushButton("\u2699")
        self.settings_btn.setFixedWidth(30)
        self.settings_btn.setToolTip("Audio Analysis settings")
        self.settings_btn.clicked.connect(self.open_settings)
        head.addWidget(self.settings_btn)
        outer.addLayout(head)
        self._dialog = None

        gain_row = QHBoxLayout()
        gain_row.addWidget(QLabel("Gain"))
        self.gain_slider = QSlider(Qt.Orientation.Horizontal)
        self.gain_slider.setRange(0, 200)
        self.gain_slider.setValue(int(round(controller.project.audio_analysis.gain * 100)))
        self.gain = controller.project.audio_analysis.gain
        self.gain_slider.valueChanged.connect(self._on_gain)
        gain_row.addWidget(self.gain_slider)
        outer.addLayout(gain_row)

        meters = QHBoxLayout()
        self.bass = _Meter("Bass")
        self.mid = _Meter("Mid")
        self.high = _Meter("High")
        for m, label in ((self.bass, "Bass"), (self.mid, "Mid"), (self.high, "High")):
            col = QVBoxLayout()
            col.addWidget(m, 1, Qt.AlignmentFlag.AlignHCenter)
            col.addWidget(QLabel(label), 0, Qt.AlignmentFlag.AlignHCenter)
            meters.addLayout(col)
        outer.addLayout(meters, 1)

        from vmapper.ui.flow_layout import flow_host
        # tempo controls wrap when the panel is narrow instead of setting its minimum width
        tempo_host, tempo_row = flow_host(4)
        self.link_btn = QPushButton("Ableton Link")
        self.link_btn.setEnabled(False)
        self.link_btn.setToolTip("Not implemented: needs the Ableton Link SDK.")
        tempo_row.addWidget(self.link_btn)
        self.tap_btn = QPushButton("TAP")
        self.tap_btn.clicked.connect(self._on_tap)
        tempo_row.addWidget(self.tap_btn)
        outer.addWidget(tempo_host)

        bpm_host, bpm_row = flow_host(4)
        bpm_row.addWidget(QLabel("BPM"))
        self.bpm = QDoubleSpinBox()
        self.bpm.setRange(1, 999)
        self.bpm.setValue(controller.project.bpm)
        self.bpm.valueChanged.connect(lambda v: setattr(self.ctl.project, "bpm", v))
        bpm_row.addWidget(self.bpm)
        self.resync_btn = QPushButton("Resync")
        self.resync_btn.setToolTip("Reset tempo phase to the nearest bar.")
        self.resync_btn.clicked.connect(lambda: self.show_obj.tempo.reset_bar())
        bpm_row.addWidget(self.resync_btn)
        outer.addWidget(bpm_host)

    def _on_gain(self, v: int) -> None:
        self.gain = v / 100.0
        self.ctl.project.audio_analysis.gain = self.gain      # Show.clock() applies it to the levels

    def open_settings(self) -> None:
        from vmapper.ui.audio_analysis_dialog import AudioAnalysisDialog
        if self._dialog is None:
            self._dialog = AudioAnalysisDialog(self.ctl, self)
        self._dialog.show()
        self._dialog.raise_()

    def _on_tap(self) -> None:
        now = time.monotonic()
        if self._taps and now - self._taps[-1] > 2.0:
            self._taps.clear()
        self._taps.append(now)
        self._taps = self._taps[-8:]
        if len(self._taps) >= 2:
            gaps = [b - a for a, b in zip(self._taps, self._taps[1:])]
            bpm = 60.0 / (sum(gaps) / len(gaps))
            self.bpm.setValue(max(1.0, min(999.0, bpm)))

    def refresh(self) -> None:
        """Called once per frame: pull the live Show.audio levels into the meters."""
        cfg = self.ctl.project.audio_analysis
        if self.analysis_on.isChecked() != cfg.enabled:
            self.analysis_on.blockSignals(True)
            self.analysis_on.setChecked(cfg.enabled)
            self.analysis_on.blockSignals(False)
        if abs(self.gain - cfg.gain) > 1e-6:                  # e.g. a different project was loaded
            self.gain_slider.blockSignals(True)
            self.gain_slider.setValue(int(round(cfg.gain * 100)))
            self.gain_slider.blockSignals(False)
            self.gain = cfg.gain
        b, m, h = self.show_obj.audio
        self.bass.setValue(int(min(1.0, b * self.gain) * 100))
        self.mid.setValue(int(min(1.0, m * self.gain) * 100))
        self.high.setValue(int(min(1.0, h * self.gain) * 100))
        if abs(self.bpm.value() - self.ctl.project.bpm) > 1e-6:
            self.bpm.blockSignals(True)
            self.bpm.setValue(self.ctl.project.bpm)
            self.bpm.blockSignals(False)
