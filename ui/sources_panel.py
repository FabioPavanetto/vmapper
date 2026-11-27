"""Sources dock: Media content (image/video/camera/Syphon/NDI) for the selected
shape, matching the reference app's separate "Sources" panel instead of mixing
it into "Group Effects" (Border/Line/...).

Generative/filter shaders are NOT here: they're applied through the single
"Shaders" panel/importer instead (see `master_shaders_panel.py` and
`shaders_browser_dialog.py`) -- pick a shader there, choose "This Shape" or
"Master (All)", and it's applied without the user needing to know or care
whether the file happens to declare an "inputImage" input. Keeping one single
import point for shaders (instead of a second one here) is what this panel
used to have and was removed to stop that duplication.

Reuses `EffectsPanel`'s existing `_media_picker` so Media content here stays
pixel- and behaviour-identical to how it has always rendered its picker.
"""
from __future__ import annotations

from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from vmapper.ui.controller import SceneController
from vmapper.ui.effects_panel import EffectsPanel


class SourcesPanel(QWidget):
    def __init__(self, controller: SceneController, effects_panel: EffectsPanel,
                parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctl = controller
        self.ep = effects_panel        # reuse its media-picker builder

        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)
        outer.addWidget(QLabel("Sources"))
        self._target_label = QLabel("No shape selected")
        outer.addWidget(self._target_label)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self._detail = QWidget()
        self._detail_layout = QVBoxLayout(self._detail)
        self._detail_layout.addStretch(1)
        scroll.setWidget(self._detail)
        outer.addWidget(scroll, 1)

        controller.selectionChanged.connect(self.rebuild)
        controller.sequenceChanged.connect(lambda _s: self.rebuild())
        self.rebuild()

    def _selected_shape(self):
        return self.ep._selected_shape()

    def rebuild(self) -> None:
        from vmapper.ui.effects_panel import _clear_layout
        _clear_layout(self._detail_layout)
        shape = self._selected_shape()
        if shape is None:
            n = len(self.ctl.selection)
            self._target_label.setText("Select one shape to assign its content"
                                       if n != 1 else "")
            self._detail_layout.addStretch(1)
            return
        self._target_label.setText(f"Sources \u2014 {shape.name}")
        self._detail_layout.addWidget(self._media_section(shape))
        self._detail_layout.addStretch(1)

    # ---- Media: image/video/camera/Syphon/NDI ---------------------------
    def _media_section(self, shape) -> QWidget:
        state = shape.category("media")
        media_effects = self.ep.by_category.get("media", [])
        if not state.effect and media_effects:
            # the single "media.texture" effect -- previously set as soon as the
            # Group Effects "Media" tile was expanded; that tile is gone now, so
            # set it here instead, or an assigned media_id would never render.
            state.effect = media_effects[0].id
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 8)
        header = QHBoxLayout()
        enable = QCheckBox("Media")
        enable.setChecked(state.enabled)
        enable.toggled.connect(lambda on: self._toggle(state, on))
        header.addWidget(enable)
        header.addStretch(1)
        lay.addLayout(header)
        lay.addWidget(self.ep._media_picker(state))
        return host

    def _toggle(self, state, on: bool) -> None:
        self.ctl.begin_change()
        state.enabled = on
        self.ctl.shapesChanged.emit()
