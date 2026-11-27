"""A custom QDockWidget title bar with a collapse/expand chevron.

Qt's dock splitter already redistributes space among sibling docks stacked in
the same area when one dock's size constraints change -- it just has no
built-in "collapse" affordance to trigger that from the UI. Collapsing here
hides the dock's content and clamps its height to just the title bar
(`QMainWindow.resizeDocks()` forces the shrink immediately rather than only
clamping future resizes), so the Effects/Sources/Shaders docks stacked in the
right dock area grow into the space a collapsed one frees up.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDockWidget, QHBoxLayout, QLabel, QMainWindow, QToolButton, QWidget

_EXPANDED_MAX = 16777215   # Qt's QWIDGETSIZE_MAX magic number: "no constraint"


class CollapsibleDockTitleBar(QWidget):
    def __init__(self, dock: QDockWidget, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._dock = dock
        self._collapsed = False
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 4, 6, 4)
        self.toggle = QToolButton()
        self.toggle.setAutoRaise(True)
        self.toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle.clicked.connect(self._on_toggle)
        lay.addWidget(self.toggle)
        lay.addWidget(QLabel(title.upper()), 1)
        self.setStyleSheet(
            "background: #141414; color: #9a9a9a; font-weight: 600; letter-spacing: 1px;"
        )
        self._apply_label()

    def _on_toggle(self) -> None:
        self.set_collapsed(not self._collapsed)

    def set_collapsed(self, collapsed: bool) -> None:
        self._collapsed = collapsed
        self._apply_label()
        content = self._dock.widget()
        if content is not None:
            content.setVisible(not collapsed)
        if collapsed:
            bar_height = self.sizeHint().height()
            self._dock.setMaximumHeight(bar_height)
            win = self._dock.window()
            if isinstance(win, QMainWindow):
                # setMaximumHeight alone only clamps *future* resizes; ask the
                # dock layout to actually shrink this one now, which is what
                # hands its freed space to the sibling docks sharing the area.
                win.resizeDocks([self._dock], [bar_height], Qt.Orientation.Vertical)
        else:
            self._dock.setMaximumHeight(_EXPANDED_MAX)

    def is_collapsed(self) -> bool:
        return self._collapsed

    def _apply_label(self) -> None:
        self.toggle.setText("\u25b8" if self._collapsed else "\u25be")


def make_collapsible(dock: QDockWidget, title: str) -> CollapsibleDockTitleBar:
    bar = CollapsibleDockTitleBar(dock, title)
    dock.setTitleBarWidget(bar)
    return bar
