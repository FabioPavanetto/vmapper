"""Top bar > Detect objects: find the main surfaces in the background picture (image
file or a frozen camera frame), as framed by the scene rectangle, and turn each one
into its own shape -- ready to be filled with effects.

The picture is analysed in the rectangle's own undistorted space (exactly what is
seen inside it), so the polygons land on the canvas through the rectangle's
deformation too.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QLabel, QPushButton, QSlider, QSpinBox, QVBoxLayout,
                               QWidget)

from vmapper.core import vision
from vmapper.core.geometry import background_image_rect, quad_local_size, quad_mapper

PREVIEW_MAX = 640


def framed_picture(picture: QImage, project, max_side: int = 900) -> QImage:
    """What the scene rectangle shows of the background, in its undistorted space."""
    bg = project.bg_image
    rect = project.scene_rect.ensure(project.canvas)
    lw, lh = quad_local_size(rect.corners, project.canvas)
    k = min(1.0, max_side / max(lw, lh))
    out = QImage(max(1, round(lw * k)), max(1, round(lh * k)), QImage.Format.Format_RGB32)
    out.fill(QColor("black"))
    x, y, w, h = background_image_rect((lw, lh), (picture.width(), picture.height()), bg.fit,
                                       (bg.custom_x, bg.custom_y, bg.custom_w, bg.custom_h))
    qp = QPainter(out)
    qp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    qp.scale(out.width() / lw, out.height() / lh)
    qp.drawImage(QRectF(x, y, w, h), picture)
    qp.end()
    return out


def to_canvas(polygons, project) -> list[list[tuple[float, float]]]:
    """Unit-space polygons of the framed picture -> canvas points through the rectangle."""
    f = quad_mapper(project.scene_rect.ensure(project.canvas).corners)
    return [[f(u, v) for u, v in poly] for poly in polygons]


class DetectObjectsDialog(QDialog):
    def __init__(self, project, grab_picture, parent: QWidget | None = None) -> None:
        """`grab_picture()` returns the current background QImage (re-called by
        "Capture again", e.g. for a new camera frame)."""
        super().__init__(parent)
        self.setWindowTitle("Detect objects")
        self.project = project
        self._grab = grab_picture
        self._picture: QImage | None = None
        self._rgb = None
        self.polygons: list[list[tuple[float, float]]] = []     # unit space of the framed picture
        self.colors: list[tuple[float, float, float]] = []      # dominant colour of each

        root = QHBoxLayout(self)
        self.preview = QLabel()
        self.preview.setMinimumSize(420, 280)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setStyleSheet("background: #0e0e0e; border: 1px solid #333;")
        root.addWidget(self.preview, 1)

        side = QVBoxLayout()
        form = QFormLayout()
        self.method = QComboBox()
        for m in vision.METHODS:
            self.method.addItem(vision.METHOD_LABELS[m], m)
        form.addRow("Method", self.method)
        self.sensitivity = self._slider(50)
        form.addRow("Sensitivity", self.sensitivity)
        self.min_size = self._slider(8, 1, 100)          # 0.05 % steps -> 0.4 %
        form.addRow("Smallest object", self.min_size)
        self.simplify = self._slider(50)
        form.addRow("Simplify outline", self.simplify)
        self.max_objects = QSpinBox()
        self.max_objects.setRange(1, 200)
        self.max_objects.setValue(40)
        form.addRow("Max objects", self.max_objects)
        self.ignore_border = QCheckBox("Ignore regions touching the frame edge")
        self.ignore_border.setChecked(True)
        form.addRow("", self.ignore_border)
        self.invert = QCheckBox("Dark objects on a light background")
        form.addRow("", self.invert)
        self.auto_color = QCheckBox("Fill each object with its dominant colour")
        self.auto_color.setToolTip("Plain colour = the predominant colour of that area of the picture")
        self.auto_color.setChecked(True)
        form.addRow("", self.auto_color)
        side.addLayout(form)
        again = QPushButton("Capture again")
        again.setToolTip("Grab the background again (a new camera frame)")
        again.clicked.connect(self.capture)
        side.addWidget(again)
        self.count = QLabel()
        side.addWidget(self.count)
        side.addStretch(1)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        side.addWidget(self.buttons)
        root.addLayout(side)

        for w in (self.sensitivity, self.min_size, self.simplify):
            w.valueChanged.connect(self.run)
        self.max_objects.valueChanged.connect(self.run)
        self.method.currentIndexChanged.connect(self._method_changed)
        self.ignore_border.toggled.connect(self.run)
        self.invert.toggled.connect(self.run)
        self.auto_color.toggled.connect(self._draw)
        self._method_changed()
        self.capture()

    @staticmethod
    def _slider(value: int, lo: int = 0, hi: int = 100) -> QSlider:
        s = QSlider(Qt.Orientation.Horizontal)
        s.setRange(lo, hi)
        s.setValue(value)
        s.setMinimumWidth(180)
        return s

    def _method_changed(self) -> None:
        self.invert.setEnabled(self.method.currentData() == "brightness")
        self.run()

    def settings(self) -> vision.DetectSettings:
        return vision.DetectSettings(method=self.method.currentData(),
                                     sensitivity=self.sensitivity.value() / 100.0,
                                     min_area=self.min_size.value() * 0.0005,
                                     simplify=self.simplify.value() / 100.0,
                                     max_objects=self.max_objects.value(),
                                     ignore_border=self.ignore_border.isChecked(),
                                     invert=self.invert.isChecked())

    def capture(self) -> None:
        pic = self._grab()
        if pic is None or pic.isNull():
            self._picture, self._rgb = None, None
            self.preview.setText("No background picture.")
            self.run()
            return
        self._picture = framed_picture(pic, self.project)
        self._rgb = vision.qimage_to_rgb(self._picture)
        self.run()

    def run(self) -> None:
        if self._rgb is None:
            self.polygons = []
        else:
            self.polygons = vision.detect_regions(self._rgb, self.settings())
        self.colors = [vision.dominant_color(self._rgb, p) for p in self.polygons] if self._rgb is not None else []
        n = len(self.polygons)
        self.count.setText(f"{n} object(s) found")
        ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText(f"Create {n} object(s)")
        ok.setEnabled(n > 0)
        self._draw()

    def _draw(self) -> None:
        if self._picture is None:
            return
        pix = QPixmap.fromImage(self._picture).scaled(
            min(PREVIEW_MAX, max(self.preview.width(), 420)), min(PREVIEW_MAX, max(self.preview.height(), 280)),
            Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        qp = QPainter(pix)
        qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = pix.width(), pix.height()
        for i, poly in enumerate(self.polygons):
            color = QColor.fromHsv((i * 47) % 360, 220, 255)
            if self.auto_color.isChecked() and i < len(self.colors):
                fill = QColor.fromRgbF(*self.colors[i], 1.0)    # what the object will be filled with
            else:
                fill = QColor(color)
                fill.setAlpha(70)
            qp.setPen(QPen(color, 2))
            qp.setBrush(fill)
            qp.drawPolygon(QPolygonF([QPointF(u * w, v * h) for u, v in poly]))
        qp.end()
        self.preview.setPixmap(pix)

    def canvas_polygons(self) -> list[list[tuple[float, float]]]:
        return to_canvas(self.polygons, self.project)

    def object_colors(self) -> list[tuple[float, float, float]] | None:
        """Colours for the new objects, or None when auto colour is off."""
        return list(self.colors) if self.auto_color.isChecked() else None
