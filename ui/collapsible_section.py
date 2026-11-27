"""CollapsibleSection: a small "accordion" group box (chevron header + hideable
content), used by the Effects panel to lay out its per-category parameters in
named groups (Color, Parameters, Duplications, ...) matching the reference
app's panel layout, instead of one long always-expanded form.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPushButton, QVBoxLayout, QWidget


class CollapsibleSection(QWidget):
    """A titled section that can be collapsed to just its header.

    Callers add their own content widgets/layouts into `.content_layout`; the
    header toggles `.content`'s visibility. Starts expanded by default.
    """

    def __init__(self, title: str, parent: QWidget | None = None, expanded: bool = True) -> None:
        super().__init__(parent)
        self.title = title
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(2)

        self.header = QPushButton()
        self.header.setCheckable(True)
        self.header.setChecked(expanded)
        self.header.setCursor(Qt.CursorShape.PointingHandCursor)
        self.header.setStyleSheet(
            "QPushButton { text-align: left; background: #262626; color: #cfcfcf; "
            "border: none; border-radius: 3px; padding: 4px 8px; font-weight: 600; }"
            "QPushButton:hover { background: #2e2e2e; }"
        )
        self.header.toggled.connect(self._on_toggled)
        outer.addWidget(self.header)

        self.content = QWidget()
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(8, 4, 4, 4)
        outer.addWidget(self.content)

        self._apply_label(expanded)
        self.content.setVisible(expanded)

    def _on_toggled(self, expanded: bool) -> None:
        self._apply_label(expanded)
        self.content.setVisible(expanded)

    def _apply_label(self, expanded: bool) -> None:
        chevron = "\u25be" if expanded else "\u25b8"
        self.header.setText(f"{chevron}  {self.title}")

    def is_expanded(self) -> bool:
        return self.header.isChecked()

    def set_expanded(self, expanded: bool) -> None:
        self.header.setChecked(expanded)
