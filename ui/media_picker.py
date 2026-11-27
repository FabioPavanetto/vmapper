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

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QVBoxLayout, QWidget)

from vmapper.core.media import CameraSource, ImageSource, NDISource, SyphonSource, VideoSource
from vmapper.core.model import new_id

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

        self.current_label = QLabel(state.media_id or "(no media)")
        root.addWidget(self.current_label)

        self.preview = QLabel("No preview")
        self.preview.setFixedSize(*PREVIEW_SIZE)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setStyleSheet("background: #0e0e0e; border: 1px solid #333; color: #5a5a5a;")
        root.addWidget(self.preview)

        self.type_combo = QComboBox()
        self.type_combo.addItems(TYPES)
        self.type_combo.currentTextChanged.connect(self._rebuild_type_controls)
        root.addWidget(self.type_combo)

        self.type_host = QWidget()
        self.type_layout = QVBoxLayout(self.type_host)
        self.type_layout.setContentsMargins(0, 4, 0, 0)
        root.addWidget(self.type_host)

        self._rebuild_type_controls(self.type_combo.currentText())

        self._timer = QTimer(self)
        self._timer.setInterval(200)
        self._timer.timeout.connect(self._refresh_preview)
        self._timer.start()
        self._refresh_preview()

    # ---- adopt a newly picked source --------------------------------------
    def _adopt(self, src, display_name: str) -> None:
        mid = new_id("media")
        self.ctl.media.add(mid, src)
        self.state.media_id = mid
        # picking content implies "show it": also enabling here matters, not
        # just cosmetically -- `SceneController._gc_media()` runs on this same
        # `shapesChanged` emit and drops any media_id not referenced by an
        # *enabled* category, so a source picked before the separate "Media"
        # checkbox is ticked would otherwise be stopped and removed right away.
        self.state.enabled = True
        self.current_label.setText(display_name)
        self.ctl.shapesChanged.emit()
        self._refresh_preview()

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
            self._adopt(ImageSource(name) if kind == "image" else VideoSource(name),
                       name.rsplit("/", 1)[-1])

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
        use.clicked.connect(lambda: self._adopt(CameraSource(combo.currentData() or ""),
                                                combo.currentText()))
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
                self._adopt(SyphonSource(field.text()), field.text() or "Syphon")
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
                self._adopt(NDISource(field.text()), field.text())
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
        src = self.ctl.media.get(self.state.media_id) if self.state.media_id else None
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
