"""Effects panel: per-category enable + effect choice + parameter editors for the
selected shape.

Compact 2-column grid of category rows (checkbox + icon + label), all visible at
once like the reference app, with a single "accordion" detail section below
showing the clicked category's effect-variant *icon grid* (icon+label tiles,
matching the reference app rather than vmapper's earlier text-only chips) and
its parameters grouped into named, collapsible sections (Color / Parameters /
Duplications) instead of one flat always-expanded form.
"""
from __future__ import annotations

from collections import defaultdict

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QColorDialog, QDoubleSpinBox, QFormLayout,
                               QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea,
                               QSizePolicy, QSlider, QSpinBox, QToolButton, QVBoxLayout, QWidget)

from vmapper.core.anim import AnimParam
from vmapper.render import shader_loader as sl
from vmapper.ui import icons
from vmapper.ui.collapsible_section import CollapsibleSection
from vmapper.ui.controller import SceneController
from vmapper.ui.param_binding import ParamBindings
from vmapper.ui.param_row import ParamRow

CATEGORY_ORDER = ["plain", "fill", "border", "line", "structure", "snake", "rotation"]
CATEGORY_LABEL = {"media": "Media", "generative": "Generative", "plain": "Color",
                  "fill": "Special", "border": "Border", "line": "Line", "structure": "Structure",
                  "snake": "Snake", "rotation": "Rotation"}


class _CategoryRow(QFrame):
    """One line in the category grid: enable checkbox + icon + label. Clicking the row
    (anywhere but the checkbox) selects it as the expanded category below the grid."""

    clicked = Signal(str)

    def __init__(self, cat: str, enabled: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.cat = cat
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 3, 6, 3)
        self.checkbox = QCheckBox()
        self.checkbox.setChecked(enabled)
        lay.addWidget(self.checkbox)
        icon_fn = icons.CATEGORY_ICONS.get(cat, icons.icon_cat_plain)
        self.icon_label = QLabel()
        self.icon_label.setPixmap(icon_fn("#cfcfcf").pixmap(16, 16))
        lay.addWidget(self.icon_label)
        lay.addWidget(QLabel(CATEGORY_LABEL.get(cat, cat.title())), 1)
        self.chevron = QLabel("\u25b8")
        self.chevron.setStyleSheet("color: #7a7a7a;")
        lay.addWidget(self.chevron)
        self.set_selected(False)

    def set_selected(self, on: bool) -> None:
        self.chevron.setText("\u25be" if on else "\u25b8")
        self.setStyleSheet("background: #2a2015; border-radius: 3px;" if on
                           else "background: transparent;")

    def mousePressEvent(self, e) -> None:
        if not self.checkbox.geometry().contains(e.position().toPoint()):
            self.clicked.emit(self.cat)
        super().mousePressEvent(e)


class _VariantTile(QToolButton):
    """One icon-grid tile in the detail view's effect-variant picker (icon above
    label, checkable), replacing the previous flat row of text-only chips."""

    def __init__(self, effect_id: str, label: str, icon, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.effect_id = effect_id
        self.setIcon(icon)
        self.setIconSize(QSize(22, 22))
        self.setText(label)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self.setCheckable(True)
        self.setFixedSize(66, 56)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(_tile_style())


class EffectsPanel(QWidget):
    def __init__(self, controller: SceneController, bindings: ParamBindings | None = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctl = controller
        self.bindings = bindings
        self._rows: list = []
        self._expanded_category: str | None = None
        from vmapper.render.scene_view import _effects
        self.effects = _effects()
        self.by_category: dict[str, list[sl.Effect]] = defaultdict(list)
        for e in self.effects.values():
            self.by_category[e.category].append(e)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)
        outer.addWidget(QLabel("Effects"))
        self._target_label = QLabel("No shape selected")
        outer.addWidget(self._target_label)

        self._grid_size_row = QWidget()
        gsize = QHBoxLayout(self._grid_size_row)
        gsize.setContentsMargins(0, 0, 0, 4)
        gsize.addWidget(QLabel("Grid size"))
        self._grid_rows = QSpinBox()
        self._grid_rows.setRange(1, 20)
        self._grid_rows.valueChanged.connect(self._on_grid_rows)
        gsize.addWidget(self._grid_rows)
        gsize.addWidget(QLabel("\u00d7"))
        self._grid_cols = QSpinBox()
        self._grid_cols.setRange(1, 20)
        self._grid_cols.valueChanged.connect(self._on_grid_cols)
        gsize.addWidget(self._grid_cols)
        gsize.addStretch(1)
        self._grid_size_row.setVisible(False)
        outer.addWidget(self._grid_size_row)

        self._grid_host = QWidget()
        self._grid = QGridLayout(self._grid_host)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(4)
        self._grid.setVerticalSpacing(2)
        outer.addWidget(self._grid_host)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        # content always follows the panel's width (tiles wrap, fields shrink) instead of
        # forcing a sideways scroll / a wider panel
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._detail = QWidget()
        self._detail_layout = QVBoxLayout(self._detail)
        self._detail_layout.setContentsMargins(2, 2, 2, 2)
        self._detail_layout.addStretch(1)
        scroll.setWidget(self._detail)
        outer.addWidget(scroll, 1)

        controller.selectionChanged.connect(self.rebuild)
        controller.sequenceChanged.connect(lambda _s: self.rebuild())
        self.rebuild()

    def refresh_rows(self) -> None:
        """Pull live-input values back into the spins (called each frame)."""
        for row in self._rows:
            row.refresh_from_param()

    def _selected_shape(self):
        sel = self.ctl.selection
        if len(sel) != 1:
            return None
        return self.ctl.map.shapes.get(next(iter(sel)))

    # ---- grid of category rows ------------------------------------------
    def rebuild(self) -> None:
        _clear_layout(self._grid)
        shape = self._selected_shape()
        if shape is None:
            n = len(self.ctl.selection)
            self._target_label.setText("Select one shape to edit its effects"
                                       if n != 1 else "")
            self._expanded_category = None
            self._rebuild_detail(None)
            return
        self._target_label.setText(f"Effects \u2014 {shape.name}")
        self._grid_size_row.setVisible(shape.kind == "grid")
        if shape.kind == "grid":
            self._grid_rows.blockSignals(True)
            self._grid_cols.blockSignals(True)
            self._grid_rows.setValue(shape.grid_rows)
            self._grid_cols.setValue(shape.grid_cols)
            self._grid_rows.blockSignals(False)
            self._grid_cols.blockSignals(False)
        if self._expanded_category not in self.by_category:
            self._expanded_category = next((c for c in CATEGORY_ORDER if shape.category(c).enabled),
                                           None)
        col_count = 2
        for i, cat in enumerate(CATEGORY_ORDER):
            if cat not in self.by_category:
                continue
            state = shape.category(cat)
            row = _CategoryRow(cat, state.enabled)
            row.checkbox.toggled.connect(lambda on, c=cat, s=state: self._on_toggle(c, s, on))
            row.clicked.connect(self._on_row_clicked)
            row.set_selected(cat == self._expanded_category)
            self._grid.addWidget(row, i // col_count, i % col_count)
        self._rebuild_detail(shape)

    def _on_grid_rows(self, v: int) -> None:
        shape = self._selected_shape()
        if shape is not None and shape.kind == "grid":
            self.ctl.begin_change()
            shape.resize_grid(v, shape.grid_cols)   # resamples the point grid, not just the count
            self.ctl.shapesChanged.emit()

    def _on_grid_cols(self, v: int) -> None:
        shape = self._selected_shape()
        if shape is not None and shape.kind == "grid":
            self.ctl.begin_change()
            shape.resize_grid(shape.grid_rows, v)
            self.ctl.shapesChanged.emit()

    def _on_toggle(self, cat: str, state, on: bool) -> None:
        self.ctl.begin_change()
        state.enabled = on
        if on:
            self._expanded_category = cat
        self.ctl.shapesChanged.emit()
        self.rebuild()

    def _on_row_clicked(self, cat: str) -> None:
        self._expanded_category = cat
        self.rebuild()

    # ---- detail: effect-variant icon grid + grouped params for the expanded category --
    def _rebuild_detail(self, shape) -> None:
        self._rows = []
        _clear_layout(self._detail_layout)
        cat = self._expanded_category
        if shape is None or cat is None:
            self._detail_layout.addStretch(1)
            return
        state = shape.category(cat)
        effects = self.by_category[cat]
        if not state.effect:
            state.effect = effects[0].id

        self._detail_layout.addWidget(self._variant_grid(cat, state, effects))
        effect = self.effects[state.effect]
        self.build_param_sections(self._detail_layout, effect, state)
        self._detail_layout.addStretch(1)

    def build_param_sections(self, layout, effect, state) -> None:
        """Append the Color / Parameters collapsible sections (for `effect`'s
        uniforms on `state`) plus the universal Duplications section to `layout`.

        Shared by this panel's own category detail view and by `SourcesPanel`
        (for the selected shape's Media/Generative content, which lives in its
        own dock now instead of a Group Effects tile -- see that panel)."""
        store = state.params.setdefault(state.effect, {})

        color_section = CollapsibleSection("Color")
        color_form = QFormLayout()
        color_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)   # label above when narrow
        color_section.content_layout.addLayout(color_form)
        params_section = CollapsibleSection("Parameters")
        params_form = QFormLayout()
        params_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)   # label above when narrow
        params_section.content_layout.addLayout(params_form)
        has_color = has_params = False
        for u in effect.uniforms:
            if u.builtin and u.name != "mainOpacity":
                continue
            if u.name not in store:
                store[u.name] = AnimParam(value=_default(u), minimum=u.minimum, maximum=u.maximum)
            param = store[u.name]
            if u.type == "vec4":
                color_form.addRow(u.label, self._color_widget(param))
                has_color = True
            elif u.type == "bool":
                params_form.addRow(u.label, self._bool_widget(param))
                has_params = True
            else:
                params_form.addRow(u.label, self._number_widget(effect, u, param))
                has_params = True
        if has_color:
            layout.addWidget(color_section)
        if has_params:
            layout.addWidget(params_section)
        layout.addWidget(self._duplications_section(state))

    def _variant_grid(self, cat: str, state, effects: list) -> QWidget:
        """Icon+label tiles, one per effect variant in this category, exclusive-
        checked on the currently chosen one -- the reference app's picker, instead
        of the previous row of text-only chips."""
        from vmapper.ui.flow_layout import flow_host
        host, flow = flow_host(4)            # wraps to the panel's width: no sideways scrolling
        flow.setContentsMargins(0, 0, 0, 6)
        group = QButtonGroup(host)
        group.setExclusive(True)
        for e in effects:
            tile = _VariantTile(e.id, e.label, icons.effect_icon(e.id, cat, "#cfcfcf"))
            tile.setChecked(e.id == state.effect)
            tile.toggled.connect(lambda on, eid=e.id: self._on_effect(state, eid) if on else None)
            group.addButton(tile)
            flow.addWidget(tile)
        return host

    def _duplications_section(self, state) -> QWidget:
        """Universal "Duplications" group (Number x Inner Offset), present for
        every category: repeats the shape's draw `instances` times, each one
        scaled further towards the centre down to `inner_offset` at the
        innermost copy -- see `CategoryState`/`SceneView.render()`."""
        section = CollapsibleSection("Duplications", expanded=state.instances > 1)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        section.content_layout.addLayout(form)

        number = QSpinBox()
        number.setRange(1, 20)
        number.setValue(state.instances)
        number.valueChanged.connect(lambda v: self._on_duplications_changed(state, instances=v))
        form.addRow("Number", number)

        offset = QSlider(Qt.Orientation.Horizontal)
        offset.setRange(0, 100)
        offset.setValue(round(state.inner_offset * 100))
        offset.valueChanged.connect(
            lambda v: self._on_duplications_changed(state, inner_offset=v / 100.0))
        form.addRow("Inner Offset", offset)
        return section

    def _on_duplications_changed(self, state, instances: int | None = None,
                                 inner_offset: float | None = None) -> None:
        self.ctl.begin_change()
        if instances is not None:
            state.instances = instances
        if inner_offset is not None:
            state.inner_offset = inner_offset
        self.ctl.shapesChanged.emit()

    def _on_effect(self, state, effect_id: str) -> None:
        self.ctl.begin_change()
        state.effect = effect_id
        self.ctl.shapesChanged.emit()
        self._rebuild_detail(self._selected_shape())

    def _media_picker(self, state) -> QWidget:
        """Content source for the "Media" section (Sources panel): a type
        dropdown (Image/Video/Camera/Syphon/NDI), that type's own parameters
        below it, and a small live preview -- see `vmapper.ui.media_picker`."""
        from vmapper.ui.media_picker import MediaPicker
        return MediaPicker(self.ctl, state, self)

    def _number_widget(self, effect, u, param: AnimParam) -> QWidget:
        lo = -1e6 if u.minimum is None else float(u.minimum)
        hi = 1e6 if u.maximum is None else float(u.maximum)
        shape = self._selected_shape()
        target_id = f"{shape.id if shape else '?'}/{effect.id}/{u.name}"
        row = ParamRow(u.label, target_id, param, lo, hi, u.type == "int", self.bindings)
        row.changed.connect(self.ctl.shapesChanged.emit)
        self._rows.append(row)
        return row

    def _bool_widget(self, param: AnimParam) -> QCheckBox:
        box = QCheckBox()
        box.setChecked(bool(param.value))
        box.toggled.connect(lambda on: self._set_scalar(param, 1.0 if on else 0.0, "bool"))
        return box

    def _color_widget(self, param: AnimParam) -> QPushButton:
        btn = QPushButton()
        rgba = param.value if isinstance(param.value, tuple) else (1, 1, 1, 1)
        _style(btn, rgba)

        def pick() -> None:
            cur = param.value if isinstance(param.value, tuple) else (1, 1, 1, 1)
            c = QColorDialog.getColor(QColor.fromRgbF(*cur), self, "Colour",
                                      QColorDialog.ColorDialogOption.ShowAlphaChannel)
            if c.isValid():
                param.value = (c.redF(), c.greenF(), c.blueF(), c.alphaF())
                _style(btn, param.value)
                self.ctl.shapesChanged.emit()

        btn.clicked.connect(pick)
        return btn

    def _set_scalar(self, param: AnimParam, val: float, typ: str) -> None:
        param.value = int(val) if typ in ("int", "bool") else float(val)
        self.ctl.shapesChanged.emit()


def _clear_layout(layout) -> None:
    """Remove every item from `layout`, hiding each widget immediately.

    `takeAt()` only detaches an item from the *layout*; the widget itself keeps
    its old geometry and stays visible (it isn't managed by anything else yet)
    until `deleteLater()`'s deferred deletion is actually processed, which can
    leave stale content from the previous category painted on top of the next
    rebuild for a frame or more. Hiding it immediately avoids that.

    A *nested* layout added via `addLayout()` (not wrapped in its own QWidget)
    has no `.widget()` of its own, so it's recursed into instead of being
    skipped -- otherwise its child widgets are detached from the outer layout
    but never hidden/deleted, left behind at their last position (regression:
    this orphaned a stray "ghost" label/spinbox from the previous rebuild in
    the Properties panel).
    """
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.hide()
            w.deleteLater()
        elif item.layout() is not None:
            _clear_layout(item.layout())


def _default(u):
    return tuple(u.default) if u.type == "vec4" else (u.default[0] if u.default else 0.0)


def _style(btn: QPushButton, rgba) -> None:
    c = QColor.fromRgbF(*rgba)
    btn.setStyleSheet(f"background-color: {c.name()}; min-height: 20px;")


def _tile_style() -> str:
    return (
        "QToolButton { background: #242424; color: #cfcfcf; border: 1px solid #3a3a3a; "
        "border-radius: 6px; }"
        "QToolButton:checked { background: #3a2a10; color: #ff9f0a; border-color: #ff9f0a; }"
        "QToolButton:hover { background: #2e2e2e; }"
    )
