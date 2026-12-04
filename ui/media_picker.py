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

SYPHON_SETUP_HINT = "Syphon is available on macOS only. Install it with: pip install syphon-python"
NDI_SETUP_HINT = "NDI input is not installed. Install it with: pip install cyndilib"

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

        root.addWidget(QLabel("Add a source"))
        self.type_combo = QComboBox()
        self.type_combo.addItems(TYPES)
        self.type_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.type_combo.setMinimumContentsLength(8)
        self.type_combo.currentTextChanged.connect(self._rebuild_type_controls)
        root.addWidget(self.type_combo)

        self.type_host = QWidget()
        self.type_layout = QVBoxLayout(self.type_host)
        self.type_layout.setContentsMargins(0, 4, 0, 0)
        root.addWidget(self.type_host)


        root.addWidget(QLabel("Library \u2014 click to use, right-click to remove"))
        self.library = QListWidget()
        self.library.setViewMode(QListWidget.ViewMode.IconMode)
        self.library.setIconSize(LIB_THUMB)
        self.library.setGridSize(QSize(LIB_THUMB.width() + 12, LIB_THUMB.height() + 30))
        self.library.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.library.setMovement(QListWidget.Movement.Static)
        self.library.setWordWrap(True)
        self.library.setMinimumHeight(LIB_THUMB.height() + 24)
        self.library.setMaximumHeight(3 * (LIB_THUMB.height() + 30) + 8)
        self.library.itemClicked.connect(lambda it: self.use_item(it.data(ROLE)))
        self.library.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.library.customContextMenuRequested.connect(self._library_menu)
        root.addWidget(self.library)
        self.ctl.mediaLibraryChanged.connect(self.refresh_library)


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

    def _live_source_controls(self, kind: str, label: str, available: bool, hint: str, list_fn, empty: str) -> None:
        """Syphon / NDI: a combo of the senders found right now + Refresh + Use."""
        row = QWidget()
        lay = QVBoxLayout(row)               # the sources panel is narrow: stack, don't squeeze
        lay.setContentsMargins(0, 0, 0, 0)
        combo = QComboBox()
        combo.setEditable(False)
        combo.setMinimumContentsLength(8)
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        refresh = QPushButton("Refresh")
        use = QPushButton("Use")
        for w in (combo, refresh, use):
            w.setEnabled(available)
        use.setToolTip("Show the selected source on this shape" if available else hint)
        lay.addWidget(combo)
        buttons = QHBoxLayout()
        buttons.addWidget(refresh)
        buttons.addWidget(use)
        lay.addLayout(buttons)
        self.type_layout.addWidget(row)
        status = QLabel("")
        status.setWordWrap(True)
        self.type_layout.addWidget(status)

        def fill() -> None:
            combo.clear()
            items = list_fn() if available else []
            for text, name in items:
                combo.addItem(text, name)
            use.setEnabled(available and bool(items))
            if not available:
                status.setText(hint)
            elif items:
                status.setText(f"{len(items)} {label} source(s) found.")
            else:
                combo.addItem(empty)
                status.setText(empty + " Start the sender, then press Refresh.")

        def go() -> None:
            name = combo.currentData()
            if name is None:
                return
            try:
                self._adopt(kind, name, f"{label}: {combo.currentText()}")
            except RuntimeError as exc:
                QMessageBox.warning(self, label, str(exc))
        refresh.clicked.connect(fill)
        use.clicked.connect(go)
        fill()

    def _build_syphon_controls(self) -> None:
        self._live_source_controls(
            "syphon", "Syphon", SyphonSource.available(), SYPHON_SETUP_HINT,
            lambda: [(f"{n} ({app})" if app else n, n) for n, app in SyphonSource.available_servers()],
            "No Syphon server running.")

    def _build_ndi_controls(self) -> None:
        self._live_source_controls(
            "ndi", "NDI", NDISource.available(), NDI_SETUP_HINT,
            lambda: [(n, n) for n in NDISource.available_sources()],
            "No NDI source found on the network.")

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
