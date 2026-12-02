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

from vmapper.core.geometry import (Point, centroid, corner_drag_scale, edge_midpoint,
                                   opposite_bbox_corner, scale_about,
                                   grid_curves, grid_is_curved, grid_outline,
                                   grid_point_count, nearest_point, point_in_polygon,
                                   tessellate_outline)
from vmapper.render.scene_view import SceneView
from vmapper.ui.controller import SceneController

HANDLE_PX = 6.0
SCENE_GREEN = "#39ff14"          # scene rectangle + its toolbar icons
OUTSIDE_FILL = "#161616"         # area outside the scene rectangle (not visible on the surface)
OUTSIDE_HATCH = "#2c2c2c"
ZOOM_MIN, ZOOM_MAX = 0.1, 20.0
HIT_PX = 10.0
BG_TEXTURE_MAX = 2048            # background picture uploaded to the GPU at most this big


TANGENT_KEYS = {Qt.Key.Key_C: "corner", Qt.Key.Key_S: "symmetric", Qt.Key.Key_A: "asymmetric"}


class Overlay(QWidget):
    """Transparent interaction/drawing layer stacked over the SceneView."""

    activePointChanged = Signal()   # `active_point` was set or cleared -- see PropertiesPanel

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
        self._midpoints_shown: set[str] = set()   # shapes double-clicked into "insert point" mode
        self.zoom = 1.0                 # View > Zoom In/Out/Zoom to Fit
        self.view_center: Point = (0.5, 0.5)   # canvas point shown at the middle of the widget
        self.viewChangeRequested = None        # set by MappingCanvas: (zoom, center) -> None
        self._scene_drag: tuple | None = None  # (corner index, corners at press, shapes inside at press)
        self._obj_corner: tuple | None = None  # (sid, geometry at press, grabbed point, anchor, modified?)
        self._panning: tuple | None = None     # (mouse pos at press, view centre at press)
        self.show_geometry = True       # View > Show Geometry
        self.show_all_centers = True    # View > Show All Centers
        self.magnet_enabled = True      # View > Enable Magnet Snap (point-weld snapping)
        self._ref_image_cache: tuple[str, object] | None = None   # (path, QImage)
        from vmapper.ui.background_camera import BackgroundCamera
        self.camera = BackgroundCamera(self)                       # Image Settings > Camera
        self.camera.frameChanged.connect(self.update)
        self._split_line: tuple[Point, Point] | None = None        # Split tool: cut being drawn
        self.split_mode = False          # top bar Split: the next drag draws a cut line
        self.on_split_done = None        # callable(new ids or None if cancelled)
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
        cx, cy = self.view_center
        return QRectF(w / 2 - cx * vw, h / 2 - cy * vh, vw, vh)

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
        self._sync_camera()
        if bg.visible and bg.has_content:
            self._paint_background_image(qp, bg)
        self._paint_outside_mask(qp)
        self._paint_scene_rect(qp)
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
        self._paint_midpoints(qp, shapes, selection)
        self._paint_split_line(qp)

    def _paint_outside_mask(self, qp: QPainter) -> None:
        """Everything outside the scene rectangle is covered in dark grey with diagonal
        hatching: whatever part of an object sticks out is hidden the same way, making it
        obvious it won't be seen on the real surface. Outlines are drawn on top, so
        objects stay editable out there."""
        rect = self.ctl.scene_rect
        if not rect.visible:
            return
        from PySide6.QtGui import QBrush, QPainterPath, QPolygonF
        outside = QPainterPath()
        outside.setFillRule(Qt.FillRule.OddEvenFill)
        outside.addRect(QRectF(self.rect()).adjusted(-2, -2, 2, 2))
        outside.addPolygon(QPolygonF([self.to_widget(c) for c in rect.corners]))
        outside.closeSubpath()
        qp.save()
        qp.setPen(Qt.PenStyle.NoPen)
        qp.fillPath(outside, QColor(OUTSIDE_FILL))
        qp.fillPath(outside, QBrush(QColor(OUTSIDE_HATCH), Qt.BrushStyle.BDiagPattern))
        qp.restore()

    def _paint_scene_rect(self, qp: QPainter) -> None:
        """The real-world area (green): outline, size label and the 4 draggable corners."""
        rect = self.ctl.scene_rect
        if not rect.visible:
            return
        pts = [self.to_widget(c) for c in rect.corners]
        pen = QPen(QColor(SCENE_GREEN), 1.5)
        pen.setStyle(Qt.PenStyle.DashLine)
        qp.setPen(pen)
        qp.setBrush(Qt.BrushStyle.NoBrush)
        qp.drawPolygon(pts)
        qp.setPen(QColor(SCENE_GREEN))
        top_left = min(pts, key=lambda p: p.x() + p.y())
        qp.drawText(top_left + QPointF(4, -6), f"{rect.width_cm:g} \u00d7 {rect.height_cm:g} cm")
        qp.setPen(Qt.PenStyle.NoPen)
        qp.setBrush(QColor(SCENE_GREEN))
        for p in pts:
            qp.drawRect(QRectF(p.x() - HANDLE_PX, p.y() - HANDLE_PX, 2 * HANDLE_PX, 2 * HANDLE_PX))

    def _scene_corner_at(self, pos: Point) -> int | None:
        rect = self.ctl.scene_rect
        if not rect.visible:
            return None
        return nearest_point(pos, rect.corners, self._hit_tol() * 1.2)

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

    def background_frame(self):
        """The current background picture (QImage) -- the image file or the latest
        camera frame -- or None."""
        from PySide6.QtGui import QImage
        bg = self.ctl.project.bg_image
        if bg.source == "camera":
            return self.camera.image
        if not bg.path:
            return None
        if self._ref_image_cache is None or self._ref_image_cache[0] != bg.path:
            self._ref_image_cache = (bg.path, QImage(bg.path))
        img = self._ref_image_cache[1]
        return None if img.isNull() else img

    def _sync_camera(self) -> None:
        """Run the camera only while it is the visible background."""
        bg = self.ctl.project.bg_image
        if bg.visible and bg.source == "camera":
            self.camera.start(bg.camera_id)
        elif self.camera.running:
            self.camera.stop()

    def _paint_background_image(self, qp: QPainter, bg) -> None:
        """The picture itself is drawn by the scene renderer UNDER the objects (see
        MappingCanvas._background_for_gpu / SceneView.set_background); the overlay only
        reports a camera problem."""
        if self.background_frame() is None and bg.source == "camera" and self.camera.error:
            qp.setPen(QColor("#ff8060"))
            qp.drawText(self.to_widget(self.ctl.scene_rect.corners[0]) + QPointF(6, 18),
                        f"Camera: {self.camera.error}")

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

    def _paint_midpoints(self, qp: QPainter, shapes: dict, selection: set[str]) -> None:
        """Small white dots at each edge's actual midpoint (on the rendered curve,
        not the straight control polygon -- see `geometry.edge_midpoint`), shown
        once a selected shape has been double-clicked into "insert point" mode
        (`_midpoints_shown`): dragging one turns it into a real point, splitting
        that edge (see `_hit_test_midpoint()` / `mousePressEvent`)."""
        qp.setPen(Qt.PenStyle.NoPen)
        qp.setBrush(QColor("#f2f2f2"))
        for sid in self._midpoints_shown & selection:
            shape = shapes.get(sid)
            if shape is None or shape.locked or len(shape.points) < 2:
                continue
            n = len(shape.points)
            for i in range(n):
                mid = edge_midpoint(shape.points, shape.tangent_mode, shape.handles, i)
                qp.drawEllipse(self.to_widget(mid), HANDLE_PX - 2, HANDLE_PX - 2)

    def _paint_shape(self, qp: QPainter, shape, color: str, selected: bool) -> None:
        if self.show_geometry:
            pts = [self.to_widget(p) for p in shape.points]
            pen = QPen(QColor("#ffb000") if selected else QColor(color))
            pen.setWidthF(2.0 if selected else 1.0)
            qp.setPen(pen)
            qp.setBrush(Qt.BrushStyle.NoBrush)
            if shape.kind == "grid" and len(pts) == grid_point_count(shape.grid_rows, shape.grid_cols):
                # `pts` is the full (rows+1)x(cols+1) point grid, row-major -- a
                # plain drawPolygon(pts) would wrongly connect them in that flat
                # order instead of tracing the actual mesh; draw every row/column
                # line between REAL adjacent points instead (also shows internal
                # subdivisions bending when an internal point is dragged, unlike
                # the old bilinear-from-4-corners guide lines).
                self._paint_grid_wireframe(qp, pts, shape.grid_rows, shape.grid_cols, shape)
            else:
                # Same bezier tessellation the renderer fills, so the outline
                # hugs the curved shape instead of the straight control polygon.
                outline = tessellate_outline(shape.points, shape.tangent_mode, shape.handles)
                qp.drawPolygon([self.to_widget(p) for p in outline])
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

    def _paint_grid_wireframe(self, qp: QPainter, pts: list[QPointF], rows: int, cols: int,
                              shape=None) -> None:
        """Every row/column line segment between REAL adjacent grid points
        (`pts` already in row-major (rows+1)x(cols+1) widget-space order) -- the
        outer rim traces the shape's true (possibly warped) outline, and the
        internal lines bend wherever an internal point has been dragged,
        instead of a fixed bilinear guide across just the 4 outer corners.
        Points with symmetric / asymmetric tangents bend their lines (the same
        beziers the renderer fills)."""
        stride = cols + 1
        if shape is not None and grid_is_curved(shape.tangent_mode, shape.handles):
            from PySide6.QtGui import QPainterPath
            row_seg, col_seg = grid_curves(shape.points, rows, cols, shape.tangent_mode, shape.handles)
            path = QPainterPath()
            for seg in [s for row in row_seg for s in row] + [s for col in col_seg for s in col]:
                p0, p1, p2, p3 = (self.to_widget(p) for p in seg)
                path.moveTo(p0)
                path.cubicTo(p1, p2, p3)
            qp.drawPath(path)
            return
        qp.save()
        for r in range(rows + 1):
            for c in range(cols):
                qp.drawLine(pts[r * stride + c], pts[r * stride + c + 1])
        for c in range(cols + 1):
            for r in range(rows):
                qp.drawLine(pts[r * stride + c], pts[(r + 1) * stride + c])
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
        if e.button() == Qt.MouseButton.MiddleButton:          # middle-drag pans the view
            self._panning = (e.position(), self.view_center)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return
        pos = self.to_canvas(e.position())
        if self.split_mode:
            if e.button() == Qt.MouseButton.LeftButton:
                self._split_line = (pos, pos)
            else:
                self.cancel_split()
            return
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
        # select tool: a tangent handle of the active point takes priority, then a
        # revealed edge-midpoint (turns into a real point, see below), then
        # vertices, then shapes
        handle_hit = self._hit_test_handle(pos)
        if handle_hit is not None:
            self.ctl.begin_coalesced()
            self._handle_drag = handle_hit
            return
        midpoint_hit = self._hit_test_midpoint(pos)
        if midpoint_hit is not None:
            sid, edge_index = midpoint_hit
            self.ctl.begin_coalesced()
            new_index = self.ctl.insert_point_at_edge(sid, edge_index)
            self.active_point = (sid, new_index)
            self.activePointChanged.emit()
            self._drag = (sid, new_index)
            self._drag_last = pos
            return
        hit = self._hit_test(pos)
        if hit is None or hit[1] < 0:
            corner = self._scene_corner_at(pos)       # object vertices win over scene corners
            if corner is not None:
                rect = self.ctl.scene_rect
                self.ctl.begin_coalesced()
                inside = self.ctl.shapes_inside_scene()
                self._scene_drag = (corner, list(rect.corners), self.ctl.snapshot_shapes(inside))
                return
        if hit is None:
            if not (e.modifiers() & Qt.KeyboardModifier.ShiftModifier):
                self.ctl.clear_selection()
            self.active_point = None
            self.activePointChanged.emit()
            self.update()
            return
        sid, index = hit
        self.ctl.select_shape(sid, additive=bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier))
        self.active_point = (sid, index) if index >= 0 else None
        self.activePointChanged.emit()
        self.ctl.begin_coalesced()
        self._drag = (sid, index)
        self._drag_last = pos
        if index >= 0:
            shape = self.ctl.map.shapes[sid]
            grabbed = shape.points[index]
            self._obj_corner = (sid, self.ctl.snapshot_shapes([sid]), grabbed,
                                opposite_bbox_corner(shape.points, grabbed), False)
            self._grid_pin = None
            corners = _grid_outer_corners(shape)
            if corners is not None and index in corners:
                # an outer corner of a grid: corner-pin the WHOLE grid (every point follows,
                # internal warps kept) instead of bending just the one corner cell
                self._grid_pin = (corners, [shape.points[i] for i in corners], corners.index(index))

    @staticmethod
    def _scale_mode(e) -> str | None:
        """Shift: proportional resize; Cmd (Ctrl elsewhere): stretch along the drag."""
        mods = e.modifiers()
        if mods & Qt.KeyboardModifier.ShiftModifier:
            return "proportional"
        if mods & Qt.KeyboardModifier.ControlModifier:
            return "stretch"
        return None

    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if self._panning is not None:
            start, (cx, cy) = self._panning
            r = self._rect()
            d = e.position() - start
            self._request_view(self.zoom, (cx - d.x() / r.width(), cy - d.y() / r.height()))
            return
        pos = self.to_canvas(e.position())
        if self._split_line is not None:
            self._split_line = (self._split_line[0], pos)
            self.update()
            return
        if self._scene_drag is not None:
            corner, orig, originals = self._scene_drag
            mode = self._scale_mode(e)
            if mode is not None:
                anchor = orig[(corner + 2) % 4]
                sx, sy = corner_drag_scale(orig[corner], anchor, pos, mode == "proportional")
                new = scale_about(orig, anchor, sx, sy)
            else:
                new = list(orig)
                new[corner] = pos
            self.ctl.set_scene_corners(new, orig, originals)
            return
        if self._drag is None and self._handle_drag is None:
            over_corner = self._scene_corner_at(pos) is not None and (
                self._hit_test(pos) is None or self._hit_test(pos)[1] < 0)
            self.setCursor(Qt.CursorShape.SizeAllCursor if over_corner else Qt.CursorShape.ArrowCursor)
        if self._handle_drag is not None:
            sid, index, which = self._handle_drag
            shape = self.ctl.map.shapes[sid]
            px, py = shape.points[index]
            self.ctl.move_handle(sid, index, which, pos[0] - px, pos[1] - py)
            return
        if self._drag is None:
            return
        sid, index = self._drag
        mode = self._scale_mode(e)
        if index >= 0 and self._obj_corner is not None and self._obj_corner[0] == sid and mode is not None:
            # corner + Shift / Cmd: resize the whole object from the opposite bbox corner
            _sid, orig, grabbed, anchor, _m = self._obj_corner
            sx, sy = corner_drag_scale(grabbed, anchor, pos, mode == "proportional")
            self.ctl.transform_shapes(orig, lambda p: scale_about([p], anchor, sx, sy)[0])
            self._obj_corner = (_sid, orig, grabbed, anchor, True)
            return
        if index >= 0 and mode is None and getattr(self, "_grid_pin", None) is not None \
                and self._obj_corner is not None and self._obj_corner[0] == sid:
            from vmapper.core.geometry import apply_homography, homography
            _corners, quad, which = self._grid_pin
            new_quad = list(quad)
            new_quad[which] = pos
            h = homography(quad, new_quad)
            self.ctl.transform_shapes(self._obj_corner[1], lambda p: apply_homography(h, p))
            self._obj_corner = self._obj_corner[:4] + (True,)
            return
        if index >= 0 and self._obj_corner is not None and self._obj_corner[4]:
            # modifier released mid-drag: back to the original shape, then plain point drag
            _sid, orig, grabbed, anchor, _m = self._obj_corner
            self.ctl.transform_shapes(orig, lambda p: p)
            self._obj_corner = (_sid, orig, grabbed, anchor, False)
        if index >= 0:
            self.ctl.move_point(sid, index, pos)
            if self.magnet_enabled:
                self._weld_candidate = self._weld_target((sid, index))
                self.update()
        elif self._drag_last is not None:
            self.ctl.move_shape(sid, pos[0] - self._drag_last[0], pos[1] - self._drag_last[1])
            self._drag_last = pos

    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:
        if self._split_line is not None:
            self._finish_split()
            return
        if self._panning is not None:
            self._panning = None
            self.setCursor(Qt.CursorShape.ArrowCursor)
            return
        if self._scene_drag is not None:
            self._scene_drag = None
            self.ctl.end_coalesced()
            return
        self._obj_corner = None
        self._grid_pin = None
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

    # ---- view navigation ---------------------------------------------------------
    def _request_view(self, zoom: float, center: Point) -> None:
        if self.viewChangeRequested is not None:
            self.viewChangeRequested(zoom, center)
        else:
            self.zoom, self.view_center = zoom, center
            self.update()

    def zoom_at(self, factor: float, widget_pos: QPointF) -> None:
        """Zoom keeping the canvas point under `widget_pos` where it is."""
        q = self.to_canvas(widget_pos)
        zoom = min(max(self.zoom * factor, ZOOM_MIN), ZOOM_MAX)
        r = self._rect()
        base_w, base_h = r.width() / self.zoom, r.height() / self.zoom
        center = (q[0] - (widget_pos.x() - self.width() / 2) / (base_w * zoom),
                  q[1] - (widget_pos.y() - self.height() / 2) / (base_h * zoom))
        self._request_view(zoom, center)

    def wheelEvent(self, e) -> None:
        """Cmd/Ctrl + wheel zooms at the cursor; a plain wheel / two-finger swipe pans."""
        d = e.pixelDelta() if not e.pixelDelta().isNull() else e.angleDelta() / 4
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            steps = (e.angleDelta().y() or e.pixelDelta().y()) / 120.0
            self.zoom_at(1.15 ** steps, e.position())
        else:
            r = self._rect()
            cx, cy = self.view_center
            self._request_view(self.zoom, (cx - d.x() / r.width(), cy - d.y() / r.height()))
        e.accept()

    def event(self, e) -> bool:
        from PySide6.QtCore import QEvent
        if e.type() == QEvent.Type.NativeGesture and e.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:
            self.zoom_at(1.0 + e.value(), e.position())     # trackpad pinch
            return True
        return super().event(e)

    # ---- Split tool ----------------------------------------------------------
    def start_split(self) -> None:
        self.split_mode = True
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setFocus()

    def cancel_split(self) -> None:
        was = self.split_mode
        self.split_mode = False
        self._split_line = None
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()
        if was and self.on_split_done is not None:
            self.on_split_done(None)

    def _finish_split(self) -> None:
        a, b = self._split_line
        self._split_line = None
        self.split_mode = False
        self.setCursor(Qt.CursorShape.ArrowCursor)
        # the selected objects, or else every unlocked object of the sequence the line crosses
        ids = [sid for sid in self.ctl.selection if sid in self.ctl.map.shapes]
        if not ids:
            ids = [sid for g in self.ctl.sequence.groups if not g.locked for sid in g.shape_ids]
        new = self.ctl.split_shapes_along(ids, a, b) if _dist(a, b) > self._hit_tol() else []
        self.update()
        if self.on_split_done is not None:
            self.on_split_done(new)

    def _paint_split_line(self, qp: QPainter) -> None:
        if self._split_line is None:
            return
        pen = QPen(QColor("#39c0ff"), 1.5)
        pen.setStyle(Qt.PenStyle.DashLine)
        qp.setPen(pen)
        a, b = (self.to_widget(p) for p in self._split_line)
        qp.drawLine(a, b)

    def keyPressEvent(self, e: QKeyEvent) -> None:
        if self.split_mode and e.key() == Qt.Key.Key_Escape:
            self.cancel_split()
            return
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

    def _hit_test_midpoint(self, pos: Point) -> tuple[str, int] | None:
        tol = self._hit_tol()
        for sid in self._midpoints_shown & self.ctl.selection:
            shape = self.ctl.map.shapes.get(sid)
            if shape is None or shape.locked or len(shape.points) < 2:
                continue
            for i in range(len(shape.points)):
                mid = edge_midpoint(shape.points, shape.tangent_mode, shape.handles, i)
                if _dist(pos, mid) <= tol:
                    return (sid, i)
        return None

    def mouseDoubleClickEvent(self, e: QMouseEvent) -> None:
        if self.ctl.tool != "select":
            return
        pos = self.to_canvas(e.position())
        hit = self._hit_test(pos)
        if hit is None:
            return
        sid, _index = hit
        shape = self.ctl.map.shapes.get(sid)
        if shape is None or shape.locked or shape.kind == "grid":
            # a grid's points already follow a fixed rows x cols structure (and
            # every one of them is already a real, draggable point -- see
            # _paint_grid_wireframe()); inserting an arbitrary extra point would
            # break that row-major layout, so this toggle doesn't apply to it.
            return
        self._midpoints_shown ^= {sid}
        self.ctl.select_shape(sid)
        self.update()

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
            if shape.kind == "grid":
                # a grid's points are row-major, not an outline: test against its rim
                poly = grid_outline(shape.points, shape.grid_rows, shape.grid_cols,
                                    shape.tangent_mode, shape.handles)
            else:
                poly = tessellate_outline(shape.points, shape.tangent_mode, shape.handles)
            if point_in_polygon(pos, poly):
                return (sid, -1)
        return None


class MappingCanvas(QWidget):
    def __init__(self, controller: SceneController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctl = controller
        self.scene = SceneView(controller.project, controller.sequence_id, animate=True,
                               media=controller.media, parent=self)
        self.overlay = Overlay(controller, self)
        self.overlay.viewChangeRequested = self.set_view
        self._bg_cache: tuple | None = None          # (QImage cacheKey, (key, (w, h, rgba)))
        self.scene.set_background(self._background_for_gpu)
        controller.sequenceChanged.connect(self.scene.set_sequence)
        controller.projectChanged.connect(lambda: (setattr(self.scene, "project", controller.project),
                                                   self.scene.set_media(controller.media)))

    def _background_for_gpu(self):
        """The background picture for the scene renderer (drawn under every object),
        as RGBA bytes -- converted only when the image / camera frame changes."""
        from PySide6.QtCore import Qt as _Qt
        from PySide6.QtGui import QImage
        img = self.overlay.background_frame()
        if img is None:
            return None
        ck = img.cacheKey()
        if self._bg_cache is None or self._bg_cache[0] != ck:
            if max(img.width(), img.height()) > BG_TEXTURE_MAX:
                img = img.scaled(BG_TEXTURE_MAX, BG_TEXTURE_MAX, _Qt.AspectRatioMode.KeepAspectRatio,
                                 _Qt.TransformationMode.SmoothTransformation)
            rgba = img.convertToFormat(QImage.Format.Format_RGBA8888)
            w, h = rgba.width(), rgba.height()
            data = bytes(rgba.constBits())[: rgba.bytesPerLine() * h]
            if rgba.bytesPerLine() != w * 4:                     # drop row padding
                data = b"".join(data[r * rgba.bytesPerLine(): r * rgba.bytesPerLine() + w * 4] for r in range(h))
            self._bg_cache = (ck, (ck, (w, h, data)))
        return self._bg_cache[1]

    # ---- View menu: zoom ------------------------------------------------
    def set_view(self, zoom: float, center: Point) -> None:
        zoom = max(ZOOM_MIN, min(ZOOM_MAX, zoom))
        center = (float(center[0]), float(center[1]))
        self.scene.set_view(zoom, center)
        self.overlay.zoom = zoom
        self.overlay.view_center = center
        self.overlay.update()

    def set_zoom(self, zoom: float) -> None:
        self.set_view(zoom, self.overlay.view_center)

    def zoom_in(self) -> None:
        self.set_zoom(self.overlay.zoom * 1.25)

    def zoom_out(self) -> None:
        self.set_zoom(self.overlay.zoom * 0.8)

    def zoom_to_fit(self) -> None:
        """Whole canvas in view."""
        self.set_view(1.0, (0.5, 0.5))

    # ---- scene rectangle navigation -------------------------------------------------
    def fit_scene(self, margin: float = 0.9) -> None:
        """Zoom so the scene rectangle fills the view (with a margin), centred."""
        from vmapper.core.geometry import bbox
        x0, y0, x1, y1 = bbox(self.ctl.scene_rect.corners)
        w, h = max(x1 - x0, 1e-6), max(y1 - y0, 1e-6)
        self.set_view(margin * min(1.0 / w, 1.0 / h), ((x0 + x1) / 2, (y0 + y1) / 2))

    def center_scene(self) -> None:
        """Pan (same zoom) so the scene rectangle is in the middle of the view."""
        from vmapper.core.geometry import bbox
        x0, y0, x1, y1 = bbox(self.ctl.scene_rect.corners)
        self.set_view(self.overlay.zoom, ((x0 + x1) / 2, (y0 + y1) / 2))

    def resizeEvent(self, _e) -> None:
        self.scene.setGeometry(self.rect())
        self.overlay.setGeometry(self.rect())


def _grid_outer_corners(shape) -> list[int] | None:
    """Indices of a grid shape's 4 outer corners in TL, TR, BR, BL order (row-major points)."""
    if shape.kind != "grid" or len(shape.points) != grid_point_count(shape.grid_rows, shape.grid_cols):
        return None
    stride = shape.grid_cols + 1
    last_row = shape.grid_rows * stride
    return [0, shape.grid_cols, last_row + shape.grid_cols, last_row]


def _dist(a: Point, b: Point) -> float:
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5
