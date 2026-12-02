"""Small vector icons drawn procedurally with QPainter (original artwork, no
external image assets). Used by the toolbar and panels for a less "placeholder
text button" look. Icons are simple monochrome outline glyphs, tinted by the
caller's stylesheet via `color`.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtGui import QColor

SIZE = 20


def _canvas(draw, color: str = "#e6e6e6", size: int = SIZE) -> QIcon:
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    qp = QPainter(pix)
    qp.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color))
    pen.setWidthF(1.6)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    qp.setPen(pen)
    qp.setBrush(Qt.BrushStyle.NoBrush)
    draw(qp, size)
    qp.end()
    return QIcon(pix)


def icon_select(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        path = QPainterPath(QPointF(s * 0.28, s * 0.18))
        path.lineTo(s * 0.28, s * 0.82)
        path.lineTo(s * 0.46, s * 0.64)
        path.lineTo(s * 0.60, s * 0.86)
        path.lineTo(s * 0.70, s * 0.80)
        path.lineTo(s * 0.55, s * 0.58)
        path.lineTo(s * 0.78, s * 0.52)
        path.closeSubpath()
        qp.setBrush(QColor(color))
        qp.drawPath(path)
    return _canvas(draw, color)


def icon_rectangle(color: str = "#e6e6e6") -> QIcon:
    return _canvas(lambda qp, s: qp.drawRoundedRect(QRectF(s * 0.18, s * 0.28, s * 0.64, s * 0.44), 2, 2), color)


def icon_ellipse(color: str = "#e6e6e6") -> QIcon:
    return _canvas(lambda qp, s: qp.drawEllipse(QRectF(s * 0.16, s * 0.2, s * 0.68, s * 0.6)), color)


def icon_triangle(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        qp.drawPolygon([QPointF(s * 0.5, s * 0.18), QPointF(s * 0.84, s * 0.8), QPointF(s * 0.16, s * 0.8)])
    return _canvas(draw, color)


def icon_shader_tile(color: str = "#e6e6e6") -> QIcon:
    """Generic placeholder badge for a Master Shader tile: real per-shader preview
    art isn't available (these are user-dropped .fs files), so every tile gets the
    same hexagon glyph and is told apart by its label instead."""
    def draw(qp: QPainter, s: int) -> None:
        path = QPainterPath()
        pts = [(0.5, 0.08), (0.9, 0.3), (0.9, 0.7), (0.5, 0.92), (0.1, 0.7), (0.1, 0.3)]
        path.moveTo(pts[0][0] * s, pts[0][1] * s)
        for x, y in pts[1:]:
            path.lineTo(x * s, y * s)
        path.closeSubpath()
        qp.drawPath(path)
        qp.drawEllipse(QRectF(s * 0.32, s * 0.32, s * 0.36, s * 0.36))
    return _canvas(draw, color)


def icon_grid(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        qp.drawRect(QRectF(s * 0.14, s * 0.2, s * 0.72, s * 0.6))
        for f in (1 / 3, 2 / 3):
            x = s * 0.14 + f * s * 0.72
            qp.drawLine(QPointF(x, s * 0.2), QPointF(x, s * 0.8))
        y = s * 0.5
        qp.drawLine(QPointF(s * 0.14, y), QPointF(s * 0.86, y))
    return _canvas(draw, color)


def icon_pen(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        qp.drawLine(QPointF(s * 0.22, s * 0.82), QPointF(s * 0.68, s * 0.22))
        qp.drawEllipse(QPointF(s * 0.22, s * 0.82), s * 0.045, s * 0.045)
        qp.drawEllipse(QPointF(s * 0.5, s * 0.5), s * 0.045, s * 0.045)
        qp.drawEllipse(QPointF(s * 0.68, s * 0.22), s * 0.045, s * 0.045)
    return _canvas(draw, color)


def icon_eye(open_: bool, color: str = "#b0b0b0") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        if open_:
            path = QPainterPath(QPointF(s * 0.12, s * 0.5))
            path.quadTo(QPointF(s * 0.5, s * 0.16), QPointF(s * 0.88, s * 0.5))
            path.quadTo(QPointF(s * 0.5, s * 0.84), QPointF(s * 0.12, s * 0.5))
            qp.drawPath(path)
            qp.drawEllipse(QPointF(s * 0.5, s * 0.5), s * 0.11, s * 0.11)
        else:
            qp.drawLine(QPointF(s * 0.14, s * 0.3), QPointF(s * 0.86, s * 0.7))
            path = QPainterPath(QPointF(s * 0.16, s * 0.56))
            path.quadTo(QPointF(s * 0.5, s * 0.82), QPointF(s * 0.84, s * 0.44))
            qp.drawPath(path)
    return _canvas(draw, color)


def icon_lock(locked: bool, color: str = "#b0b0b0") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        qp.drawRoundedRect(QRectF(s * 0.26, s * 0.46, s * 0.48, s * 0.38), 2, 2)
        # Shackle: upper half of an ellipse via drawArc (0deg = 3 o'clock, CCW, 1/16-deg units).
        # Locked: both legs land on the body's top edge. Unlocked: shifted left and
        # lifted, so the right leg floats clear of the body (classic "open" glyph).
        if locked:
            rect = QRectF(s * 0.33, s * 0.29, s * 0.34, s * 0.34)
        else:
            rect = QRectF(s * 0.18, s * 0.16, s * 0.34, s * 0.34)
        qp.drawArc(rect, 0, 180 * 16)
    return _canvas(draw, color)


def icon_plus(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        qp.drawLine(QPointF(s * 0.5, s * 0.2), QPointF(s * 0.5, s * 0.8))
        qp.drawLine(QPointF(s * 0.2, s * 0.5), QPointF(s * 0.8, s * 0.5))
    return _canvas(draw, color)


def icon_minus(color: str = "#e6e6e6") -> QIcon:
    return _canvas(lambda qp, s: qp.drawLine(QPointF(s * 0.2, s * 0.5), QPointF(s * 0.8, s * 0.5)), color)


def icon_play(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        qp.setBrush(QColor(color))
        qp.drawPolygon([QPointF(s * 0.26, s * 0.18), QPointF(s * 0.26, s * 0.82), QPointF(s * 0.82, s * 0.5)])
    return _canvas(draw, color)


def icon_pause(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        qp.setBrush(QColor(color))
        qp.drawRoundedRect(QRectF(s * 0.26, s * 0.2, s * 0.18, s * 0.6), 1, 1)
        qp.drawRoundedRect(QRectF(s * 0.56, s * 0.2, s * 0.18, s * 0.6), 1, 1)
    return _canvas(draw, color)


def icon_stop(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        qp.setBrush(QColor(color))
        qp.drawRoundedRect(QRectF(s * 0.26, s * 0.26, s * 0.48, s * 0.48), 2, 2)
    return _canvas(draw, color)


def icon_magnet(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        path = QPainterPath(QPointF(s * 0.28, s * 0.78))
        path.lineTo(s * 0.28, s * 0.4)
        path.arcTo(QRectF(s * 0.28, s * 0.14, s * 0.44, s * 0.52), 180, -180)
        path.lineTo(s * 0.72, s * 0.78)
        qp.drawPath(path)
        qp.drawLine(QPointF(s * 0.28, s * 0.62), QPointF(s * 0.42, s * 0.62))
        qp.drawLine(QPointF(s * 0.58, s * 0.62), QPointF(s * 0.72, s * 0.62))
    return _canvas(draw, color)


def icon_output(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        qp.drawRoundedRect(QRectF(s * 0.14, s * 0.24, s * 0.72, s * 0.44), 2, 2)
        qp.drawLine(QPointF(s * 0.38, s * 0.82), QPointF(s * 0.62, s * 0.82))
        qp.drawLine(QPointF(s * 0.5, s * 0.68), QPointF(s * 0.5, s * 0.82))
        qp.setBrush(QColor(color))
        qp.drawPolygon([QPointF(s * 0.42, s * 0.38), QPointF(s * 0.42, s * 0.54), QPointF(s * 0.58, s * 0.46)])
    return _canvas(draw, color)


# ---- effect-category glyphs (vmapper/ui/effects_panel.py category grid) --------------
def icon_cat_media(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        qp.drawRoundedRect(QRectF(s * 0.14, s * 0.26, s * 0.72, s * 0.48), 2, 2)
        qp.setBrush(QColor(color))
        qp.drawPolygon([QPointF(s * 0.42, s * 0.4), QPointF(s * 0.42, s * 0.6), QPointF(s * 0.62, s * 0.5)])
    return _canvas(draw, color)


def icon_cat_generative(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        def spark(cx, cy, r):
            path = QPainterPath(QPointF(cx, cy - r))
            path.lineTo(cx + r * 0.28, cy - r * 0.28)
            path.lineTo(cx + r, cy)
            path.lineTo(cx + r * 0.28, cy + r * 0.28)
            path.lineTo(cx, cy + r)
            path.lineTo(cx - r * 0.28, cy + r * 0.28)
            path.lineTo(cx - r, cy)
            path.lineTo(cx - r * 0.28, cy - r * 0.28)
            path.closeSubpath()
            qp.setBrush(QColor(color))
            qp.drawPath(path)
        spark(s * 0.5, s * 0.46, s * 0.3)
    return _canvas(draw, color)


def icon_cat_plain(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        qp.setBrush(QColor(color))
        qp.drawRoundedRect(QRectF(s * 0.22, s * 0.22, s * 0.56, s * 0.56), 3, 3)
    return _canvas(draw, color)


def icon_cat_fill(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        qp.setBrush(QColor(color))
        path = QPainterPath(QPointF(s * 0.2, s * 0.78))
        path.lineTo(s * 0.5, s * 0.22)
        path.lineTo(s * 0.8, s * 0.78)
        path.closeSubpath()
        qp.drawPath(path)
    return _canvas(draw, color)


def icon_cat_border(color: str = "#e6e6e6") -> QIcon:
    return _canvas(lambda qp, s: qp.drawRoundedRect(QRectF(s * 0.2, s * 0.2, s * 0.6, s * 0.6), 3, 3), color)


def icon_cat_line(color: str = "#e6e6e6") -> QIcon:
    return _canvas(lambda qp, s: qp.drawLine(QPointF(s * 0.2, s * 0.78), QPointF(s * 0.8, s * 0.22)), color)


def icon_cat_structure(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        qp.drawRect(QRectF(s * 0.2, s * 0.2, s * 0.6, s * 0.6))
        qp.drawLine(QPointF(s * 0.2, s * 0.5), QPointF(s * 0.8, s * 0.5))
        qp.drawLine(QPointF(s * 0.5, s * 0.2), QPointF(s * 0.5, s * 0.8))
    return _canvas(draw, color)


def icon_cat_snake(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        path = QPainterPath(QPointF(s * 0.16, s * 0.3))
        path.quadTo(QPointF(s * 0.32, s * 0.1), QPointF(s * 0.5, s * 0.3))
        path.quadTo(QPointF(s * 0.68, s * 0.5), QPointF(s * 0.84, s * 0.3))
        qp.drawPath(path)
        path2 = QPainterPath(QPointF(s * 0.16, s * 0.7))
        path2.quadTo(QPointF(s * 0.32, s * 0.5), QPointF(s * 0.5, s * 0.7))
        path2.quadTo(QPointF(s * 0.68, s * 0.9), QPointF(s * 0.84, s * 0.7))
        qp.drawPath(path2)
    return _canvas(draw, color)


def icon_cat_rotation(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        qp.drawEllipse(QRectF(s * 0.2, s * 0.2, s * 0.6, s * 0.6))
        qp.setBrush(QColor(color))
        qp.setPen(Qt.PenStyle.NoPen)
        qp.drawPolygon([QPointF(s * 0.8, s * 0.3), QPointF(s * 0.68, s * 0.22), QPointF(s * 0.68, s * 0.4)])
    return _canvas(draw, color)


CATEGORY_ICONS = {
    "media": icon_cat_media, "generative": icon_cat_generative, "plain": icon_cat_plain,
    "fill": icon_cat_fill, "border": icon_cat_border, "line": icon_cat_line,
    "structure": icon_cat_structure, "snake": icon_cat_snake, "rotation": icon_cat_rotation,
}


# ---- effect-variant glyphs (icon-grid picker in the Effects panel's detail view) -----
# One small original glyph per effect *variant* (not just per category), so the
# reworked detail picker reads like the reference app's icon tiles instead of
# text-only chips. Each is a distinct, hand-drawn shape -- no HeavyM artwork is
# referenced or traced, only the written description of what each effect does.

def icon_border_normal(color: str = "#e6e6e6") -> QIcon:
    return _canvas(lambda qp, s: qp.drawRect(QRectF(s * 0.22, s * 0.22, s * 0.56, s * 0.56)), color)


def icon_border_blinking(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        qp.drawRect(QRectF(s * 0.22, s * 0.22, s * 0.56, s * 0.56))
        qp.setPen(Qt.PenStyle.NoPen)
        qp.setBrush(QColor(color))
        qp.drawEllipse(QPointF(s * 0.5, s * 0.5), s * 0.1, s * 0.1)
    return _canvas(draw, color)


def icon_border_half(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        r = QRectF(s * 0.22, s * 0.22, s * 0.56, s * 0.56)
        qp.drawLine(r.topLeft(), r.topRight())
        qp.drawLine(r.topRight(), r.bottomRight())
    return _canvas(draw, color)


def icon_border_quarter(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        r = QRectF(s * 0.22, s * 0.22, s * 0.56, s * 0.56)
        qp.drawLine(r.topLeft(), r.topRight())
    return _canvas(draw, color)


def icon_line_normal(color: str = "#e6e6e6") -> QIcon:
    return _canvas(lambda qp, s: qp.drawLine(QPointF(s * 0.2, s * 0.78), QPointF(s * 0.8, s * 0.22)), color)


def icon_line_boomerang(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        path = QPainterPath(QPointF(s * 0.18, s * 0.78))
        path.lineTo(s * 0.55, s * 0.3)
        path.lineTo(s * 0.82, s * 0.6)
        qp.drawPath(path)
        qp.setBrush(QColor(color))
        qp.setPen(Qt.PenStyle.NoPen)
        qp.drawPolygon([QPointF(s * 0.82, s * 0.6), QPointF(s * 0.68, s * 0.56), QPointF(s * 0.74, s * 0.72)])
    return _canvas(draw, color)


def icon_line_yoyo(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        qp.drawLine(QPointF(s * 0.3, s * 0.2), QPointF(s * 0.3, s * 0.66))
        qp.drawEllipse(QPointF(s * 0.3, s * 0.78), s * 0.12, s * 0.12)
    return _canvas(draw, color)


def icon_color_normal(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        qp.setBrush(QColor(color))
        qp.drawRoundedRect(QRectF(s * 0.22, s * 0.22, s * 0.56, s * 0.56), 3, 3)
    return _canvas(draw, color)


def icon_color_gradient(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        r = QRectF(s * 0.22, s * 0.22, s * 0.56, s * 0.56)
        qp.drawRect(r)
        qp.setPen(Qt.PenStyle.NoPen)
        qp.setBrush(QColor(color))
        qp.drawPolygon([r.bottomLeft(), r.topRight(), r.bottomRight()])
    return _canvas(draw, color)


def icon_color_random(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        qp.drawRect(QRectF(s * 0.22, s * 0.22, s * 0.56, s * 0.56))
        qp.setPen(Qt.PenStyle.NoPen)
        qp.setBrush(QColor(color))
        for px, py in ((0.34, 0.36), (0.58, 0.3), (0.42, 0.58), (0.66, 0.62)):
            qp.drawEllipse(QPointF(s * px, s * py), s * 0.05, s * 0.05)
    return _canvas(draw, color)


def icon_fill_inside(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        qp.drawRect(QRectF(s * 0.2, s * 0.2, s * 0.6, s * 0.6))
        qp.setPen(Qt.PenStyle.NoPen)
        qp.setBrush(QColor(color))
        qp.drawRect(QRectF(s * 0.2, s * 0.5, s * 0.6, s * 0.3))
    return _canvas(draw, color)


def icon_fill_outside(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        qp.drawRect(QRectF(s * 0.2, s * 0.2, s * 0.6, s * 0.6))
        qp.setPen(Qt.PenStyle.NoPen)
        qp.setBrush(QColor(color))
        qp.drawRect(QRectF(s * 0.2, s * 0.2, s * 0.6, s * 0.14))
        qp.drawRect(QRectF(s * 0.2, s * 0.66, s * 0.6, s * 0.14))
    return _canvas(draw, color)


def icon_fill_corner(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        qp.drawRect(QRectF(s * 0.2, s * 0.2, s * 0.6, s * 0.6))
        qp.setPen(Qt.PenStyle.NoPen)
        qp.setBrush(QColor(color))
        qp.drawPolygon([QPointF(s * 0.2, s * 0.2), QPointF(s * 0.5, s * 0.2), QPointF(s * 0.2, s * 0.5)])
    return _canvas(draw, color)


def icon_fill_swipe_solo(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        qp.drawRect(QRectF(s * 0.2, s * 0.2, s * 0.6, s * 0.6))
        qp.setPen(Qt.PenStyle.NoPen)
        qp.setBrush(QColor(color))
        qp.drawPolygon([QPointF(s * 0.38, s * 0.2), QPointF(s * 0.5, s * 0.2),
                       QPointF(s * 0.62, s * 0.8), QPointF(s * 0.5, s * 0.8)])
    return _canvas(draw, color)


def icon_fill_swipe_global(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        qp.drawRect(QRectF(s * 0.2, s * 0.2, s * 0.6, s * 0.6))
        qp.setPen(Qt.PenStyle.NoPen)
        qp.setBrush(QColor(color))
        qp.drawPolygon([QPointF(s * 0.26, s * 0.2), QPointF(s * 0.38, s * 0.2),
                       QPointF(s * 0.5, s * 0.8), QPointF(s * 0.38, s * 0.8)])
        qp.drawPolygon([QPointF(s * 0.56, s * 0.2), QPointF(s * 0.68, s * 0.2),
                       QPointF(s * 0.8, s * 0.8), QPointF(s * 0.68, s * 0.8)])
    return _canvas(draw, color)


def icon_fill_stairs(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        qp.drawRect(QRectF(s * 0.2, s * 0.2, s * 0.6, s * 0.6))
        path = QPainterPath(QPointF(s * 0.2, s * 0.8))
        path.lineTo(s * 0.2, s * 0.6)
        path.lineTo(s * 0.4, s * 0.6)
        path.lineTo(s * 0.4, s * 0.4)
        path.lineTo(s * 0.6, s * 0.4)
        path.lineTo(s * 0.6, s * 0.2)
        qp.drawPath(path)
    return _canvas(draw, color)


def icon_fill_hypnotic(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        for r in (0.3, 0.2, 0.1):
            qp.drawEllipse(QPointF(s * 0.5, s * 0.5), s * r, s * r)
    return _canvas(draw, color)


def icon_fill_double_stripes(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        qp.drawRect(QRectF(s * 0.2, s * 0.2, s * 0.6, s * 0.6))
        for f in (0.32, 0.48):
            qp.drawLine(QPointF(s * 0.2, s * f), QPointF(s * 0.8, s * f))
        for f in (0.6, 0.72):
            qp.drawLine(QPointF(s * (0.2 + f - 0.4), s * 0.2), QPointF(s * (0.8 - (0.76 - f)), s * 0.8))
    return _canvas(draw, color)


def icon_fill_mosaic(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        qp.setPen(Qt.PenStyle.NoPen)
        qp.setBrush(QColor(color))
        for r in range(3):
            for c in range(3):
                if (r + c) % 2 == 0:
                    qp.drawRect(QRectF(s * (0.2 + c * 0.2), s * (0.2 + r * 0.2), s * 0.18, s * 0.18))
    return _canvas(draw, color)


def icon_fill_stripes(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        qp.drawRect(QRectF(s * 0.2, s * 0.2, s * 0.6, s * 0.6))
        for f in (0.35, 0.5, 0.65):
            qp.drawLine(QPointF(s * 0.2, s * f), QPointF(s * 0.8, s * f))
    return _canvas(draw, color)


def icon_struct_radialglow(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        for r in (0.1, 0.22, 0.34):
            qp.drawEllipse(QPointF(s * 0.5, s * 0.5), s * r, s * r)
    return _canvas(draw, color)


def icon_struct_strokes(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        for m in (0.1, 0.22, 0.34):
            qp.drawRect(QRectF(s * (0.5 - m), s * (0.5 - m), s * 2 * m, s * 2 * m))
    return _canvas(draw, color)


def icon_struct_wireframe(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        r = QRectF(s * 0.2, s * 0.2, s * 0.6, s * 0.6)
        qp.drawRect(r)
        qp.drawLine(r.topLeft(), r.bottomRight())
        qp.drawLine(r.topRight(), r.bottomLeft())
    return _canvas(draw, color)


def icon_struct_roundtrip(color: str = "#e6e6e6") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        qp.drawEllipse(QRectF(s * 0.22, s * 0.22, s * 0.56, s * 0.56))
        qp.setBrush(QColor(color))
        qp.setPen(Qt.PenStyle.NoPen)
        qp.drawPolygon([QPointF(s * 0.5, s * 0.22), QPointF(s * 0.4, s * 0.32), QPointF(s * 0.58, s * 0.32)])
        qp.drawPolygon([QPointF(s * 0.5, s * 0.78), QPointF(s * 0.4, s * 0.68), QPointF(s * 0.58, s * 0.68)])
    return _canvas(draw, color)


def icon_snake_normal(color: str = "#e6e6e6") -> QIcon:
    return icon_cat_snake(color)


def icon_rotation_normal(color: str = "#e6e6e6") -> QIcon:
    return icon_cat_rotation(color)


def icon_media_normal(color: str = "#e6e6e6") -> QIcon:
    return icon_cat_media(color)


EFFECT_ICONS = {
    "border.normal": icon_border_normal, "border.blinking": icon_border_blinking,
    "border.half": icon_border_half, "border.quarter": icon_border_quarter,
    "line.normal": icon_line_normal, "line.boomerang": icon_line_boomerang, "line.yoyo": icon_line_yoyo,
    "plain.normal": icon_color_normal, "plain.gradient": icon_color_gradient,
    "plain.random": icon_color_random,
    "fill.inside": icon_fill_inside, "fill.outside": icon_fill_outside, "fill.corner": icon_fill_corner,
    "fill.swipe_solo": icon_fill_swipe_solo, "fill.swipe_global": icon_fill_swipe_global,
    "fill.stairs": icon_fill_stairs, "fill.hypnotic": icon_fill_hypnotic,
    "fill.double_stripes": icon_fill_double_stripes, "fill.mosaic": icon_fill_mosaic,
    "fill.stripes": icon_fill_stripes,
    "struct.radialglow": icon_struct_radialglow, "struct.strokes": icon_struct_strokes,
    "struct.wireframe": icon_struct_wireframe, "struct.roundtrip": icon_struct_roundtrip,
    "snake.normal": icon_snake_normal, "rotation.normal": icon_rotation_normal,
    "media.texture": icon_media_normal,
}


def effect_icon(effect_id: str, category: str, color: str = "#e6e6e6") -> QIcon:
    """Icon for one effect-variant tile; falls back to the category glyph for
    effects with no dedicated icon yet (e.g. dynamically-discovered ISF generative
    shaders, which have no fixed id to key an icon on)."""
    fn = EFFECT_ICONS.get(effect_id) or CATEGORY_ICONS.get(category, icon_cat_plain)
    return fn(color)


# ---------------------------------------------------------------- scene rectangle (green toolbar)
def icon_scene_size(color: str = "#39ff14") -> QIcon:
    """Rectangle with a dimension arrow under it (scene size in cm)."""
    def draw(qp: QPainter, s: int) -> None:
        qp.drawRect(QRectF(s * 0.18, s * 0.16, s * 0.64, s * 0.44))
        y = s * 0.8
        qp.drawLine(QPointF(s * 0.18, y), QPointF(s * 0.82, y))
        for x, d in ((s * 0.18, 1), (s * 0.82, -1)):
            qp.drawLine(QPointF(x, y), QPointF(x + d * s * 0.1, y - s * 0.07))
            qp.drawLine(QPointF(x, y), QPointF(x + d * s * 0.1, y + s * 0.07))
    return _canvas(draw, color)


def icon_scene_show(color: str = "#39ff14") -> QIcon:
    """Dashed rectangle with corner handles (show / hide the scene rectangle)."""
    def draw(qp: QPainter, s: int) -> None:
        pen = qp.pen()
        pen.setStyle(Qt.PenStyle.DashLine)
        qp.setPen(pen)
        qp.drawRect(QRectF(s * 0.22, s * 0.26, s * 0.56, s * 0.48))
        qp.setPen(Qt.PenStyle.NoPen)
        qp.setBrush(QColor(color))
        for x, y in ((0.22, 0.26), (0.78, 0.26), (0.78, 0.74), (0.22, 0.74)):
            qp.drawRect(QRectF(s * x - 2, s * y - 2, 4, 4))
    return _canvas(draw, color)


def _magnifier(qp: QPainter, s: int) -> None:
    qp.drawEllipse(QRectF(s * 0.16, s * 0.16, s * 0.5, s * 0.5))
    qp.drawLine(QPointF(s * 0.6, s * 0.6), QPointF(s * 0.84, s * 0.84))


def icon_zoom_in(color: str = "#39ff14") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        _magnifier(qp, s)
        qp.drawLine(QPointF(s * 0.29, s * 0.41), QPointF(s * 0.53, s * 0.41))
        qp.drawLine(QPointF(s * 0.41, s * 0.29), QPointF(s * 0.41, s * 0.53))
    return _canvas(draw, color)


def icon_zoom_out(color: str = "#39ff14") -> QIcon:
    def draw(qp: QPainter, s: int) -> None:
        _magnifier(qp, s)
        qp.drawLine(QPointF(s * 0.29, s * 0.41), QPointF(s * 0.53, s * 0.41))
    return _canvas(draw, color)


def icon_zoom_fit(color: str = "#39ff14") -> QIcon:
    """Four corner brackets around a small rectangle (fit the scene in view)."""
    def draw(qp: QPainter, s: int) -> None:
        a, b, l = s * 0.14, s * 0.86, s * 0.2
        for x, y, dx, dy in ((a, a, 1, 1), (b, a, -1, 1), (b, b, -1, -1), (a, b, 1, -1)):
            qp.drawLine(QPointF(x, y), QPointF(x + dx * l, y))
            qp.drawLine(QPointF(x, y), QPointF(x, y + dy * l))
        qp.drawRect(QRectF(s * 0.34, s * 0.38, s * 0.32, s * 0.24))
    return _canvas(draw, color)


def icon_center(color: str = "#39ff14") -> QIcon:
    """Crosshair target (centre the scene in the panel)."""
    def draw(qp: QPainter, s: int) -> None:
        qp.drawEllipse(QRectF(s * 0.26, s * 0.26, s * 0.48, s * 0.48))
        qp.drawLine(QPointF(s * 0.5, s * 0.1), QPointF(s * 0.5, s * 0.34))
        qp.drawLine(QPointF(s * 0.5, s * 0.66), QPointF(s * 0.5, s * 0.9))
        qp.drawLine(QPointF(s * 0.1, s * 0.5), QPointF(s * 0.34, s * 0.5))
        qp.drawLine(QPointF(s * 0.66, s * 0.5), QPointF(s * 0.9, s * 0.5))
        qp.setBrush(QColor(color))
        qp.drawEllipse(QPointF(s * 0.5, s * 0.5), 1.5, 1.5)
    return _canvas(draw, color)


def icon_scene_reset(color: str = "#39ff14") -> QIcon:
    """A skewed quad snapping back to a rectangle (undo the scene deformation)."""
    def draw(qp: QPainter, s: int) -> None:
        pen = qp.pen()
        pen.setStyle(Qt.PenStyle.DotLine)
        qp.setPen(pen)
        qp.drawPolygon([QPointF(s * 0.12, s * 0.22), QPointF(s * 0.7, s * 0.12),
                        QPointF(s * 0.62, s * 0.62), QPointF(s * 0.2, s * 0.52)])
        pen.setStyle(Qt.PenStyle.SolidLine)
        qp.setPen(pen)
        qp.drawRect(QRectF(s * 0.34, s * 0.4, s * 0.52, s * 0.44))
    return _canvas(draw, color)


def icon_scene_clip(color: str = "#39ff14") -> QIcon:
    """Rectangle with hatching all around it (the output shows only the inside)."""
    def draw(qp: QPainter, s: int) -> None:
        thin = QPen(QColor(color))
        thin.setWidthF(1.0)
        qp.setPen(thin)
        for i in range(-4, 6):
            x = s * 0.2 * i
            qp.drawLine(QPointF(x, s), QPointF(x + s, 0))
        qp.setPen(Qt.PenStyle.NoPen)
        qp.setBrush(QColor("#141414"))
        qp.drawRect(QRectF(s * 0.26, s * 0.3, s * 0.48, s * 0.4))
        pen = QPen(QColor(color))
        pen.setWidthF(1.6)
        qp.setPen(pen)
        qp.setBrush(Qt.BrushStyle.NoBrush)
        qp.drawRect(QRectF(s * 0.26, s * 0.3, s * 0.48, s * 0.4))
    return _canvas(draw, color)


# ---------------------------------------------------------------- object tools (top bar, right)
def icon_detect(color: str = "#39c0ff") -> QIcon:
    """A picture frame with two outlined objects found inside it, and a spark."""
    def draw(qp: QPainter, s: int) -> None:
        pen = qp.pen()
        pen.setStyle(Qt.PenStyle.DotLine)
        qp.setPen(pen)
        qp.drawRect(QRectF(s * 0.08, s * 0.2, s * 0.72, s * 0.7))
        pen.setStyle(Qt.PenStyle.SolidLine)
        qp.setPen(pen)
        qp.drawRect(QRectF(s * 0.18, s * 0.46, s * 0.24, s * 0.34))
        qp.drawPolygon([QPointF(s * 0.5, s * 0.8), QPointF(s * 0.7, s * 0.8), QPointF(s * 0.6, s * 0.52)])
        for a, b in (((0.82, 0.04), (0.82, 0.3)), ((0.69, 0.17), (0.95, 0.17))):
            qp.drawLine(QPointF(s * a[0], s * a[1]), QPointF(s * b[0], s * b[1]))
    return _canvas(draw, color)


def icon_merge(color: str = "#39c0ff") -> QIcon:
    """Two overlapping squares becoming one outline."""
    def draw(qp: QPainter, s: int) -> None:
        path = QPainterPath()
        path.addRect(QRectF(s * 0.12, s * 0.14, s * 0.46, s * 0.46))
        other = QPainterPath()
        other.addRect(QRectF(s * 0.42, s * 0.4, s * 0.46, s * 0.46))
        qp.setBrush(QColor(color).darker(260))
        qp.drawPath(path.united(other))
    return _canvas(draw, color)


def icon_split(color: str = "#39c0ff") -> QIcon:
    """A square cut in two by a diagonal line."""
    def draw(qp: QPainter, s: int) -> None:
        qp.drawPolygon([QPointF(s * 0.1, s * 0.2), QPointF(s * 0.5, s * 0.2), QPointF(s * 0.34, s * 0.8),
                        QPointF(s * 0.1, s * 0.8)])
        qp.drawPolygon([QPointF(s * 0.62, s * 0.2), QPointF(s * 0.9, s * 0.2), QPointF(s * 0.9, s * 0.8),
                        QPointF(s * 0.46, s * 0.8)])
        pen = qp.pen()
        pen.setStyle(Qt.PenStyle.DashLine)
        pen.setWidthF(1.0)
        qp.setPen(pen)
        qp.drawLine(QPointF(s * 0.6, s * 0.04), QPointF(s * 0.36, s * 0.96))
    return _canvas(draw, color)
