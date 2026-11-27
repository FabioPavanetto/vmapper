"""Output > Master Shaders > "+": browse the Master Shader library (bundled .fs
files in `vmapper/render/shaders/{generative,filters}/` plus anything the user
has imported into `vmapper/render/shaders/user_effects/{generative,filters}/`),
search by name, import an external one, and double-click to add it to the
project's Master Shaders chain. Matches the reference app's "Shaders" window
workflow: "+" opens this browser, double-click imports the shader so it can be
activated. A user-imported file with no "inputImage" input also becomes
available as a per-shape "Generative" effect -- see `_import_shader`.
"""
from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, \
    QListWidgetItem, QPushButton, QVBoxLayout, QWidget

from vmapper.ui import icons

ROLE = Qt.ItemDataRole.UserRole


class ShadersBrowserDialog(QDialog):
    shaderChosen = Signal(str)   # effect id, e.g. "master.box_blur"

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Shaders")
        self.resize(560, 440)

        root = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("Post-Processing"))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter by name\u2026")
        self.search.textChanged.connect(self._apply_filter)
        top.addWidget(self.search, 1)
        root.addLayout(top)

        self.list = QListWidget()
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setIconSize(QSize(56, 56))
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.setSpacing(10)
        self.list.itemDoubleClicked.connect(self._on_double_clicked)
        root.addWidget(self.list, 1)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        imp = QPushButton("Import Shader \u2795")
        imp.clicked.connect(self._import_shader)
        bottom.addWidget(imp)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        bottom.addWidget(close)
        root.addLayout(bottom)

        self.reload()

    def reload(self) -> None:
        from vmapper.render.scene_view import _master_effects
        _master_effects.cache_clear()
        self.list.clear()
        for effect_id, effect in sorted(_master_effects().items(), key=lambda kv: kv[1].label):
            item = QListWidgetItem(icons.icon_shader_tile(), effect.label)
            item.setData(ROLE, effect_id)
            self.list.addItem(item)

    def _apply_filter(self, text: str) -> None:
        text = text.lower()
        for i in range(self.list.count()):
            item = self.list.item(i)
            item.setHidden(text not in item.text().lower())

    def _on_double_clicked(self, item: QListWidgetItem) -> None:
        self.shaderChosen.emit(item.data(ROLE))

    def _import_shader(self) -> None:
        """Import a user-supplied ISF file into `shaders/user_effects/` (kept apart
        from the app's own bundled `shaders/generative/` and `shaders/filters/` so
        it's obvious on disk what the app ships versus what the user added).

        Routed automatically by the shader's own "inputImage" INPUT, not by where
        the user drops it: a real post-processing filter (has "inputImage",
        samples existing content) lands in `user_effects/filters/`; a
        self-contained generator (no "inputImage") lands in
        `user_effects/generative/` and becomes selectable as a per-shape
        "Generative" effect too, confined to that shape, not just full-frame
        here in Master Shaders.
        """
        name, _ = QFileDialog.getOpenFileName(self, "Import shader", "", "ISF shader (*.fs *.frag)")
        if not name:
            return
        from PySide6.QtWidgets import QMessageBox

        from vmapper.render import isf, shader_loader as sl
        src = Path(name)
        try:
            probe = isf.parse_isf(src.read_text(errors="replace"), f"probe.{src.stem}")
        except isf.ISFError as exc:
            QMessageBox.warning(self, "Import Shader", f"Not a valid ISF shader: {exc}")
            return

        sub = "filters" if probe.sampler else "generative"
        dest_dir = Path(sl.SHADER_DIR) / "user_effects" / sub
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / src.name
        try:
            shutil.copy2(name, dest)
        except OSError as exc:
            QMessageBox.warning(self, "Import Shader", f"Couldn't copy the file: {exc}")
            return
        try:
            isf.load_isf_file(dest, category="master")
        except isf.ISFError as exc:
            dest.unlink(missing_ok=True)
            QMessageBox.warning(self, "Import Shader", f"Not a valid ISF shader: {exc}")
            return

        from vmapper.render.scene_view import _effects
        _effects.cache_clear()
        self.reload()
        if not probe.sampler:
            # It has no "inputImage", so it's a generator, not a post-processing
            # filter: it won't appear in this Master Shaders list (that list is
            # full-frame filters only). Say so explicitly instead of leaving the
            # user wondering why the import seems to have done nothing here.
            QMessageBox.information(
                self, "Import Shader",
                f"\u201c{src.stem}\u201d has no \u201cinputImage\u201d input, so it's a "
                "generative shader, not a post-processing filter. It won't appear in "
                "this Master Shaders list (full-frame only) -- select it from a "
                "shape's Effects panel, under the \u201cGenerative\u201d category, instead.")
