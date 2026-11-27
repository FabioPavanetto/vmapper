"""Render one effect to a QImage through the real QRhi pipeline (needs a GUI session)."""
from __future__ import annotations

import time

from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from vmapper.render.shader_loader import Effect
from vmapper.render.surface_view import SurfaceView


def render_effect(effect: Effect, values: dict | None = None, size: tuple[int, int] = (256, 256),
                  t: float = 0.0, points=None, center=None, rotation=(0.0, 0.0, 0.0)) -> QImage:
    app = QApplication.instance()
    if app is None:
        raise RuntimeError("QApplication required")
    view = SurfaceView(effect, values, animate=False, fixed_time=t, points=points,
                       center=center, rotation=rotation)
    view.resize(*size)
    view.show()
    end = time.time() + 0.5
    while time.time() < end:
        app.processEvents()
    img = view.grabFramebuffer()
    view.close()
    view.deleteLater()
    app.processEvents()
    if img.isNull():
        raise RuntimeError("framebuffer grab failed")
    return img.convertToFormat(QImage.Format.Format_RGBA8888)
