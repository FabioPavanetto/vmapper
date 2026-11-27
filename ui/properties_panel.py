"""Properties panel: docked under Layers. Shows the selected shape's own
geometry (X/Y/W/H with an aspect-lock toggle, Centre X/Y, Reset position), 3D
Texture (Material picker + Size/Weight/Roughness/Finish), and Rendering Mode --
or, once a single vertex is the active point (clicked on the canvas), that
vertex's X/Y and its Handles (tangent mode) instead.

X/Y/W/H/Centre are shown in canvas pixel units (`project.canvas`), matching
the on-screen output resolution the reference app's panel uses, converting to
and from the model's normalised 0..1 canvas-space under the hood.

3D Texture is rendered by `scene_view` (`material.pbr`: albedo x AO, tiled by Size,
Weight/Roughness/Finish drive intensity and a simple sheen).
The reference app's vertex Handles picker shows 4 icons; the geometry model
here only has 3 distinct tangent behaviours (corner / symmetric / asymmetric,
see geometry.TANGENT_MODES), so only 3 buttons are offered -- a 4th would just
duplicate one of these with no behavioural difference until a real 4th mode
is defined.
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QDialog, QDoubleSpinBox, QFormLayout, QHBoxLayout,
                               QLabel, QListWidget, QListWidgetItem, QPushButton, QScrollArea,
                               QSlider, QToolButton, QVBoxLayout, QWidget)

from vmapper.core.geometry import bbox
from vmapper.ui.collapsible_section import CollapsibleSection
from vmapper.ui.controller import SceneController
from vmapper.ui.materials import discover_materials

ROLE = Qt.ItemDataRole.UserRole
TANGENT_LABELS = {"corner": "Corner", "symmetric": "Symmetric", "asymmetric": "Asymmetric"}


class MaterialPickerDialog(QDialog):
    """Grid of material preview thumbnails (`render/materials/<name>/`), plus a
    "(none)" tile to clear it -- opened from the "..." button."""

    def __init__(self, current: str | None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Material")
        self.resize(480, 400)
        self.chosen: str | None | object = _UNSET

        root = QVBoxLayout(self)
        self.list = QListWidget()
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setIconSize(QSize(72, 72))
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setSpacing(8)
        self.list.itemDoubleClicked.connect(self._choose)
        root.addWidget(self.list, 1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        root.addLayout(buttons)

        none_item = QListWidgetItem("(none)")
        none_item.setData(ROLE, None)
        self.list.addItem(none_item)
        for name, mat in sorted(discover_materials().items()):
            icon = QIcon(QPixmap(str(mat.preview))) if mat.preview else QIcon()
            item = QListWidgetItem(icon, name)
            item.setData(ROLE, name)
            self.list.addItem(item)
            if name == current:
                self.list.setCurrentItem(item)

    def _choose(self, item: QListWidgetItem) -> None:
        self.chosen = item.data(ROLE)
        self.accept()


class _Unset:
    pass


_UNSET = _Unset()


class PropertiesPanel(QWidget):
    def __init__(self, controller: SceneController, overlay, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctl = controller
        self.overlay = overlay

        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)
        self._header = QLabel("No selection")
        outer.addWidget(self._header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self._body = QWidget()
        self._body_layout = QVBoxLayout(self._body)
        self._body_layout.addStretch(1)
        scroll.setWidget(self._body)
        outer.addWidget(scroll, 1)

        controller.selectionChanged.connect(self.rebuild)
        controller.shapesChanged.connect(self.rebuild)
        overlay.activePointChanged.connect(self.rebuild)
        self.rebuild()

    def _selected_shape(self):
        sel = self.ctl.selection
        if len(sel) != 1:
            return None
        return self.ctl.map.shapes.get(next(iter(sel)))

    def rebuild(self) -> None:
        from vmapper.ui.effects_panel import _clear_layout
        _clear_layout(self._body_layout)
        shape = self._selected_shape()
        if shape is None:
            self._header.setText("No selection")
            self._body_layout.addStretch(1)
            return
        active = self.overlay.active_point
        if active is not None and active[0] == shape.id and 0 <= active[1] < len(shape.points):
            self._header.setText(f"Vertex {active[1]}")
            self._build_vertex_view(shape, active[1])
        else:
            self._header.setText(shape.name)
            self._build_face_view(shape)
        self._body_layout.addStretch(1)

    # ---- whole-shape view ------------------------------------------------
    def _build_face_view(self, shape) -> None:
        cw, ch = self.ctl.project.canvas
        x0, y0, x1, y1 = bbox(shape.points)

        x_spin = self._px_spin(x0 * cw)
        y_spin = self._px_spin(y0 * ch)
        row = QWidget()
        row_lay = QHBoxLayout(row)
        row_lay.setContentsMargins(0, 0, 0, 0)
        row_lay.addWidget(QLabel("X")); row_lay.addWidget(x_spin)
        row_lay.addWidget(QLabel("Y")); row_lay.addWidget(y_spin)
        self._body_layout.addWidget(row)

        w_spin = self._px_spin((x1 - x0) * cw, minimum=1.0)
        h_spin = self._px_spin((y1 - y0) * ch, minimum=1.0)
        link = QToolButton()
        link.setCheckable(True)
        link.setChecked(True)
        link.setText("\U0001f517")   # link emoji: keep aspect ratio while resizing
        link.setToolTip("Keep aspect ratio")
        row2 = QWidget()
        row2_lay = QHBoxLayout(row2)
        row2_lay.setContentsMargins(0, 0, 0, 0)
        row2_lay.addWidget(QLabel("W")); row2_lay.addWidget(w_spin)
        row2_lay.addWidget(link)
        row2_lay.addWidget(QLabel("H")); row2_lay.addWidget(h_spin)
        self._body_layout.addWidget(row2)

        aspect = (y1 - y0) / (x1 - x0) if (x1 - x0) > 1e-9 else 1.0

        def apply_rect(_=None) -> None:
            self.ctl.set_shape_rect(shape.id, x_spin.value() / cw, y_spin.value() / ch,
                                    w_spin.value() / cw, h_spin.value() / ch)

        def on_w_changed(v: float) -> None:
            if link.isChecked():
                h_spin.blockSignals(True)
                h_spin.setValue(v * aspect)
                h_spin.blockSignals(False)
            apply_rect()

        def on_h_changed(v: float) -> None:
            if link.isChecked():
                w_spin.blockSignals(True)
                w_spin.setValue(v / aspect if aspect else v)
                w_spin.blockSignals(False)
            apply_rect()

        x_spin.valueChanged.connect(apply_rect)
        y_spin.valueChanged.connect(apply_rect)
        w_spin.valueChanged.connect(on_w_changed)
        h_spin.valueChanged.connect(on_h_changed)

        center_section = CollapsibleSection("Center")
        self._body_layout.addWidget(center_section)
        cx, cy = shape.effective_center()
        center_section.content_layout.addWidget(
            self._center_slider("X", cx * cw, cw, lambda v: self._on_center(shape, v / cw, None)))
        center_section.content_layout.addWidget(
            self._center_slider("Y", cy * ch, ch, lambda v: self._on_center(shape, None, v / ch)))
        reset = QPushButton("Reset position")
        reset.clicked.connect(lambda: self.ctl.reset_shape_position(shape.id))
        center_section.content_layout.addWidget(reset)

        self._body_layout.addWidget(self._texture_section(shape))
        self._body_layout.addWidget(self._rendering_section(shape))

    def _on_center(self, shape, x: float | None, y: float | None) -> None:
        cx, cy = shape.effective_center()
        self.ctl.set_shape_center(shape.id, x if x is not None else cx, y if y is not None else cy)

    def _px_spin(self, value: float, minimum: float = -1_000_000.0) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setRange(minimum, 1_000_000.0)
        s.setDecimals(2)
        s.setValue(value)
        return s

    def _center_slider(self, label: str, value: float, maximum: float, on_change) -> QWidget:
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(QLabel(label))
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(0, 1000)
        slider.setValue(int(max(0.0, min(1.0, value / max(maximum, 1e-9))) * 1000))
        spin = self._px_spin(value)
        lay.addWidget(slider, 1)
        lay.addWidget(spin)

        def from_slider(v: int) -> None:
            spin.blockSignals(True)
            spin.setValue(v / 1000 * maximum)
            spin.blockSignals(False)
            on_change(v / 1000 * maximum)

        def from_spin(v: float) -> None:
            slider.blockSignals(True)
            slider.setValue(int(max(0.0, min(1.0, v / max(maximum, 1e-9))) * 1000))
            slider.blockSignals(False)
            on_change(v)

        slider.valueChanged.connect(from_slider)
        spin.valueChanged.connect(from_spin)
        return row

    # ---- 3D Texture (data model only -- rendering not wired up yet) -----
    def _texture_section(self, shape) -> QWidget:
        section = CollapsibleSection("3D Texture")
        form = QFormLayout()
        section.content_layout.addLayout(form)

        mat_row = QWidget()
        mat_lay = QHBoxLayout(mat_row)
        mat_lay.setContentsMargins(0, 0, 0, 0)
        mat_label = QLabel(shape.material_name or "(none)")
        mat_lay.addWidget(mat_label, 1)
        clear = QPushButton("\u2715")
        clear.setFixedWidth(26)
        clear.setEnabled(shape.material_name is not None)
        clear.clicked.connect(lambda: self.ctl.set_shape_material(shape.id, None))
        mat_lay.addWidget(clear)
        browse = QPushButton("\u2026")
        browse.setFixedWidth(30)
        browse.clicked.connect(lambda: self._open_material_picker(shape))
        mat_lay.addWidget(browse)
        form.addRow("Material", mat_row)

        form.addRow("Size", self._param_slider(shape.material_size, 100,
                                               lambda v: self.ctl.set_shape_material_params(shape.id, size=v)))
        form.addRow("Weight", self._param_slider(shape.material_weight, 100,
                                                 lambda v: self.ctl.set_shape_material_params(shape.id, weight=v)))
        form.addRow("Roughness", self._param_slider(
            shape.material_roughness, 100, lambda v: self.ctl.set_shape_material_params(shape.id, roughness=v)))

        finish_row = QWidget()
        finish_lay = QHBoxLayout(finish_row)
        finish_lay.setContentsMargins(0, 0, 0, 0)
        group = QButtonGroup(finish_row)
        for key, label in (("matte", "Matte"), ("metallic", "Metallic")):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setChecked(shape.material_finish == key)
            btn.clicked.connect(lambda _c=False, k=key: self.ctl.set_shape_material_params(shape.id, finish=k))
            group.addButton(btn)
            finish_lay.addWidget(btn)
        form.addRow("Finish", finish_row)
        return section

    def _open_material_picker(self, shape) -> None:
        dlg = MaterialPickerDialog(shape.material_name, self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.chosen is not _UNSET:
            self.ctl.set_shape_material(shape.id, dlg.chosen)

    def _param_slider(self, value: float, maximum: float, on_change) -> QWidget:
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(0, int(maximum))
        slider.setValue(int(value))
        spin = QDoubleSpinBox()
        spin.setRange(0.0, maximum)
        spin.setValue(value)
        lay.addWidget(slider, 1)
        lay.addWidget(spin)

        def from_slider(v: int) -> None:
            spin.blockSignals(True)
            spin.setValue(v)
            spin.blockSignals(False)
            on_change(float(v))

        def from_spin(v: float) -> None:
            slider.blockSignals(True)
            slider.setValue(int(v))
            slider.blockSignals(False)
            on_change(v)

        slider.valueChanged.connect(from_slider)
        spin.valueChanged.connect(from_spin)
        return row

    # ---- Rendering --------------------------------------------------------
    def _rendering_section(self, shape) -> QWidget:
        section = CollapsibleSection("Rendering")
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(QLabel("Mode"))
        group = QButtonGroup(row)
        for key, label in (("fast", "Fast"), ("accurate", "Accurate")):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setChecked(shape.render_mode == key)
            btn.clicked.connect(lambda _c=False, k=key: self.ctl.set_shape_render_mode(shape.id, k))
            group.addButton(btn)
            lay.addWidget(btn)
        section.content_layout.addWidget(row)
        return section

    # ---- single-vertex view -----------------------------------------------
    def _build_vertex_view(self, shape, index: int) -> None:
        cw, ch = self.ctl.project.canvas
        px, py = shape.points[index]
        x_spin = self._px_spin(px * cw)
        y_spin = self._px_spin(py * ch)
        row = QWidget()
        row_lay = QHBoxLayout(row)
        row_lay.setContentsMargins(0, 0, 0, 0)
        row_lay.addWidget(QLabel("X")); row_lay.addWidget(x_spin)
        row_lay.addWidget(QLabel("Y")); row_lay.addWidget(y_spin)
        self._body_layout.addWidget(row)

        def move(_=None) -> None:
            self.ctl.move_point(shape.id, index, (x_spin.value() / cw, y_spin.value() / ch))
        x_spin.valueChanged.connect(move)
        y_spin.valueChanged.connect(move)

        handles_row = QWidget()
        lay = QHBoxLayout(handles_row)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.addWidget(QLabel("Handles"))
        group = QButtonGroup(handles_row)
        for mode in ("corner", "symmetric", "asymmetric"):
            btn = QPushButton(TANGENT_LABELS[mode])
            btn.setCheckable(True)
            btn.setChecked(shape.tangent_mode[index] == mode)
            btn.clicked.connect(lambda _c=False, m=mode: self.ctl.set_tangent_mode(shape.id, index, m))
            group.addButton(btn)
            lay.addWidget(btn)
        self._body_layout.addWidget(handles_row)
