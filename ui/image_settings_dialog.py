"""View > Image Settings...: background to trace shapes over -- a .jpg/.png/.bmp
(PNG transparency supported, since we delegate to QImage) or, unlike the reference
app, a live camera connected to the computer. Either is placed INSIDE the scene
rectangle (and follows its deformation, so dragging the rectangle's corners zooms /
distorts the picture to line it up with the real surface):

- Fit to width / Fit to height: scaled keeping aspect, centred in the rectangle.
- Expand: stretched to fill the rectangle exactly, aspect ignored.
- Custom: a fixed width/height/position in the rectangle's pixels.

Edits only apply on OK, matching the reference ("Fai clic su OK per applicare le
modifiche oppure su Annulla per uscire dalla finestra senza salvarle").
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QPushButton, QRadioButton, QSlider,
                               QVBoxLayout, QWidget)

from vmapper.core.model import BackgroundImage, Project

FIT_LABELS = [
    ("width", "Fit to width (centred in the scene rectangle, keeps aspect)"),
    ("height", "Fit to height (centred in the scene rectangle, keeps aspect)"),
    ("expand", "Expand (fills the scene rectangle exactly, aspect ignored)"),
    ("custom", "Custom (fixed size and position in the rectangle's pixels)"),
]


class ImageSettingsDialog(QDialog):
    def __init__(self, project: Project, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.project = project
        self.setWindowTitle("Image Settings")
        bg = project.bg_image
        self._image_size = (0, 0)

        root = QVBoxLayout(self)
        src_row = QHBoxLayout()
        self.src_image = QRadioButton("Image file")
        self.src_camera = QRadioButton("Camera")
        self.src_image.setChecked(bg.source != "camera")
        self.src_camera.setChecked(bg.source == "camera")
        src_group = QButtonGroup(self)
        src_group.addButton(self.src_image)
        src_group.addButton(self.src_camera)
        src_row.addWidget(QLabel("Source"))
        src_row.addWidget(self.src_image)
        src_row.addWidget(self.src_camera)
        src_row.addStretch(1)
        root.addLayout(src_row)

        cam_row = QHBoxLayout()
        self.camera_combo = QComboBox()
        self.camera_combo.setMinimumWidth(260)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(lambda: self._fill_cameras(self.camera_combo.currentData()))
        cam_row.addWidget(self.camera_combo, 1)
        cam_row.addWidget(refresh)
        self._camera_row = _wrap(cam_row)
        root.addWidget(self._camera_row)
        self._fill_cameras(bg.camera_id)

        file_row = QHBoxLayout()
        self.path_edit = QLineEdit(bg.path or "")
        self.path_edit.setReadOnly(True)
        browse = QPushButton("Choose file\u2026")
        browse.clicked.connect(self._browse)
        file_row.addWidget(self.path_edit, 1)
        file_row.addWidget(browse)
        self._file_row = _wrap(file_row)
        root.addWidget(self._file_row)
        self.src_image.toggled.connect(self._update_source_enabled)

        self.preview = QLabel()
        self.preview.setFixedHeight(140)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setStyleSheet("background: #0e0e0e; border: 1px solid #333;")
        root.addWidget(self.preview)

        self._fit_group = QButtonGroup(self)
        self._fit_buttons: dict[str, QRadioButton] = {}
        for fit, label in FIT_LABELS:
            b = QRadioButton(label)
            b.setChecked(fit == bg.fit)
            self._fit_group.addButton(b)
            root.addWidget(b)
            self._fit_buttons[fit] = b
            if fit == "custom":
                self._custom_radio = b
        self._fit_group.buttonToggled.connect(self._on_fit_changed)

        custom_box = QFormLayout()
        size_row = QHBoxLayout()
        self.custom_w = QDoubleSpinBox()
        self.custom_h = QDoubleSpinBox()
        for s in (self.custom_w, self.custom_h):
            s.setRange(1.0, 100000.0)
        self.custom_w.setValue(bg.custom_w or project.canvas[0])
        self.custom_h.setValue(bg.custom_h or project.canvas[1])
        self.link_btn = QPushButton("\U0001f517")   # link emoji doubles as a chain icon
        self.link_btn.setCheckable(True)
        self.link_btn.setChecked(True)
        self.link_btn.setFixedWidth(28)
        self.link_btn.setToolTip("Keep aspect ratio while editing width/height")
        size_row.addWidget(self.custom_w)
        size_row.addWidget(QLabel("\u00d7"))
        size_row.addWidget(self.custom_h)
        size_row.addWidget(self.link_btn)
        custom_box.addRow("Size", _wrap(size_row))

        pos_row = QHBoxLayout()
        self.custom_x = QDoubleSpinBox()
        self.custom_y = QDoubleSpinBox()
        for s in (self.custom_x, self.custom_y):
            s.setRange(-100000.0, 100000.0)
        self.custom_x.setValue(bg.custom_x)
        self.custom_y.setValue(bg.custom_y)
        pos_row.addWidget(QLabel("X"))
        pos_row.addWidget(self.custom_x)
        pos_row.addWidget(QLabel("Y"))
        pos_row.addWidget(self.custom_y)
        custom_box.addRow("Position", _wrap(pos_row))
        self._custom_box_widget = _wrap(custom_box)
        root.addWidget(self._custom_box_widget)

        self.custom_w.valueChanged.connect(self._on_width_changed)
        self.custom_h.valueChanged.connect(self._on_height_changed)

        opacity_row = QHBoxLayout()
        opacity_row.addWidget(QLabel("Opacity"))
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(0, 100)
        self.opacity.setValue(int(bg.opacity * 100))
        opacity_row.addWidget(self.opacity)
        root.addLayout(opacity_row)

        btns = QHBoxLayout()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("OK")
        ok.setDefault(True)
        ok.clicked.connect(self._accept)
        btns.addStretch(1)
        btns.addWidget(cancel)
        btns.addWidget(ok)
        root.addLayout(btns)

        if bg.path:
            self._load_preview(bg.path)
        self._update_custom_enabled()
        self._update_source_enabled()

    def _fill_cameras(self, select: str | None = None) -> None:
        from vmapper.ui.background_camera import camera_devices
        self.camera_combo.clear()
        self.camera_combo.addItem("Default camera", "")
        for dev_id, name in camera_devices():
            self.camera_combo.addItem(name, dev_id)
        i = self.camera_combo.findData(select if select is not None else "")
        self.camera_combo.setCurrentIndex(max(i, 0))

    def _update_source_enabled(self) -> None:
        image = self.src_image.isChecked()
        self._file_row.setEnabled(image)
        self._camera_row.setEnabled(not image)
        if not image:
            self.preview.setText("Live camera: shown inside the scene rectangle")
        elif self.path_edit.text():
            self._load_preview(self.path_edit.text())
        else:
            self.preview.setText("")

    def _browse(self) -> None:
        name, _ = QFileDialog.getOpenFileName(self, "Choose background image", "",
                                              "Images (*.jpg *.jpeg *.png *.bmp)")
        if name:
            self.path_edit.setText(name)
            self._load_preview(name)

    def _load_preview(self, path: str) -> None:
        img = QImage(path)
        if img.isNull():
            self.preview.setText("(couldn't load image)")
            self._image_size = (0, 0)
            return
        self._image_size = (img.width(), img.height())
        pix = QPixmap.fromImage(img).scaled(self.preview.width() or 300, self.preview.height(),
                                            Qt.AspectRatioMode.KeepAspectRatio,
                                            Qt.TransformationMode.SmoothTransformation)
        self.preview.setPixmap(pix)
        if self.custom_w.value() <= 1.0:
            self.custom_w.setValue(img.width())
            self.custom_h.setValue(img.height())

    def _on_fit_changed(self, _button, _checked) -> None:
        self._update_custom_enabled()

    def _update_custom_enabled(self) -> None:
        self._custom_box_widget.setEnabled(self._custom_radio.isChecked())

    def _on_width_changed(self, w: float) -> None:
        if self.link_btn.isChecked() and self._image_size[0]:
            ratio = self._image_size[1] / self._image_size[0]
            self.custom_h.blockSignals(True)
            self.custom_h.setValue(w * ratio)
            self.custom_h.blockSignals(False)

    def _on_height_changed(self, h: float) -> None:
        if self.link_btn.isChecked() and self._image_size[1]:
            ratio = self._image_size[0] / self._image_size[1]
            self.custom_w.blockSignals(True)
            self.custom_w.setValue(h * ratio)
            self.custom_w.blockSignals(False)

    def _selected_fit(self) -> str:
        for fit, btn in self._fit_buttons.items():
            if btn.isChecked():
                return fit
        return "width"

    def _accept(self) -> None:
        self.project.bg_image = BackgroundImage(
            visible=self.project.bg_image.visible,
            path=self.path_edit.text() or None,
            fit=self._selected_fit(),
            custom_w=self.custom_w.value(), custom_h=self.custom_h.value(),
            custom_x=self.custom_x.value(), custom_y=self.custom_y.value(),
            opacity=self.opacity.value() / 100.0,
            source="camera" if self.src_camera.isChecked() else "image",
            camera_id=self.camera_combo.currentData() or "")
        self.accept()


def _wrap(layout) -> QWidget:
    w = QWidget()
    w.setLayout(layout)
    layout.setContentsMargins(0, 0, 0, 0)
    return w
