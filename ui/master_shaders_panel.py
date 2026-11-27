"""Output > Shaders dock: the single place to import a shader (generator or
real post-processing filter alike -- "+" opens the Shaders browser, same
unified catalog for both kinds, see `scene_view._effects()`/`_master_effects()`
and `shaders_browser_dialog.py`) and choose where to apply it.

Picking a shader from the browser applies it to whichever is more useful right
now: if exactly one shape is selected, asks "This Shape" vs "Master (All)";
with no (or multiple) shape selected, it can only mean Master, so it's added
to the chain directly, same as before this panel also knew about shapes.
Applying to Group/Sequence is not supported yet, by explicit scope decision --
only Shape and Master render through this today (Group/Sequence would need
their own offscreen compositing pass, not built).

- Master Shaders chain: the full-frame effects applied after every sequence is
  composited, independent of which one is playing. Each row has an enable
  toggle, a settings (gear) button for its parameters, and a remove button.
- Applied to the selected shape: that shape's own chosen shader (if any),
  rendered confined to it -- a filter samples the shape's OWN other content via
  a per-shape offscreen pass (`SceneView._render_shape_scratch()`), not the
  raw scene. Same enable/settings/remove controls as a Master row.

Both lists are collapsible and the panel scrolls, since the shader library and
the active chain can both grow long.
"""
from __future__ import annotations

from PySide6.QtWidgets import (QCheckBox, QDialog, QDoubleSpinBox, QFormLayout, QHBoxLayout,
                               QInputDialog, QLabel, QMessageBox, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from vmapper.core.anim import AnimParam
from vmapper.core.model import MasterShaderSlot
from vmapper.ui.collapsible_section import CollapsibleSection
from vmapper.ui.controller import SceneController

_APPLY_SHAPE = "This Shape"
_APPLY_MASTER = "Master (All)"


class MasterShaderSettingsDialog(QDialog):
    """Settings popup for a Master Shaders chain row: `effect.uniforms` ->
    plain QDoubleSpinBox form bound to `slot.params` (a flat dict[str, float]),
    no animation/binding -- Master effects aren't per-shape AnimParams."""

    def __init__(self, effect, slot: MasterShaderSlot, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.slot = slot
        self.setWindowTitle(f"{effect.label} settings")
        form = QFormLayout(self)
        self._spins: dict[str, QDoubleSpinBox] = {}
        for u in effect.uniforms:
            if u.builtin and u.name != "mainOpacity":
                continue
            s = QDoubleSpinBox()
            lo = -1e6 if u.minimum is None else float(u.minimum)
            hi = 1e6 if u.maximum is None else float(u.maximum)
            s.setRange(lo, hi)
            s.setDecimals(0 if u.type == "int" else 3)
            s.setValue(float(slot.params.get(u.name, u.default[0] if u.default else 0.0)))
            s.valueChanged.connect(lambda v, name=u.name: slot.params.__setitem__(name, v))
            form.addRow(u.label, s)
            self._spins[u.name] = s
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        form.addRow(close)


class ShapeShaderSettingsDialog(QDialog):
    """Settings popup for a shader applied to a shape: like
    `MasterShaderSettingsDialog`, but reads/writes the shape's own AnimParam
    store (`state.params[state.effect]`) instead of a flat dict, so a value set
    here is the same one the rest of the app (bindings, saved project) sees."""

    def __init__(self, effect, state, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"{effect.label} settings")
        store = state.params.setdefault(state.effect, {})
        form = QFormLayout(self)
        self._spins: dict[str, QDoubleSpinBox] = {}
        for u in effect.uniforms:
            if u.builtin and u.name != "mainOpacity":
                continue
            if u.name not in store:
                default = u.default[0] if u.type != "vec4" and u.default else 0.0
                store[u.name] = AnimParam(value=default, minimum=u.minimum, maximum=u.maximum)
            param = store[u.name]
            if u.type == "vec4":
                continue        # colour params: edit from a future shape-shader colour row
            s = QDoubleSpinBox()
            lo = -1e6 if u.minimum is None else float(u.minimum)
            hi = 1e6 if u.maximum is None else float(u.maximum)
            s.setRange(lo, hi)
            s.setDecimals(0 if u.type == "int" else 3)
            s.setValue(float(param.value))
            s.valueChanged.connect(lambda v, p=param: setattr(p, "value", v))
            form.addRow(u.label, s)
            self._spins[u.name] = s
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        form.addRow(close)


class MasterShadersPanel(QWidget):
    def __init__(self, controller: SceneController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctl = controller

        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)
        top = QHBoxLayout()
        top.addWidget(QLabel("Shaders"))
        top.addStretch(1)
        add = QPushButton("+")
        add.setFixedWidth(26)
        add.clicked.connect(self._open_browser)
        top.addWidget(add)
        outer.addLayout(top)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        self._body_layout = QVBoxLayout(body)

        self.shape_section = CollapsibleSection("Applied to Shape")
        self.shape_rows_host = QVBoxLayout()
        self.shape_section.content_layout.addLayout(self.shape_rows_host)
        self._body_layout.addWidget(self.shape_section)

        self.master_section = CollapsibleSection("Master Shaders")
        self.rows_host = QVBoxLayout()
        self.master_section.content_layout.addLayout(self.rows_host)
        self._body_layout.addWidget(self.master_section)

        self._body_layout.addStretch(1)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        controller.projectChanged.connect(self.rebuild)
        controller.selectionChanged.connect(self.rebuild)
        self.rebuild()

    def _selected_shape(self):
        sel = self.ctl.selection
        if len(sel) != 1:
            return None
        return self.ctl.map.shapes.get(next(iter(sel)))

    def rebuild(self) -> None:
        self._rebuild_shape_section()
        self._rebuild_master_section()

    # ---- the selected shape's own applied shader -------------------------
    def _rebuild_shape_section(self) -> None:
        while self.shape_rows_host.count():
            item = self.shape_rows_host.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        shape = self._selected_shape()
        if shape is None:
            self.shape_section.setVisible(False)
            return
        self.shape_section.setVisible(True)
        self.shape_section.title = f"Applied to \u2014 {shape.name}"
        self.shape_section._apply_label(self.shape_section.is_expanded())
        state = shape.category("generative")
        from vmapper.render.scene_view import _effects
        effects = _effects()
        if not state.effect:
            self.shape_rows_host.addWidget(QLabel("No shader applied yet."))
            return
        effect = effects.get(state.effect)
        row = QHBoxLayout()
        enabled = QCheckBox()
        enabled.setChecked(state.enabled)
        enabled.toggled.connect(lambda on: self._toggle_shape_state(state, on))
        row.addWidget(enabled)
        row.addWidget(QLabel(effect.label if effect is not None else state.effect), 1)
        gear = QPushButton("\u2699")
        gear.setFixedWidth(26)
        gear.setEnabled(effect is not None)
        gear.clicked.connect(lambda _c=False: self._open_shape_settings(state, effect))
        row.addWidget(gear)
        remove = QPushButton("\u2715")
        remove.setFixedWidth(26)
        remove.clicked.connect(lambda _c=False: self._remove_from_shape(state))
        row.addWidget(remove)
        self.shape_rows_host.addLayout(row)

    def _toggle_shape_state(self, state, on: bool) -> None:
        self.ctl.begin_change()
        state.enabled = on
        self.ctl.shapesChanged.emit()

    def _remove_from_shape(self, state) -> None:
        self.ctl.begin_change()
        state.enabled = False
        state.effect = ""
        self.ctl.shapesChanged.emit()
        self.rebuild()

    def _open_shape_settings(self, state, effect) -> None:
        if effect is None:
            return
        ShapeShaderSettingsDialog(effect, state, self).exec()

    # ---- the full-frame Master Shaders chain ------------------------------
    def _rebuild_master_section(self) -> None:
        while self.rows_host.count():
            item = self.rows_host.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        from vmapper.render.scene_view import _master_effects
        effects = _master_effects()
        for slot in self.ctl.project.master_shaders:
            effect = effects.get(slot.effect_id)
            row = QHBoxLayout()
            enabled = QCheckBox()
            enabled.setChecked(slot.enabled)
            enabled.toggled.connect(lambda on, s=slot: self._toggle(s, on))
            row.addWidget(enabled)
            label = effect.label if effect is not None else slot.effect_id
            row.addWidget(QLabel(label), 1)
            gear = QPushButton("\u2699")
            gear.setFixedWidth(26)
            gear.setEnabled(effect is not None)
            gear.clicked.connect(lambda _c=False, s=slot, e=effect: self._open_settings(s, e))
            row.addWidget(gear)
            remove = QPushButton("\u2715")
            remove.setFixedWidth(26)
            remove.clicked.connect(lambda _c=False, s=slot: self._remove(s))
            row.addWidget(remove)
            self.rows_host.addLayout(row)

    def _toggle(self, slot: MasterShaderSlot, on: bool) -> None:
        slot.enabled = on

    def _remove(self, slot: MasterShaderSlot) -> None:
        # a rebuild (e.g. from `selectionChanged`, now also wired here for the
        # "Applied to Shape" section) can land between a row's click and this
        # handler running; its row was already recreated once but the old
        # button -- not destroyed yet, `deleteLater()` is deferred -- can still
        # fire on `slot` after a previous click already removed it.
        if slot in self.ctl.project.master_shaders:
            self.ctl.project.master_shaders.remove(slot)
        self.rebuild()

    def _open_settings(self, slot: MasterShaderSlot, effect) -> None:
        if effect is None:
            return
        MasterShaderSettingsDialog(effect, slot, self).exec()

    # ---- import + apply ---------------------------------------------------
    def _open_browser(self) -> None:
        from vmapper.ui.shaders_browser_dialog import ShadersBrowserDialog
        dlg = ShadersBrowserDialog(self)
        dlg.shaderChosen.connect(self._on_shader_chosen)
        dlg.exec()

    def _on_shader_chosen(self, effect_id: str) -> None:
        """Route a picked shader (always a `master.<stem>` id from the browser,
        the catalog shared with the per-shape pool -- see `_shader_dirs()`) to
        wherever it's useful: ask when there's a shape to target, otherwise
        it can only mean Master."""
        shape = self._selected_shape()
        if shape is None:
            self._add_shader(effect_id)
            return
        choice, ok = QInputDialog.getItem(
            self, "Apply Shader", f"Apply to \u201c{shape.name}\u201d or to the whole output?",
            [_APPLY_SHAPE, _APPLY_MASTER], 0, False)
        if not ok:
            return
        if choice == _APPLY_MASTER:
            self._add_shader(effect_id)
        else:
            self._apply_to_shape(effect_id, shape)

    def _apply_to_shape(self, effect_id: str, shape) -> None:
        """`effect_id` is a `master.<stem>` id; the matching per-shape one is
        `generative.<stem>` -- both come from the same unified discovery over
        the same files (`scene_view._shader_dirs()`), so the stem always
        matches between the two pools."""
        from vmapper.render.scene_view import _effects
        gen_id = "generative." + effect_id.split(".", 1)[1]
        if gen_id not in _effects():
            QMessageBox.warning(self, "Apply Shader", "That shader isn't available for shapes.")
            return
        self.ctl.begin_change()
        state = shape.category("generative")
        state.enabled = True
        state.effect = gen_id
        self.ctl.shapesChanged.emit()
        self.rebuild()

    def _add_shader(self, effect_id: str) -> None:
        self.ctl.project.master_shaders.append(MasterShaderSlot(effect_id))
        self.rebuild()
