"""Layers panel: groups and their shapes, with visibility/lock toggles and selection."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QPushButton, QToolButton, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from vmapper.ui import icons
from vmapper.ui.controller import SceneController

ROLE = Qt.ItemDataRole.UserRole


class _Row(QWidget):
    """Name + eye/lock icon toggles for one layers-tree row. A click anywhere on the
    row outside the two icon buttons selects it, mirroring the reference's row-click
    behaviour; the icon buttons toggle their own state without selecting."""

    clicked = Signal(bool)   # emits shift-held

    def __init__(self, text: str, visible: bool, locked: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 0, 2, 0)
        lay.setSpacing(2)
        self.label = QLabel(text)
        lay.addWidget(self.label, 1)
        self.lock_btn = _icon_toggle(icons.icon_lock, locked, "lock")
        self.eye_btn = _icon_toggle(icons.icon_eye, visible, "eye")
        lay.addWidget(self.lock_btn)
        lay.addWidget(self.eye_btn)

    def mousePressEvent(self, e) -> None:
        self.clicked.emit(bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier))
        super().mousePressEvent(e)


_ON_COLOR = {"eye": "#d8d8d8", "lock": "#ff9f0a"}
_OFF_COLOR = "#4a4a4a"


def _icon_toggle(icon_fn, checked: bool, kind: str) -> QToolButton:
    """Flat icon toggle (no background fill): state is conveyed by icon colour/shape
    alone, matching the reference's minimal eye/lock glyphs rather than a filled chip."""
    btn = QToolButton()
    btn.setCheckable(True)
    btn.setChecked(checked)
    btn.setIconSize(QSize(13, 13))
    btn.setFixedSize(20, 20)
    btn.setStyleSheet("QToolButton { background: transparent; border: none; }"
                      "QToolButton:checked { background: transparent; }"
                      "QToolButton:hover { background: #2a2a2a; border-radius: 3px; }")

    def repaint(on: bool) -> None:
        btn.setIcon(icon_fn(on, _ON_COLOR[kind] if on else _OFF_COLOR))

    repaint(checked)
    btn.toggled.connect(repaint)
    return btn


class LayersPanel(QWidget):
    def __init__(self, controller: SceneController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctl = controller
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)

        header = QHBoxLayout()
        header.addWidget(QLabel("Layers"))
        header.addStretch(1)
        add = QPushButton("+ Group")
        add.clicked.connect(lambda: self.ctl.add_group())
        rm = QPushButton("\u2212")
        rm.setToolTip("Remove active group")
        rm.clicked.connect(lambda: self.ctl.remove_group(self.ctl.active_group.id))
        header.addWidget(add)
        header.addWidget(rm)
        lay.addLayout(header)

        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(1)
        self.tree.setIndentation(14)
        lay.addWidget(self.tree, 1)

        controller.shapesChanged.connect(self.rebuild)
        controller.sequenceChanged.connect(lambda _s: self.rebuild())
        controller.selectionChanged.connect(self._sync_selection)
        controller.groupChanged.connect(self._sync_selection)
        self.rebuild()

    def rebuild(self) -> None:
        self.tree.clear()
        seq = self.ctl.sequence
        shapes = self.ctl.map.shapes
        for group in reversed(seq.groups):     # top group shown first, like the original
            gi = QTreeWidgetItem()
            gi.setData(0, ROLE, ("group", group.id))
            self.tree.addTopLevelItem(gi)
            self.tree.setItemWidget(gi, 0, self._row(
                f"{group.name}  ({len(group.shape_ids)})", group, "group", group.id))
            gi.setExpanded(not group.folded)
            for sid in reversed(group.shape_ids):
                shape = shapes.get(sid)
                if shape is None:
                    continue
                si = QTreeWidgetItem()
                si.setData(0, ROLE, ("shape", sid))
                gi.addChild(si)
                self.tree.setItemWidget(si, 0, self._row(shape.name, shape, "shape", sid))
        self._sync_selection()

    def _row(self, text: str, obj, kind: str, ident: str) -> _Row:
        row = _Row(text, obj.visible, obj.locked)
        row.clicked.connect(lambda shift, k=kind, i=ident: self._on_row_clicked(k, i, shift))
        row.eye_btn.toggled.connect(lambda on, o=obj: self._on_visible(o, on))
        row.lock_btn.toggled.connect(lambda on, o=obj: self._on_locked(o, on))
        return row

    def _on_row_clicked(self, kind: str, ident: str, shift: bool) -> None:
        if kind == "group":
            self.ctl.set_active_group(ident)
        else:
            self.ctl.select_shape(ident, shift)

    def _on_visible(self, obj, on: bool) -> None:
        obj.visible = on
        self.ctl.shapesChanged.emit()

    def _on_locked(self, obj, on: bool) -> None:
        obj.locked = on
        self.ctl.shapesChanged.emit()

    def _sync_selection(self) -> None:
        sel = self.ctl.selection
        active = self.ctl.active_group.id
        self.tree.blockSignals(True)
        it = self.tree.invisibleRootItem()
        for i in range(it.childCount()):
            gi = it.child(i)
            kind, ident = gi.data(0, ROLE)
            gi.setSelected(ident == active)
            for j in range(gi.childCount()):
                si = gi.child(j)
                si.setSelected(si.data(0, ROLE)[1] in sel)
        self.tree.blockSignals(False)
