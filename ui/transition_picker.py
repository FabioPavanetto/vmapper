"""Transition picker: a grid of every sequence transition with its preview thumbnail.
Opened from Sequence Settings > Transition; double-click or "Select" picks one."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QPushButton,
                               QVBoxLayout, QWidget)

from vmapper.render import transitions as tr

ROLE = Qt.ItemDataRole.UserRole
THUMB = QSize(192, 108)

_QSS = """
QListWidget { background: #1e1e1e; border: 1px solid #2c2c2c; border-radius: 6px; padding: 8px; }
QListWidget::item { color: #e6e6e6; border: 2px solid transparent; border-radius: 6px; padding: 4px; }
QListWidget::item:hover { background: #2a2a2a; }
QListWidget::item:selected { background: #2a2a2a; border: 2px solid #ff9f0a; color: #ffffff; }
"""


class TransitionPickerDialog(QDialog):
    def __init__(self, current: str | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Transitions")
        self.resize(960, 640)
        self.selected_id: str | None = None

        root = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter by name\u2026")
        self.search.textChanged.connect(self._apply_filter)
        root.addWidget(self.search)

        self.list = QListWidget()
        self.list.setStyleSheet(_QSS)
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setIconSize(THUMB)
        self.list.setGridSize(QSize(THUMB.width() + 16, THUMB.height() + 40))
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.setUniformItemSizes(True)
        self.list.setWordWrap(True)
        self.list.itemDoubleClicked.connect(lambda _i: self._choose())
        self.list.currentItemChanged.connect(lambda cur, _p: self.select_btn.setEnabled(cur is not None))
        root.addWidget(self.list, 1)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        bottom.addWidget(cancel)
        self.select_btn = QPushButton("Select")
        self.select_btn.setDefault(True)
        self.select_btn.clicked.connect(self._choose)
        bottom.addWidget(self.select_btn)
        root.addLayout(bottom)

        current = tr.normalize_id(current)
        for t in tr.TRANSITIONS.values():
            pix = QPixmap(str(t.thumbnail))
            icon = QIcon()
            if not pix.isNull():
                icon.addPixmap(pix, QIcon.Mode.Normal)
                icon.addPixmap(pix, QIcon.Mode.Selected)     # no blue selection tint on the preview
            item = QListWidgetItem(icon, t.label)
            item.setData(ROLE, t.id)
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
            self.list.addItem(item)
            if t.id == current:
                self.list.setCurrentItem(item)
        if self.list.currentItem() is not None:
            self.list.scrollToItem(self.list.currentItem(), QListWidget.ScrollHint.PositionAtCenter)

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self.list.doItemsLayout()          # re-flow the grid for the final width (4 columns)
        if self.list.currentItem() is not None:
            self.list.scrollToItem(self.list.currentItem(), QListWidget.ScrollHint.PositionAtCenter)

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.list.doItemsLayout()

    def _apply_filter(self, text: str) -> None:
        text = text.lower().strip()
        for i in range(self.list.count()):
            item = self.list.item(i)
            item.setHidden(bool(text) and text not in item.text().lower())

    def _choose(self) -> None:
        item = self.list.currentItem()
        if item is None or item.isHidden():
            return
        self.selected_id = item.data(ROLE)
        self.accept()


def pick_transition(current: str | None, parent: QWidget | None = None) -> str | None:
    """Modal picker; the chosen transition id, or None if cancelled."""
    dlg = TransitionPickerDialog(current, parent)
    return dlg.selected_id if dlg.exec() == QDialog.DialogCode.Accepted else None
