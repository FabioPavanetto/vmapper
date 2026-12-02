"""Top toolbar: master opacity + shape tools, mirroring the reference layout."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import QLabel, QSizePolicy, QSlider, QToolBar, QWidget

from vmapper.ui import icons
from vmapper.ui.controller import SceneController

TOOL_LABELS = [("select", "Select", icons.icon_select), ("rectangle", "Rectangle", icons.icon_rectangle),
               ("ellipse", "Ellipse", icons.icon_ellipse), ("triangle", "Triangle", icons.icon_triangle),
               ("pen", "Pen (bezier)", icons.icon_pen), ("grid", "Grid", icons.icon_grid)]


SCENE_GREEN = "#39ff14"
# (key, tooltip, icon, checkable) -- the scene-rectangle group in the middle of the toolbar
SCENE_ACTIONS = [
    ("scene_size", "Scene size (cm)\u2026", icons.icon_scene_size, False),
    ("scene_show", "Show scene rectangle", icons.icon_scene_show, True),
    ("scene_clip", "Project only what is inside the scene rectangle", icons.icon_scene_clip, True),
    ("zoom_out", "Zoom out (Cmd + wheel / pinch)", icons.icon_zoom_out, False),
    ("zoom_in", "Zoom in (Cmd + wheel / pinch)", icons.icon_zoom_in, False),
    ("fit_scene", "Fit the scene rectangle in view", icons.icon_zoom_fit, False),
    ("center_scene", "Centre the scene rectangle in the panel", icons.icon_center, False),
    ("scene_reset", "Reset the scene rectangle (undo its deformation)", icons.icon_scene_reset, False),
]


OBJECT_BLUE = "#39c0ff"
# (key, tooltip, icon) -- object tools, right-aligned at the end of the toolbar
OBJECT_ACTIONS = [
    ("detect", "Detect objects in the background image / camera (inside the scene rectangle)…",
     icons.icon_detect),
    ("merge", "Merge the selected objects into one", icons.icon_merge),
    ("split", "Split: a grid into its cells, or drag a line across an object to cut it", icons.icon_split),
]


class EditorToolBar(QToolBar):
    sceneAction = Signal(str)            # key of a SCENE_ACTIONS button that was pressed
    objectAction = Signal(str)           # key of an OBJECT_ACTIONS button that was pressed
    sceneVisibleToggled = Signal(bool)
    sceneClipToggled = Signal(bool)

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

        # scene rectangle tools, centred in the bar, in bright green
        def spacer() -> QWidget:
            w = QWidget()
            w.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            return w
        self.addWidget(spacer())
        self.scene_actions: dict[str, QAction] = {}
        for key, tip, icon_fn, checkable in SCENE_ACTIONS:
            act = QAction(icon_fn(SCENE_GREEN), tip, self)
            act.setToolTip(tip)
            act.setCheckable(checkable)
            if key == "scene_show":
                act.setChecked(controller.scene_rect.visible)
                act.toggled.connect(self.sceneVisibleToggled.emit)
            elif key == "scene_clip":
                act.setChecked(controller.scene_rect.clip_output)
                act.toggled.connect(self.sceneClipToggled.emit)
            else:
                act.triggered.connect(lambda _c=False, k=key: self.sceneAction.emit(k))
            self.addAction(act)
            self.widgetForAction(act).setStyleSheet(
                "QToolButton:checked { background: #143d0c; border: 1px solid #39ff14; }"
                "QToolButton:hover { background: #1d2a18; }")
            self.scene_actions[key] = act
        self.addWidget(spacer())
        self.object_actions: dict[str, QAction] = {}
        for key, tip, icon_fn in OBJECT_ACTIONS:
            act = QAction(icon_fn(OBJECT_BLUE), tip, self)
            act.setToolTip(tip)
            act.setCheckable(key == "split")      # checked while the cut line tool is armed
            act.triggered.connect(lambda _c=False, k=key: self.objectAction.emit(k))
            self.addAction(act)
            self.widgetForAction(act).setStyleSheet(
                "QToolButton:checked { background: #0d2b3d; border: 1px solid #39c0ff; }"
                "QToolButton:hover { background: #16232b; }")
            self.object_actions[key] = act
        controller.selectionChanged.connect(self._sync_object_actions)
        controller.shapesChanged.connect(self._sync_object_actions)
        self._sync_object_actions()
        controller.projectChanged.connect(self._sync_scene_toggles)

    def _sync_object_actions(self) -> None:
        sel = [sid for sid in self.ctl.selection if sid in self.ctl.map.shapes]
        self.object_actions["merge"].setEnabled(len(sel) >= 2)
        self.object_actions["split"].setEnabled(bool(self.ctl.map.shapes))

    def _sync_scene_toggles(self) -> None:
        rect = self.ctl.scene_rect
        self.scene_actions["scene_show"].setChecked(rect.visible)
        self.scene_actions["scene_clip"].setChecked(rect.clip_output)

    def _on_master(self, v: int) -> None:
        self.ctl.project.master_opacity = v / 100.0
        self.master_label.setText(f" {v}% ")

    def _on_tool_changed(self, tool: str) -> None:
        if tool in self._actions and not self._actions[tool].isChecked():
            self._actions[tool].setChecked(True)
