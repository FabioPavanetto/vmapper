"""Full-screen projector output window.

Renders the live show (displayed sequence + transition) via SceneView on a chosen
screen. The canvas aspect is letterboxed inside the output; Esc closes it.
Press W to toggle warp-handle editing: drag grid points to deform the output,
matching the reference app's warping handles. Handles are in output space
(0..1, y down) with no letterbox, since the warp destination *is* the screen.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainter, QPalette, QPen, QScreen
from PySide6.QtWidgets import QVBoxLayout, QWidget

from vmapper.core.geometry import Point
from vmapper.core.model import Project
from vmapper.render.scene_view import SceneView

HANDLE_PX = 7.0
HIT_PX = 14.0


class WarpOverlay(QWidget):
    """Transparent layer over the output scene; shows/drags the warp grid handles."""

    def __init__(self, ctl, parent: QWidget) -> None:
        super().__init__(parent)
        self.ctl = ctl
        self.edit_mode = False
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)
        self._drag: tuple[int, int] | None = None   # (row, col) being dragged

    def set_edit_mode(self, on: bool) -> None:
        self.edit_mode = on
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, not on)
        self.update()

    def _to_widget(self, p: Point) -> QPointF:
        return QPointF(p[0] * self.width(), p[1] * self.height())

    def _to_output(self, pos: QPointF) -> Point:
        w, h = max(self.width(), 1), max(self.height(), 1)
        x = min(1.0, max(0.0, pos.x() / w))
        y = min(1.0, max(0.0, pos.y() / h))
        return (x, y)

    def paintEvent(self, _event) -> None:
        if not self.edit_mode:
            return
        warp = self.ctl.project.warp
        qp = QPainter(self)
        qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor("#ffb000"))
        pen.setWidthF(1.5)
        qp.setPen(pen)
        # grid lines between neighbouring handles
        for r in range(warp.rows + 1):
            pts = [self._to_widget(warp.dest(r, c)) for c in range(warp.cols + 1)]
            for a, b in zip(pts, pts[1:]):
                qp.drawLine(a, b)
        for c in range(warp.cols + 1):
            pts = [self._to_widget(warp.dest(r, c)) for r in range(warp.rows + 1)]
            for a, b in zip(pts, pts[1:]):
                qp.drawLine(a, b)
        qp.setPen(Qt.PenStyle.NoPen)
        for r in range(warp.rows + 1):
            for c in range(warp.cols + 1):
                corner = (r, c) in ((0, 0), (0, warp.cols), (warp.rows, 0), (warp.rows, warp.cols))
                qp.setBrush(QColor("#ffffff") if corner else QColor("#ffb000"))
                qp.drawEllipse(self._to_widget(warp.dest(r, c)), HANDLE_PX, HANDLE_PX)

    def mousePressEvent(self, e: QMouseEvent) -> None:
        if not self.edit_mode:
            return
        warp = self.ctl.project.warp
        pos = e.position()
        tol = HIT_PX
        for r in range(warp.rows + 1):
            for c in range(warp.cols + 1):
                wp = self._to_widget(warp.dest(r, c))
                if (wp - pos).manhattanLength() <= tol * 2 and \
                        ((wp.x() - pos.x()) ** 2 + (wp.y() - pos.y()) ** 2) ** 0.5 <= tol:
                    self.ctl.begin_coalesced()
                    self._drag = (r, c)
                    return

    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if self._drag is None:
            return
        x, y = self._to_output(e.position())
        r, c = self._drag
        self.ctl.project.warp.set_dest(r, c, x, y)
        self.update()

    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:
        if self._drag is not None:
            self.ctl.end_coalesced()
        self._drag = None


class DisplayOverlay(QWidget):
    """Always-on output overlay (independent of warp-edit mode): test card, shape
    geometry outlines, and a selection highlight, each toggled from Output > Overlay
    or the Output Setup dialog. Geometry is drawn in the plain letterboxed canvas
    space (like the editor), not warped through `project.warp` -- it lines up with
    the rendered scene at the identity warp and will drift from it under a heavy
    warp, which is an acceptable approximation for a debug overlay."""

    def __init__(self, ctl, parent: QWidget) -> None:
        super().__init__(parent)
        self.ctl = ctl
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def _rect(self) -> QRectF:
        cw, ch = self.ctl.project.canvas
        aspect = cw / max(ch, 1)
        w, h = self.width(), self.height()
        if w / max(h, 1) > aspect:
            vh, vw = h, h * aspect
        else:
            vw, vh = w, w / aspect
        return QRectF((w - vw) / 2, (h - vh) / 2, vw, vh)

    def to_widget(self, p: Point) -> QPointF:
        r = self._rect()
        return QPointF(r.x() + p[0] * r.width(), r.y() + p[1] * r.height())

    def paintEvent(self, _event) -> None:
        proj = self.ctl.project
        qp = QPainter(self)
        qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        if proj.show_test_card:
            self._paint_test_card(qp)
        if proj.output_show_geometry:
            self._paint_geometry(qp)

    def _paint_geometry(self, qp: QPainter) -> None:
        sel = self.ctl.selection
        for group in self.ctl.sequence.groups:
            for sid in group.shape_ids:
                shape = self.ctl.map.shapes.get(sid)
                if shape is None:
                    continue
                highlighted = self.ctl.project.output_show_selection_highlight and sid in sel
                pen = QPen(QColor("#ffb000") if highlighted else QColor("#ffffff"))
                pen.setWidthF(2.0 if highlighted else 1.0)
                qp.setPen(pen)
                qp.setBrush(Qt.BrushStyle.NoBrush)
                qp.drawPolygon([self.to_widget(p) for p in shape.points])

    def _paint_test_card(self, qp: QPainter) -> None:
        r = self._rect()
        qp.save()
        qp.setClipRect(r)
        bars = [QColor(c) for c in ("#ffffff", "#ffff00", "#00ffff", "#00ff00",
                                    "#ff00ff", "#ff0000", "#0000ff", "#000000")]
        bw = r.width() / len(bars)
        for i, c in enumerate(bars):
            qp.fillRect(QRectF(r.x() + i * bw, r.y(), bw, r.height() * 0.7), c)
        qp.fillRect(QRectF(r.x(), r.y() + r.height() * 0.7, r.width(), r.height() * 0.3), QColor("#1a1a1a"))
        qp.setPen(QPen(QColor("#ffffff"), 2))
        qp.setBrush(Qt.BrushStyle.NoBrush)
        qp.drawRect(r)
        qp.drawLine(r.topLeft(), r.bottomRight())
        qp.drawLine(r.topRight(), r.bottomLeft())
        cx, cy = r.center().x(), r.center().y()
        qp.drawLine(QPointF(cx - 24, cy), QPointF(cx + 24, cy))
        qp.drawLine(QPointF(cx, cy - 24), QPointF(cx, cy + 24))
        cw, ch = self.ctl.project.canvas
        qp.setPen(QPen(QColor("#ffffff")))
        qp.drawText(r.adjusted(10, 0, -10, -10), int(Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter),
                   f"TEST CARD \u2014 {int(cw)}\u00d7{int(ch)}")
        qp.restore()


class OutputWindow(QWidget):
    def __init__(self, project: Project, show=None, screen: QScreen | None = None, ctl=None) -> None:
        super().__init__()
        self.on_closed = None   # optional callback invoked from closeEvent, any close path
        self.setWindowTitle("VMapper Output")
        self.setWindowFlag(Qt.WindowType.Window, True)
        pal = self.palette()
        pal.setColor(QPalette.ColorRole.Window, QColor(0, 0, 0))
        self.setPalette(pal)
        self.setAutoFillBackground(True)

        self.ctl = ctl
        self.scene = SceneView(project, animate=True, show=show, warp=True, clip_to_scene=True, parent=self)
        self.overlay = WarpOverlay(ctl, self) if ctl is not None else None
        self.display_overlay = DisplayOverlay(ctl, self) if ctl is not None else None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.scene)
        if self.overlay is not None:
            self.overlay.setParent(self)
        if self.display_overlay is not None:
            self.display_overlay.setParent(self)
            ctl.shapesChanged.connect(self.display_overlay.update)
            ctl.selectionChanged.connect(self.display_overlay.update)

        if screen is not None:
            self.setScreen(screen)
            self.setGeometry(screen.geometry())
        self.apply_cursor_visibility()

    def apply_cursor_visibility(self) -> None:
        """Hide the system cursor over the output by default (a projector output
        showing the OS pointer looks broken); "Show cursor in output" re-enables it."""
        show_cursor = self.ctl is not None and self.ctl.project.output_show_cursor
        cursor = Qt.CursorShape.ArrowCursor if show_cursor else Qt.CursorShape.BlankCursor
        for w in (self, self.scene, self.overlay, self.display_overlay):
            if w is not None:
                w.setCursor(cursor)

    def resizeEvent(self, _e) -> None:
        if self.overlay is not None:
            self.overlay.setGeometry(self.rect())
        if self.display_overlay is not None:
            self.display_overlay.setGeometry(self.rect())

    def show_fullscreen(self) -> None:
        self.showFullScreen()
        if self.overlay is not None:
            self.overlay.setGeometry(self.rect())
        if self.display_overlay is not None:
            self.display_overlay.setGeometry(self.rect())

    def show_windowed(self, size: tuple[int, int] = (960, 540)) -> None:
        """Output > Windowed: same live render, in a normal resizable window instead
        of taking over a whole screen -- handy for setup without losing the editor."""
        self.resize(*size)
        self.showNormal()
        if self.overlay is not None:
            self.overlay.setGeometry(self.rect())
        if self.display_overlay is not None:
            self.display_overlay.setGeometry(self.rect())

    def set_warp_edit_mode(self, on: bool) -> None:
        if self.overlay is not None:
            self.overlay.set_edit_mode(on)

    def keyPressEvent(self, e: QKeyEvent) -> None:
        if e.key() == Qt.Key.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(e)

    def closeEvent(self, e) -> None:
        if self.on_closed is not None:
            self.on_closed()
        super().closeEvent(e)
