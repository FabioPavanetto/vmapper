"""MediaPicker: pick a content source type from a dropdown (Image/Video/
Camera/Syphon/NDI), show that type's own parameters below it (file path,
camera device, Syphon/NDI server name), and a small live preview of whatever
source is currently assigned -- the "Media" section of `sources_panel.py`.

Previously this was one row of 5 buttons (Image.../Video.../Camera.../
Syphon.../NDI...) with no indication of which type was active and no preview;
replaced by an explicit type selector so only the relevant controls show, plus
a thumbnail refreshed on a timer so a live source (camera/video) actually
looks live, not just a static snapshot.
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMenu, QMessageBox, QPushButton, QVBoxLayout, QWidget)

from vmapper.core.media import CameraSource, NDISource, SyphonSource

LIB_THUMB = QSize(72, 40)
ROLE = Qt.ItemDataRole.UserRole

SYPHON_SETUP_HINT = ("Not installed. In an isolated venv (its PyObjC pin can conflict with other "
                     "tools): python3 -m venv .venv && .venv/bin/pip install 'vmapper[syphon]'")
NDI_SETUP_HINT = ("Not installed. Needs the free NDI Runtime (https://ndi.video) plus: "
                  "python3 -m venv .venv && .venv/bin/pip install 'vmapper[ndi]'")

TYPES = ["Image", "Video", "Camera", "Syphon", "NDI"]
PREVIEW_SIZE = (160, 90)


class MediaPicker(QWidget):
    def __init__(self, controller, state, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctl = controller
        self.state = state

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        self.current_label = QLabel(self._current_name())
        root.addWidget(self.current_label)

        self.preview = QLabel("No preview")
        self.preview.setFixedSize(*PREVIEW_SIZE)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setStyleSheet("background: #0e0e0e; border: 1px solid #333; color: #5a5a5a;")
        root.addWidget(self.preview)

        root.addWidget(QLabel("Library \u2014 click to use, right-click to remove"))
        self.library = QListWidget()
        self.library.setViewMode(QListWidget.ViewMode.IconMode)
        self.library.setIconSize(LIB_THUMB)
        self.library.setGridSize(QSize(LIB_THUMB.width() + 12, LIB_THUMB.height() + 30))
        self.library.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.library.setMovement(QListWidget.Movement.Static)
        self.library.setWordWrap(True)
        self.library.setMinimumHeight(LIB_THUMB.height() + 40)
        self.library.setMaximumHeight(3 * (LIB_THUMB.height() + 30) + 8)
        self.library.itemClicked.connect(lambda it: self.use_item(it.data(ROLE)))
        self.library.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.library.customContextMenuRequested.connect(self._library_menu)
        root.addWidget(self.library)
        self.ctl.mediaLibraryChanged.connect(self.refresh_library)

        root.addWidget(QLabel("Add new"))
        self.type_combo = QComboBox()
        self.type_combo.addItems(TYPES)
        self.type_combo.currentTextChanged.connect(self._rebuild_type_controls)
        root.addWidget(self.type_combo)

        self.type_host = QWidget()
        self.type_layout = QVBoxLayout(self.type_host)
        self.type_layout.setContentsMargins(0, 4, 0, 0)
        root.addWidget(self.type_host)

        self._rebuild_type_controls(self.type_combo.currentText())
        self.refresh_library()

        self._timer = QTimer(self)
        self._timer.setInterval(200)
        self._timer.timeout.connect(self._refresh_preview)
        self._timer.start()
        self._refresh_preview()

    # ---- library ----------------------------------------------------------------
    def _current_name(self) -> str:
        item = self.ctl.project.media.get(self.state.media_id) if self.state.media_id else None
        return item.name if item is not None else "(no media)"

    def refresh_library(self) -> None:
        self.library.clear()
        for mid, item in self.ctl.project.media.items():
            it = QListWidgetItem(_thumbnail(item), item.name)
            it.setData(ROLE, mid)
            it.setToolTip(f"{item.kind}: {item.path}")
            self.library.addItem(it)
            if mid == self.state.media_id:
                it.setSelected(True)
        self.current_label.setText(self._current_name())

    def use_item(self, mid: str) -> None:
        """Assign a library item to this shape's Media."""
        if mid not in self.ctl.project.media:
            return
        self.ctl.assign_media(self.state, mid)
        self.current_label.setText(self._current_name())
        self._refresh_preview()

    def _library_menu(self, pos) -> None:
        it = self.library.itemAt(pos)
        if it is None:
            return
        mid = it.data(ROLE)
        menu = QMenu(self)
        menu.addAction("Use", lambda: self.use_item(mid))
        rm = menu.addAction("Remove from library", lambda: self.ctl.remove_media_item(mid))
        rm.setEnabled(not self.ctl.media_in_use(mid))
        menu.exec(self.library.mapToGlobal(pos))

    # ---- adopt a newly picked source --------------------------------------
    def _adopt(self, kind: str, path: str, display_name: str) -> None:
        """Add (or reuse) a library item and show it on this shape."""
        self.ctl.begin_change()
        mid = self.ctl.add_media_item(kind, path, display_name)
        self.use_item(mid)

    # ---- type-specific controls --------------------------------------------
    def _clear_type_layout(self) -> None:
        while self.type_layout.count():
            item = self.type_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()

    def _rebuild_type_controls(self, type_name: str) -> None:
        self._clear_type_layout()
        {
            "Image": self._build_image_controls,
            "Video": self._build_video_controls,
            "Camera": self._build_camera_controls,
            "Syphon": self._build_syphon_controls,
            "NDI": self._build_ndi_controls,
        }[type_name]()

    def _build_image_controls(self) -> None:
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        btn = QPushButton("Browse\u2026")
        btn.clicked.connect(lambda: self._load_file("image"))
        lay.addWidget(btn)
        lay.addStretch(1)
        self.type_layout.addWidget(row)

    def _build_video_controls(self) -> None:
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        btn = QPushButton("Browse\u2026")
        btn.clicked.connect(lambda: self._load_file("video"))
        lay.addWidget(btn)
        lay.addStretch(1)
        self.type_layout.addWidget(row)

    def _load_file(self, kind: str) -> None:
        flt = ("Images (*.png *.jpg *.jpeg *.gif *.bmp *.webp)" if kind == "image"
              else "Video (*.mp4 *.mov *.m4v *.avi *.mkv *.webm)")
        name, _ = QFileDialog.getOpenFileName(self, f"Load {kind}", "", flt)
        if name:
            self._adopt(kind, name, name.rsplit("/", 1)[-1])

    def _build_camera_controls(self) -> None:
        devices = CameraSource.available_devices()
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        combo = QComboBox()
        if devices:
            for dev_id, desc in devices:
                combo.addItem(desc, dev_id)
        else:
            combo.addItem("No camera devices found")
            combo.setEnabled(False)
        lay.addWidget(combo, 1)
        use = QPushButton("Use")
        use.setEnabled(bool(devices))
        use.clicked.connect(lambda: self._adopt("camera", combo.currentData() or "", combo.currentText()))
        lay.addWidget(use)
        self.type_layout.addWidget(row)

    def _build_syphon_controls(self) -> None:
        available = SyphonSource.available()
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        field = QLineEdit()
        field.setPlaceholderText("Server name (blank = first found)")
        field.setEnabled(available)
        lay.addWidget(field, 1)
        use = QPushButton("Use")
        use.setEnabled(available)
        use.setToolTip("Installed" if available else SYPHON_SETUP_HINT)

        def go() -> None:
            try:
                self._adopt("syphon", field.text(), field.text() or "Syphon")
            except RuntimeError as exc:
                QMessageBox.warning(self, "Syphon", str(exc))
        use.clicked.connect(go)
        lay.addWidget(use)
        self.type_layout.addWidget(row)
        if not available:
            hint = QLabel(SYPHON_SETUP_HINT)
            hint.setWordWrap(True)
            self.type_layout.addWidget(hint)

    def _build_ndi_controls(self) -> None:
        available = NDISource.available()
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        field = QLineEdit()
        field.setPlaceholderText("Source name")
        field.setEnabled(available)
        lay.addWidget(field, 1)
        use = QPushButton("Use")
        use.setEnabled(available)
        use.setToolTip("Installed" if available else NDI_SETUP_HINT)

        def go() -> None:
            if not field.text():
                return
            try:
                self._adopt("ndi", field.text(), field.text())
            except RuntimeError as exc:
                QMessageBox.warning(self, "NDI", str(exc))
        use.clicked.connect(go)
        lay.addWidget(use)
        self.type_layout.addWidget(row)
        if not available:
            hint = QLabel(NDI_SETUP_HINT)
            hint.setWordWrap(True)
            self.type_layout.addWidget(hint)

    # ---- preview -----------------------------------------------------------
    def _refresh_preview(self) -> None:
        src = self.ctl.media_source(self.state.media_id)
        frame = src.frame() if src is not None else None
        if frame is None:
            self.preview.setPixmap(QPixmap())
            self.preview.setText("No preview")
            return
        w, h, data = frame
        img = QImage(data, w, h, QImage.Format.Format_RGBA8888)
        pix = QPixmap.fromImage(img).scaled(
            self.preview.width(), self.preview.height(),
            Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        self.preview.setText("")
        self.preview.setPixmap(pix)


def _thumbnail(item) -> QIcon:
    """Library tile: the image itself for pictures, a labelled placeholder otherwise."""
    pix = QPixmap(LIB_THUMB)
    pix.fill(QColor("#101010"))
    if item.kind == "image":
        img = QPixmap(item.path)
        if not img.isNull():
            img = img.scaled(LIB_THUMB, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            qp = QPainter(pix)
            qp.drawPixmap((LIB_THUMB.width() - img.width()) // 2, (LIB_THUMB.height() - img.height()) // 2, img)
            qp.end()
            return QIcon(pix)
    qp = QPainter(pix)
    qp.setPen(QColor("#9a9a9a"))
    qp.drawText(pix.rect(), Qt.AlignmentFlag.AlignCenter,
                {"video": "\u25b6 video", "camera": "camera", "syphon": "syphon", "ndi": "ndi"}.get(item.kind, "?"))
    qp.end()
    return QIcon(pix)
