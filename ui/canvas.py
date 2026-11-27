"""Mapping editor canvas: rendered scene + interactive overlay for shapes/points.

The scene is drawn by SceneView (QRhi). A transparent QWidget on top paints
outlines, vertices and selection, and handles the mouse for the shape tools.
Canvas coordinates are 0..1 (y down); the view keeps the project aspect ratio
letterboxed inside the widget.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import QWidget

from vmapper.core.geometry import Point, background_image_rect, centroid, nearest_point, point_in_polygon
from vmapper.render.scene_view import SceneView
from vmapper.ui.controller import SceneController

HANDLE_PX = 6.0
HIT_PX = 10.0


TANGENT_KEYS = {Qt.Key.Key_C: "corner", Qt.Key.Key_S: "symmetric", Qt.Key.Key_A: "asymmetric"}


class Overlay(QWidget):
    """Transparent interaction/drawing layer stacked over the SceneView."""

    def __init__(self, controller: SceneController, parent: QWidget) -> None:
        super().__init__(parent)
        self.ctl = controller
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._pen_points: list[Point] = []
        self._drag: tuple[str, int] | None = None   # (shape_id, point index) or (shape_id, -1) for whole shape
        self._drag_last: Point | None = None
        self._handle_drag: tuple[str, int, str] | None = None   # (shape_id, point index, "out"|"in")
        self.active_point: tuple[str, int] | None = None        # last-clicked vertex: shows its tangent handles
        self._weld_candidate: tuple[str, int] | None = None     # other shape's point a drag is about to weld to
        self.zoom = 1.0                 # View > Zoom In/Out/Zoom to Fit
        self.show_geometry = True       # View > Show Geometry
        self.show_all_centers = True    # View > Show All Centers
        self.magnet_enabled = True      # View > Enable Magnet Snap (point-weld snapping)
        self._ref_image_cache: tuple[str, object] | None = None   # (path, QImage)
        controller.shapesChanged.connect(self.update)
        controller.selectionChanged.connect(self.update)
        controller.toolChanged.connect(lambda _t: self._reset_pen())

    # ---- coordinate mapping (letterboxed canvas) -----------------------
    def _rect(self) -> QRectF:
        cw, ch = self.ctl.project.canvas
        aspect = cw / ch
        w, h = self.width(), self.height()
        if w / max(h, 1) > aspect:
            vh = h
            vw = h * aspect
        else:
            vw = w
            vh = w / aspect
        vw *= self.zoom
        vh *= self.zoom
        return QRectF((w - vw) / 2, (h - vh) / 2, vw, vh)

    def to_canvas(self, pos: QPointF) -> Point:
        r = self._rect()
        return ((pos.x() - r.x()) / r.width(), (pos.y() - r.y()) / r.height())

    def to_widget(self, p: Point) -> QPointF:
        r = self._rect()
        return QPointF(r.x() + p[0] * r.width(), r.y() + p[1] * r.height())

    def _hit_tol(self) -> float:
        return HIT_PX / max(self._rect().width(), 1)

    # ---- painting -------------------------------------------------------
    def paintEvent(self, _event) -> None:
        qp = QPainter(self)
        qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        bg = self.ctl.project.bg_image
        if bg.visible and bg.path:
            self._paint_background_image(qp, bg)
        seq = self.ctl.sequence
        shapes = self.ctl.map.shapes
        selection = self.ctl.selection
        for group in seq.groups:
            for sid in group.shape_ids:
                shape = shapes.get(sid)
                if shape is None:
                    continue
                selected = sid in selection
                self._paint_shape(qp, shape, group.color, selected)
        if self.ctl.tool == "pen" and self._pen_points:
            self._paint_pen(qp)
        self._paint_welds(qp, shapes)
        self._paint_active_handles(qp, shapes, selection)

    def _paint_welds(self, qp: QPainter, shapes: dict) -> None:
        """Cyan ring on every welded point (glued across two shapes), plus a bigger
        pulsing ring on the point a current drag is about to snap/weld onto."""
        qp.setPen(QPen(QColor("#39ffb0"), 1.5))
        qp.setBrush(Qt.BrushStyle.NoBrush)
        for grp in self.ctl.map.welds:
            for sid, idx in grp:
                shape = shapes.get(sid)
                if shape is None or idx >= len(shape.points):
                    continue
                qp.drawEllipse(self.to_widget(shape.points[idx]), HANDLE_PX + 2, HANDLE_PX + 2)
        if self._weld_candidate is not None:
            sid, idx = self._weld_candidate
            shape = shapes.get(sid)
            if shape is not None and idx < len(shape.points):
                pen = QPen(QColor("#39ffb0"), 2.5)
                qp.setPen(pen)
                qp.drawEllipse(self.to_widget(shape.points[idx]), HANDLE_PX + 5, HANDLE_PX + 5)

    def _paint_background_image(self, qp: QPainter, bg) -> None:
        from PySide6.QtGui import QImage
        if self._ref_image_cache is None or self._ref_image_cache[0] != bg.path:
            img = QImage(bg.path)
            self._ref_image_cache = (bg.path, img)
        img = self._ref_image_cache[1]
        if img.isNull():
            return
        cw, ch = self.ctl.project.canvas
        custom = (bg.custom_x, bg.custom_y, bg.custom_w, bg.custom_h)
        x, y, w, h = background_image_rect((cw, ch), (img.width(), img.height()), bg.fit, custom)
        top_left = self.to_widget((x / cw, y / ch))
        bottom_right = self.to_widget(((x + w) / cw, (y + h) / ch))
        qp.setOpacity(bg.opacity)
        qp.drawImage(QRectF(top_left, bottom_right), img)
        qp.setOpacity(1.0)

    def _paint_active_handles(self, qp: QPainter, shapes: dict, selection: set[str]) -> None:
        if self.active_point is None:
            return
        sid, index = self.active_point
        shape = shapes.get(sid)
        if shape is None or sid not in selection or index >= len(shape.points) or not shape.has_curve_at(index):
            return
        px, py = shape.points[index]
        out_dx, out_dy, in_dx, in_dy = shape.handles[index]
        vertex_w = self.to_widget((px, py))
        out_w = self.to_widget((px + out_dx, py + out_dy))
        in_w = self.to_widget((px + in_dx, py + in_dy))
        pen = QPen(QColor("#39c0ff"))
        pen.setWidthF(1.5)
        qp.setPen(pen)
        qp.drawLine(vertex_w, out_w)
        qp.drawLine(vertex_w, in_w)
        qp.setPen(Qt.PenStyle.NoPen)
        qp.setBrush(QColor("#39c0ff"))
        for hw in (out_w, in_w):
            qp.drawRect(QRectF(hw.x() - HANDLE_PX / 2, hw.y() - HANDLE_PX / 2, HANDLE_PX, HANDLE_PX))

    def _paint_shape(self, qp: QPainter, shape, color: str, selected: bool) -> None:
        if self.show_geometry:
            pts = [self.to_widget(p) for p in shape.points]
            pen = QPen(QColor("#ffb000") if selected else QColor(color))
            pen.setWidthF(2.0 if selected else 1.0)
            qp.setPen(pen)
            qp.setBrush(Qt.BrushStyle.NoBrush)
            qp.drawPolygon(pts)
            if shape.kind == "grid" and len(pts) == 4:
                self._paint_grid_lines(qp, pts, shape.grid_rows, shape.grid_cols)
            if selected:
                qp.setBrush(QColor("#ffb000"))
                qp.setPen(Qt.PenStyle.NoPen)
                for wp in pts:
                    qp.drawEllipse(wp, HANDLE_PX, HANDLE_PX)
        if selected or self.show_all_centers:
            c = self.to_widget(shape.effective_center())
            qp.setPen(Qt.PenStyle.NoPen)
            qp.setBrush(QColor("#ffffff") if selected else QColor("#888888"))
            qp.drawEllipse(c, HANDLE_PX - (2 if selected else 3), HANDLE_PX - (2 if selected else 3))

    def _paint_grid_lines(self, qp: QPainter, pts: list[QPointF], rows: int, cols: int) -> None:
        """Internal subdivision lines for a grid shape, bilinear across its 4 corners
        (TL, TR, BR, BL). `to_widget` is an affine letterbox transform, so bilinear
        interpolation of the already-widget-space corners is equivalent to doing it
        in canvas space first -- no need to round-trip through canvas coordinates."""
        tl, tr, br, bl = pts

        def lerp(a: QPointF, b: QPointF, t: float) -> QPointF:
            return QPointF(a.x() + (b.x() - a.x()) * t, a.y() + (b.y() - a.y()) * t)

        def bilinear(u: float, v: float) -> QPointF:
            top = lerp(tl, tr, u)
            bot = lerp(bl, br, u)
            return lerp(top, bot, v)

        qp.save()
        pen = QPen(QColor(255, 255, 255, 110))
        pen.setWidthF(1.0)
        qp.setPen(pen)
        for ri in range(1, rows):
            v = ri / rows
            qp.drawLine(bilinear(0.0, v), bilinear(1.0, v))
        for ci in range(1, cols):
            u = ci / cols
            qp.drawLine(bilinear(u, 0.0), bilinear(u, 1.0))
        qp.restore()

    def _paint_pen(self, qp: QPainter) -> None:
        pen = QPen(QColor("#ffb000"))
        pen.setWidthF(1.5)
        qp.setPen(pen)
        wp = [self.to_widget(p) for p in self._pen_points]
        for a, b in zip(wp, wp[1:]):
            qp.drawLine(a, b)
        qp.setBrush(QColor("#ffb000"))
        qp.setPen(Qt.PenStyle.NoPen)
        for p in wp:
            qp.drawEllipse(p, HANDLE_PX - 2, HANDLE_PX - 2)

    def _reset_pen(self) -> None:
        self._pen_points = []
        self.update()

    # ---- mouse ----------------------------------------------------------
    def mousePressEvent(self, e: QMouseEvent) -> None:
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        pos = self.to_canvas(e.position())
        tool = self.ctl.tool
        if tool in ("rectangle", "ellipse", "triangle", "grid"):
            self.ctl.add_primitive(tool, pos[0], pos[1])
            self.ctl.set_tool("select")
            return
        if tool == "pen":
            if e.button() == Qt.MouseButton.RightButton or (self._pen_points and
                    _dist(pos, self._pen_points[0]) < self._hit_tol() and len(self._pen_points) >= 3):
                if len(self._pen_points) >= 3:
                    self.ctl.add_shape_points(self._pen_points, "polygon")
                self._reset_pen()
            else:
                self._pen_points.append(pos)
                self.update()
            return
        # select tool: a tangent handle of the active point takes priority, then vertices, then shapes
        handle_hit = self._hit_test_handle(pos)
        if handle_hit is not None:
            self.ctl.begin_coalesced()
            self._handle_drag = handle_hit
            return
        hit = self._hit_test(pos)
        if hit is None:
            if not (e.modifiers() & Qt.KeyboardModifier.ShiftModifier):
                self.ctl.clear_selection()
            self.active_point = None
            self.update()
            return
        sid, index = hit
        self.ctl.select_shape(sid, additive=bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier))
        self.active_point = (sid, index) if index >= 0 else None
        self.ctl.begin_coalesced()
        self._drag = (sid, index)
        self._drag_last = pos

    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        pos = self.to_canvas(e.position())
        if self._handle_drag is not None:
            sid, index, which = self._handle_drag
            shape = self.ctl.map.shapes[sid]
            px, py = shape.points[index]
            self.ctl.move_handle(sid, index, which, pos[0] - px, pos[1] - py)
            return
        if self._drag is None:
            return
        sid, index = self._drag
        if index >= 0:
            self.ctl.move_point(sid, index, pos)
            if self.magnet_enabled:
                self._weld_candidate = self._weld_target((sid, index))
                self.update()
        elif self._drag_last is not None:
            self.ctl.move_shape(sid, pos[0] - self._drag_last[0], pos[1] - self._drag_last[1])
            self._drag_last = pos

    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:
        if self._drag is not None:
            sid, index = self._drag
            if index >= 0 and self.magnet_enabled:
                target = self._weld_target((sid, index))
                if target is not None:
                    self.ctl.weld_points((sid, index), target)
            self.ctl.end_coalesced()
        elif self._handle_drag is not None:
            self.ctl.end_coalesced()
        self._drag = None
        self._drag_last = None
        self._handle_drag = None
        self._weld_candidate = None

    def _weld_target(self, dragged: tuple[str, int]) -> tuple[str, int] | None:
        """Another shape's point within snap distance of the just-dropped point, if any."""
        sid, index = dragged
        shape = self.ctl.map.shapes.get(sid)
        if shape is None or index >= len(shape.points):
            return None
        pos = shape.points[index]
        tol = self._hit_tol()
        best, best_d = None, tol
        for other_id, other in self.ctl.map.shapes.items():
            if other_id == sid or other.locked:
                continue
            for i, p in enumerate(other.points):
                d = _dist(pos, p)
                if d <= best_d:
                    best, best_d = (other_id, i), d
        return best

    def keyPressEvent(self, e: QKeyEvent) -> None:
        mode = TANGENT_KEYS.get(Qt.Key(e.key()))
        if mode is not None and self.active_point is not None:
            sid, index = self.active_point
            shape = self.ctl.map.shapes.get(sid)
            if shape is not None and not shape.locked:
                self.ctl.set_tangent_mode(sid, index, mode)
            return
        super().keyPressEvent(e)

    def _hit_test_handle(self, pos: Point) -> tuple[str, int, str] | None:
        if self.active_point is None or self.active_point[0] not in self.ctl.selection:
            return None
        sid, index = self.active_point
        shape = self.ctl.map.shapes.get(sid)
        if shape is None or shape.locked or index >= len(shape.points) or not shape.has_curve_at(index):
            return None
        tol = self._hit_tol()
        px, py = shape.points[index]
        out_dx, out_dy, in_dx, in_dy = shape.handles[index]
        if _dist(pos, (px + out_dx, py + out_dy)) <= tol:
            return (sid, index, "out")
        if _dist(pos, (px + in_dx, py + in_dy)) <= tol:
            return (sid, index, "in")
        return None

    def _hit_test(self, pos: Point):
        tol = self._hit_tol()
        shapes = self.ctl.map.shapes
        # topmost first
        ordered = [(g, sid) for g in self.ctl.sequence.groups for sid in g.shape_ids][::-1]
        for _g, sid in ordered:
            shape = shapes.get(sid)
            if shape is None or shape.locked:
                continue
            idx = nearest_point(pos, shape.points, tol)
            if idx is not None:
                return (sid, idx)
        for _g, sid in ordered:
            shape = shapes.get(sid)
            if shape is None or shape.locked:
                continue
            if point_in_polygon(pos, shape.points):
                return (sid, -1)
        return None


class MappingCanvas(QWidget):
    def __init__(self, controller: SceneController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctl = controller
        self.scene = SceneView(controller.project, controller.sequence_id, animate=True,
                               media=controller.media, parent=self)
        self.overlay = Overlay(controller, self)
        controller.sequenceChanged.connect(self.scene.set_sequence)
        controller.projectChanged.connect(lambda: (setattr(self.scene, "project", controller.project),
                                                   self.scene.set_media(controller.media)))

    # ---- View menu: zoom ------------------------------------------------
    def set_zoom(self, zoom: float) -> None:
        zoom = max(0.1, min(8.0, zoom))
        self.scene.set_zoom(zoom)
        self.overlay.zoom = zoom
        self.overlay.update()

    def zoom_in(self) -> None:
        self.set_zoom(self.overlay.zoom * 1.25)

    def zoom_out(self) -> None:
        self.set_zoom(self.overlay.zoom * 0.8)

    def zoom_to_fit(self) -> None:
        self.set_zoom(1.0)

    def resizeEvent(self, _e) -> None:
        self.scene.setGeometry(self.rect())
        self.overlay.setGeometry(self.rect())


def _dist(a: Point, b: Point) -> float:
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5
