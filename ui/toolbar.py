"""Top toolbar: master opacity + shape tools, mirroring the reference layout."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import QLabel, QSlider, QToolBar, QWidget

from vmapper.ui import icons
from vmapper.ui.controller import SceneController

TOOL_LABELS = [("select", "Select", icons.icon_select), ("rectangle", "Rectangle", icons.icon_rectangle),
               ("ellipse", "Ellipse", icons.icon_ellipse), ("triangle", "Triangle", icons.icon_triangle),
               ("pen", "Pen (bezier)", icons.icon_pen), ("grid", "Grid", icons.icon_grid)]


class EditorToolBar(QToolBar):
    def __init__(self, controller: SceneController, parent: QWidget | None = None) -> None:
        super().__init__("Tools", parent)
        self.ctl = controller
        self.setMovable(False)

        self.addWidget(QLabel(" Master "))
        self.master = QSlider(Qt.Orientation.Horizontal)
        self.master.setFixedWidth(120)
        self.master.setRange(0, 100)
        self.master.setValue(int(controller.project.master_opacity * 100))
        self.master.valueChanged.connect(self._on_master)
        self.addWidget(self.master)
        self.master_label = QLabel(" 100% ")
        self.addWidget(self.master_label)
        self.addSeparator()

        self._actions: dict[str, QAction] = {}
        group = QActionGroup(self)
        group.setExclusive(True)
        for key, label, icon_fn in TOOL_LABELS:
            act = QAction(icon_fn(), label, self)
            act.setToolTip(label)
            act.setCheckable(True)
            act.setChecked(key == controller.tool)
            act.triggered.connect(lambda _c=False, k=key: self.ctl.set_tool(k))
            group.addAction(act)
            self.addAction(act)
            self._actions[key] = act

        controller.toolChanged.connect(self._on_tool_changed)

    def _on_master(self, v: int) -> None:
        self.ctl.project.master_opacity = v / 100.0
        self.master_label.setText(f" {v}% ")

    def _on_tool_changed(self, tool: str) -> None:
        if tool in self._actions and not self._actions[tool].isChecked():
            self._actions[tool].setChecked(True)
