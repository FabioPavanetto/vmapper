"""Output Setup dialog: the reference app's single most important Output dialog --
canvas size, a draggable warp preview, warping type (Perspective/Points), edge
blending, overlay toggles, and which screen the full-screen output opens on.

vmapper is single-screen (one `Project.warp` maps the whole canvas onto one chosen
QScreen); the reference's multi-screen canvas-partitioning ("+" to add screens,
per-screen position/orientation) isn't implemented, so this dialog has one screen
row rather than a list.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDoubleSpinBox,
                               QFormLayout, QGroupBox, QHBoxLayout, QLabel, QPushButton, QSpinBox,
                               QVBoxLayout, QWidget)

from vmapper.core.geometry import Point
from vmapper.ui.controller import SceneController

HANDLE_PX = 7.0
HIT_PX = 12.0


class WarpPreviewWidget(QWidget):
    """Draggable preview of `project.warp`'s destination lattice over the canvas,
    like the reference dialog's "Screens" area. Shares drag/hit-test logic with
    `output_window.WarpOverlay`, but is self-contained (no real output window)."""

    selectionChanged = Signal(object)   # (row, col) or None

    def __init__(self, controller: SceneController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctl = controller
        self.setMinimumSize(360, 220)
        self.setMouseTracking(True)
        self.selected: tuple[int, int] | None = None
        self._drag: tuple[int, int] | None = None

    def _canvas_rect(self) -> QRectF:
        cw, ch = self.ctl.project.canvas
        aspect = cw / max(ch, 1)
        w, h = self.width() - 20, self.height() - 20
        if w / max(h, 1) > aspect:
            vh, vw = h, h * aspect
        else:
            vw, vh = w, w / aspect
        x0, y0 = (self.width() - vw) / 2, (self.height() - vh) / 2
        return QRectF(x0, y0, vw, vh)

    def _to_widget(self, p: Point) -> QPointF:
        r = self._canvas_rect()
        return QPointF(r.x() + p[0] * r.width(), r.y() + p[1] * r.height())

    def _to_canvas(self, pos: QPointF) -> Point:
        r = self._canvas_rect()
        x = min(1.0, max(0.0, (pos.x() - r.x()) / max(r.width(), 1)))
        y = min(1.0, max(0.0, (pos.y() - r.y()) / max(r.height(), 1)))
        return (x, y)

    def paintEvent(self, _event) -> None:
        qp = QPainter(self)
        qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        qp.fillRect(self.rect(), QColor("#0e0e0e"))
        r = self._canvas_rect()
        qp.fillRect(r, QColor("#2a2a2a"))
        warp = self.ctl.project.warp
        qp.setPen(QPen(QColor("#ff9f0a"), 1.5))
        for row in range(warp.rows + 1):
            pts = [self._to_widget(warp.dest(row, c)) for c in range(warp.cols + 1)]
            for a, b in zip(pts, pts[1:]):
                qp.drawLine(a, b)
        for c in range(warp.cols + 1):
            pts = [self._to_widget(warp.dest(row, c)) for row in range(warp.rows + 1)]
            for a, b in zip(pts, pts[1:]):
                qp.drawLine(a, b)
        qp.setPen(Qt.PenStyle.NoPen)
        for row in range(warp.rows + 1):
            for c in range(warp.cols + 1):
                corner = (row, c) in ((0, 0), (0, warp.cols), (warp.rows, 0), (warp.rows, warp.cols))
                selected = self.selected == (row, c)
                qp.setBrush(QColor("#ffffff") if (corner or selected) else QColor("#ff9f0a"))
                qp.drawEllipse(self._to_widget(warp.dest(row, c)),
                               HANDLE_PX + (2 if selected else 0), HANDLE_PX + (2 if selected else 0))

    def mousePressEvent(self, e: QMouseEvent) -> None:
        warp = self.ctl.project.warp
        pos = e.position()
        best, best_d = None, HIT_PX
        for row in range(warp.rows + 1):
            for c in range(warp.cols + 1):
                wp = self._to_widget(warp.dest(row, c))
                d = ((wp.x() - pos.x()) ** 2 + (wp.y() - pos.y()) ** 2) ** 0.5
                if d <= best_d:
                    best, best_d = (row, c), d
        self.selected = best
        self.selectionChanged.emit(best)
        if best is not None:
            self.ctl.begin_coalesced()
            self._drag = best
        self.update()

    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if self._drag is None:
            return
        x, y = self._to_canvas(e.position())
        self.ctl.project.warp.set_dest(*self._drag, x, y)
        self.update()

    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:
        if self._drag is not None:
            self.ctl.end_coalesced()
        self._drag = None

    def set_selected_pos(self, x: float, y: float) -> None:
        if self.selected is not None:
            self.ctl.project.warp.set_dest(*self.selected, x, y)
            self.update()


class OutputSetupDialog(QDialog):
    def __init__(self, controller: SceneController, screens: list, current_screen_name: str | None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctl = controller
        self.setWindowTitle("Output Setup")
        self.resize(900, 560)
        self._before_json = controller.project.to_json()
        self._loading = False

        root = QVBoxLayout(self)
        top = QHBoxLayout()
        root.addLayout(top, 1)

        # ---- left: canvas settings + screen preview -------------------------
        left = QVBoxLayout()
        canvas_row = QHBoxLayout()
        canvas_row.addWidget(QLabel("Canvas size"))
        self.canvas_w = QSpinBox()
        self.canvas_w.setRange(1, 16384)
        self.canvas_h = QSpinBox()
        self.canvas_h.setRange(1, 16384)
        cw, ch = controller.project.canvas
        self.canvas_w.setValue(cw)
        self.canvas_h.setValue(ch)
        self.canvas_w.valueChanged.connect(self._apply_canvas_size)
        self.canvas_h.valueChanged.connect(self._apply_canvas_size)
        canvas_row.addWidget(self.canvas_w)
        canvas_row.addWidget(QLabel("\u00d7"))
        canvas_row.addWidget(self.canvas_h)
        canvas_row.addStretch(1)
        self.test_card = QCheckBox("Show test card")
        self.test_card.setChecked(controller.project.show_test_card)
        self.test_card.toggled.connect(self._apply_test_card)
        canvas_row.addWidget(self.test_card)
        left.addLayout(canvas_row)

        left.addWidget(QLabel("Screens"))
        self.preview = WarpPreviewWidget(controller)
        self.preview.selectionChanged.connect(self._on_selection_changed)
        left.addWidget(self.preview, 1)
        top.addLayout(left, 2)

        # ---- right: warping + overlay + edge blending ------------------------
        right = QVBoxLayout()
        warp_box = QGroupBox("Warping")
        wform = QFormLayout(warp_box)
        type_row = QHBoxLayout()
        self.perspective_btn = QPushButton("Perspective")
        self.points_btn = QPushButton("Points")
        for b in (self.perspective_btn, self.points_btn):
            b.setCheckable(True)
            type_row.addWidget(b)
        group = QButtonGroup(warp_box)
        group.setExclusive(True)
        group.addButton(self.perspective_btn)
        group.addButton(self.points_btn)
        is_simple = controller.project.warp.rows == 1 and controller.project.warp.cols == 1
        self.perspective_btn.setChecked(is_simple)
        self.points_btn.setChecked(not is_simple)
        self.perspective_btn.toggled.connect(self._on_warping_type)
        wform.addRow("Warping type", _wrap(type_row))

        grid_row = QHBoxLayout()
        self.rows = QSpinBox()
        self.rows.setRange(1, 16)
        self.rows.setValue(controller.project.warp.rows)
        self.cols = QSpinBox()
        self.cols.setRange(1, 16)
        self.cols.setValue(controller.project.warp.cols)
        self.rows.valueChanged.connect(self._apply_grid_size)
        self.cols.valueChanged.connect(self._apply_grid_size)
        grid_row.addWidget(self.rows)
        grid_row.addWidget(QLabel("\u00d7"))
        grid_row.addWidget(self.cols)
        self._grid_row_widget = _wrap(grid_row)
        wform.addRow("Grid (rows\u00d7cols)", self._grid_row_widget)
        self._grid_row_widget.setVisible(self.points_btn.isChecked())

        corner_row = QHBoxLayout()
        self.corner_x = QDoubleSpinBox()
        self.corner_y = QDoubleSpinBox()
        for s in (self.corner_x, self.corner_y):
            s.setRange(-1.0, 2.0)
            s.setDecimals(3)
            s.setSingleStep(0.01)
            s.setEnabled(False)
        self.corner_x.valueChanged.connect(self._apply_corner_pos)
        self.corner_y.valueChanged.connect(self._apply_corner_pos)
        corner_row.addWidget(QLabel("X"))
        corner_row.addWidget(self.corner_x)
        corner_row.addWidget(QLabel("Y"))
        corner_row.addWidget(self.corner_y)
        wform.addRow("Selected corner", _wrap(corner_row))

        reset = QPushButton("Reset corners")
        reset.clicked.connect(self._reset_corners)
        wform.addRow(reset)
        right.addWidget(warp_box)

        overlay_box = QGroupBox("Overlay")
        oform = QVBoxLayout(overlay_box)
        self.show_cursor = QCheckBox("Show cursor in output")
        self.show_cursor.setChecked(controller.project.output_show_cursor)
        self.show_cursor.toggled.connect(self._apply_show_cursor)
        self.show_geometry = QCheckBox("Show geometry in output")
        self.show_geometry.setChecked(controller.project.output_show_geometry)
        self.show_geometry.toggled.connect(self._apply_show_geometry)
        oform.addWidget(self.show_cursor)
        oform.addWidget(self.show_geometry)
        right.addWidget(overlay_box)

        blend_box = QGroupBox("Edge Blending")
        bform = QFormLayout(blend_box)
        se = controller.project.warp.soft_edge
        self._edges: dict[str, QDoubleSpinBox] = {}
        for key, name, value in (("L", "Left", se[0]), ("R", "Right", se[1]),
                                 ("T", "Top", se[2]), ("B", "Bottom", se[3])):
            s = QDoubleSpinBox()
            s.setRange(0.0, 0.5)
            s.setSingleStep(0.01)
            s.setDecimals(3)
            s.setValue(value)
            s.valueChanged.connect(self._apply_soft_edge)
            bform.addRow(f"Width {name}", s)
            self._edges[key] = s
        self.gamma = QDoubleSpinBox()
        self.gamma.setRange(0.1, 4.0)
        self.gamma.setSingleStep(0.1)
        self.gamma.setValue(controller.project.warp.soft_gamma)
        self.gamma.valueChanged.connect(self._apply_soft_edge)
        bform.addRow("Gamma correction", self.gamma)
        right.addWidget(blend_box)
        right.addStretch(1)
        top.addLayout(right, 1)

        # ---- bottom: destination screen + OK/Cancel --------------------------
        bottom = QHBoxLayout()
        bottom.addWidget(QLabel("Destination"))
        self.screen_combo = QComboBox()
        self._screens = screens
        for s in screens:
            g = s.geometry()
            self.screen_combo.addItem(f"{s.name()}  ({g.width()}\u00d7{g.height()})")
        if current_screen_name is not None:
            for i, s in enumerate(screens):
                if s.name() == current_screen_name:
                    self.screen_combo.setCurrentIndex(i)
                    break
        bottom.addWidget(self.screen_combo)
        bottom.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self._on_cancel)
        ok = QPushButton("OK")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        bottom.addWidget(cancel)
        bottom.addWidget(ok)
        root.addLayout(bottom)

    def selected_screen(self):
        i = self.screen_combo.currentIndex()
        return self._screens[i] if 0 <= i < len(self._screens) else None

    # ---- live-apply handlers ---------------------------------------------
    def _apply_canvas_size(self) -> None:
        self.ctl.project.canvas = (self.canvas_w.value(), self.canvas_h.value())
        self.preview.update()

    def _apply_test_card(self, on: bool) -> None:
        self.ctl.project.show_test_card = on

    def _apply_show_cursor(self, on: bool) -> None:
        self.ctl.project.output_show_cursor = on

    def _apply_show_geometry(self, on: bool) -> None:
        self.ctl.project.output_show_geometry = on

    def _on_warping_type(self, perspective: bool) -> None:
        self._grid_row_widget.setVisible(not perspective)
        if perspective:
            self.ctl.begin_change()
            self.ctl.project.warp.resize(1, 1)
            self.rows.blockSignals(True); self.rows.setValue(1); self.rows.blockSignals(False)
            self.cols.blockSignals(True); self.cols.setValue(1); self.cols.blockSignals(False)
            self.preview.update()

    def _apply_grid_size(self) -> None:
        self.ctl.begin_change()
        self.ctl.project.warp.resize(self.rows.value(), self.cols.value())
        self.preview.selected = None
        self.preview.update()
        self._on_selection_changed(None)

    def _on_selection_changed(self, rc) -> None:
        self._loading = True
        enabled = rc is not None
        self.corner_x.setEnabled(enabled)
        self.corner_y.setEnabled(enabled)
        if enabled:
            x, y = self.ctl.project.warp.dest(*rc)
            self.corner_x.setValue(x)
            self.corner_y.setValue(y)
        self._loading = False

    def _apply_corner_pos(self) -> None:
        if self._loading:
            return
        self.preview.set_selected_pos(self.corner_x.value(), self.corner_y.value())

    def _reset_corners(self) -> None:
        self.ctl.begin_change()
        self.ctl.project.warp.reset()
        self.preview.selected = None
        self.preview.update()
        self._on_selection_changed(None)

    def _apply_soft_edge(self) -> None:
        w = self.ctl.project.warp
        w.soft_edge = tuple(self._edges[k].value() for k in ("L", "R", "T", "B"))
        w.soft_gamma = self.gamma.value()

    # ---- dialog lifecycle --------------------------------------------------
    def _on_cancel(self) -> None:
        self.ctl._reload(self._before_json)
        self.reject()


def _wrap(layout) -> QWidget:
    w = QWidget()
    w.setLayout(layout)
    layout.setContentsMargins(0, 0, 0, 0)
    return w
