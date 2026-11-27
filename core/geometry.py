"""Shape geometry: outlines, centre fan triangulation and effect attributes.

Vertex layout (8 floats): x, y (canvas 0..1, y down), u, v (bbox-normalised),
r (0 centre .. 1 outline), s (perimeter 0..1), e (along current edge 0..1),
t (normalised triangle index).
"""
from __future__ import annotations

import math
from typing import Iterable, Sequence

Point = tuple[float, float]
FLOATS_PER_VERTEX = 8


def ellipse_points(cx: float, cy: float, rx: float, ry: float, n: int = 48) -> list[Point]:
    return [(cx + rx * math.cos(2 * math.pi * i / n), cy + ry * math.sin(2 * math.pi * i / n)) for i in range(n)]


def regular_polygon(cx: float, cy: float, radius: float, sides: int, rotation: float = -math.pi / 2,
                    aspect: float = 16 / 9) -> list[Point]:
    """Regular polygon in canvas units; `aspect` = canvas width/height keeps it regular on screen."""
    return [(cx + radius / aspect * math.cos(rotation + 2 * math.pi * i / sides),
             cy + radius * math.sin(rotation + 2 * math.pi * i / sides)) for i in range(sides)]


def rectangle(x: float, y: float, w: float, h: float) -> list[Point]:
    return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]


def centroid(points: Sequence[Point]) -> Point:
    """Area centroid (falls back to vertex mean for degenerate polygons)."""
    a = cx = cy = 0.0
    n = len(points)
    for i in range(n):
        x0, y0 = points[i]
        x1, y1 = points[(i + 1) % n]
        cross = x0 * y1 - x1 * y0
        a += cross
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross
    if abs(a) < 1e-12:
        return (sum(p[0] for p in points) / n, sum(p[1] for p in points) / n)
    a *= 0.5
    return (cx / (6 * a), cy / (6 * a))


def bbox(points: Iterable[Point]) -> tuple[float, float, float, float]:
    xs, ys = zip(*points)
    return min(xs), min(ys), max(xs), max(ys)


def perimeter_params(points: Sequence[Point]) -> list[float]:
    """Cumulative normalised perimeter position of each vertex (first = 0)."""
    n = len(points)
    lengths = [math.dist(points[i], points[(i + 1) % n]) for i in range(n)]
    total = sum(lengths) or 1.0
    out, acc = [], 0.0
    for L in lengths:
        out.append(acc / total)
        acc += L
    return out


TANGENT_MODES = ("corner", "symmetric", "asymmetric")

# 4/3 * (sqrt(2) - 1): standard constant for approximating a circular arc with a
# single cubic bezier so a quarter-circle's control handle lands within ~0.03% of
# the true circle -- the textbook "4-bezier circle" trick.
_KAPPA = 0.5522847498307936


def circle_bezier(cx: float, cy: float, rx: float, ry: float) -> tuple[list[Point], list[list[float]]]:
    """4 points (right, bottom, left, top -- same sweep direction as `ellipse_points`)
    with "symmetric" bezier handles that render as a smooth circle/ellipse via the
    existing `tessellate_outline()` pipeline, instead of a many-sided polygon: a
    shape built this way has only 4 *real*, draggable points (matching the
    reference app, which starts a circle with 4 points) while still looking round.
    """
    points = [(cx + rx, cy), (cx, cy + ry), (cx - rx, cy), (cx, cy - ry)]
    tangents = [(0.0, ry), (-rx, 0.0), (0.0, -ry), (rx, 0.0)]
    handles = [[tx * _KAPPA, ty * _KAPPA, -tx * _KAPPA, -ty * _KAPPA] for tx, ty in tangents]
    return points, handles


def cubic_bezier_point(p0: Point, p1: Point, p2: Point, p3: Point, t: float) -> Point:
    mt = 1.0 - t
    a, b, c, d = mt * mt * mt, 3 * mt * mt * t, 3 * mt * t * t, t * t * t
    return (a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0],
            a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1])


def tessellate_outline(points: Sequence[Point], tangent_mode: Sequence[str] | None = None,
                       handles: Sequence[Sequence[float]] | None = None, segments: int = 16) -> list[Point]:
    """Expand a polygon's corners into cubic-bezier curves where requested.

    `tangent_mode[i]` is "corner" (straight, default), "symmetric" or "asymmetric".
    `handles[i]` = (out_dx, out_dy, in_dx, in_dy): offsets from `points[i]` for the
    outgoing control point of edge i->i+1 and the incoming control point of edge
    i-1->i. An edge is only curved when at least one of its two endpoints is
    non-"corner"; a polygon with no curved points round-trips to `points` unchanged.
    """
    n = len(points)
    if n < 2 or not handles or not tangent_mode or not any(m != "corner" for m in tangent_mode):
        return list(points)
    out: list[Point] = []
    for i in range(n):
        p0 = points[i]
        j = (i + 1) % n
        p3 = points[j]
        out.append(p0)
        if tangent_mode[i] == "corner" and tangent_mode[j] == "corner":
            continue
        p1 = (p0[0] + handles[i][0], p0[1] + handles[i][1])
        p2 = (p3[0] + handles[j][2], p3[1] + handles[j][3])
        for k in range(1, segments):
            out.append(cubic_bezier_point(p0, p1, p2, p3, k / segments))
    return out


def fan_vertices(points: Sequence[Point], center: Point | None = None,
                 tangent_mode: Sequence[str] | None = None,
                 handles: Sequence[Sequence[float]] | None = None,
                 curve_segments: int = 16) -> list[float]:
    """Triangle list (3 vertices per outline edge) as flat floats.

    When `tangent_mode`/`handles` describe curved corners, the outline is first
    tessellated into a denser polygon (see `tessellate_outline`) so the rendered
    shape follows the bezier curve rather than the straight control polygon.
    """
    outline = tessellate_outline(points, tangent_mode, handles, curve_segments)
    n = len(outline)
    if n < 3:
        return []
    c = center if center is not None else centroid(points)
    x0, y0, x1, y1 = bbox(outline)
    w, h = max(x1 - x0, 1e-9), max(y1 - y0, 1e-9)
    s = perimeter_params(outline)
    out: list[float] = []

    def vert(p: Point, r: float, sp: float, e: float, t: float) -> None:
        out.extend((p[0], p[1], (p[0] - x0) / w, (p[1] - y0) / h, r, sp, e, t))

    for i in range(n):
        a, b = outline[i], outline[(i + 1) % n]
        sa = s[i]
        sb = s[(i + 1) % n] if i + 1 < n else 1.0
        t = (i + 0.5) / n
        vert(c, 0.0, (sa + sb) / 2, 0.5, t)
        vert(a, 1.0, sa, 0.0, t)
        vert(b, 1.0, sb, 1.0, t)
    return out


def grid_point_count(rows: int, cols: int) -> int:
    return (rows + 1) * (cols + 1)


def resample_grid_points(points: Sequence[Point], old_rows: int, old_cols: int,
                         new_rows: int, new_cols: int) -> list[Point]:
    """Bilinearly resample a flat (old_rows+1)x(old_cols+1) point grid (row-major:
    index = r*(old_cols+1)+c) to a new (new_rows+1)x(new_cols+1) resolution,
    sampling the CURRENT -- possibly already-warped -- grid cell by cell, so
    existing edits are preserved as closely as possible instead of resetting to
    a flat quad when the user changes the row/column count afterwards.

    Also builds a brand-new grid's initial points from its 4 corners: pass
    `old_rows=old_cols=1` and `points=[TL, TR, BL, BR]` (row-major order for a
    1x1 grid)."""
    old_stride = old_cols + 1

    def sample(u: float, v: float) -> Point:
        fx, fy = u * old_cols, v * old_rows
        ci = min(int(fx), old_cols - 1)
        ri = min(int(fy), old_rows - 1)
        lu, lv = fx - ci, fy - ri
        p00, p10 = points[ri * old_stride + ci], points[ri * old_stride + ci + 1]
        p01, p11 = points[(ri + 1) * old_stride + ci], points[(ri + 1) * old_stride + ci + 1]
        x = ((1 - lu) * (1 - lv) * p00[0] + lu * (1 - lv) * p10[0]
            + lu * lv * p11[0] + (1 - lu) * lv * p01[0])
        y = ((1 - lu) * (1 - lv) * p00[1] + lu * (1 - lv) * p10[1]
            + lu * lv * p11[1] + (1 - lu) * lv * p01[1])
        return (x, y)

    out: list[Point] = []
    for r in range(new_rows + 1):
        v = r / new_rows
        for c in range(new_cols + 1):
            out.append(sample(c / new_cols, v))
    return out


def grid_vertices(points: Sequence[Point], rows: int, cols: int) -> list[float]:
    """Triangle list for a Shape with kind == "grid": `points` is now a flat
    (rows+1)x(cols+1) grid of *real* points (row-major: index = r*(cols+1)+c),
    not just the 4 outer corners -- every row/column intersection is its own
    draggable point (see Shape.resize_grid()/the canvas overlay), and each cell
    is tessellated from its OWN 4 corners rather than one bilinear interpolation
    across the whole quad. This also makes border/structure/line effects track
    a warped grid's true outline much more closely: those effects' "distance to
    the outer edge" is still only an approximation evaluated per vertex (same
    formula as before) and linearly interpolated by the rasteriser across each
    triangle, same limitation `fan_vertices()` doesn't have for a plain
    polygon -- but with real, small, independently-draggable cells instead of
    one giant interpolation, that approximation error shrinks to the size of a
    single cell instead of spanning the whole shape.

    Per-vertex attributes keep the same 8-float layout as `fan_vertices()`:
      - u, v: parametric position across the *whole* grid (0..1) -- same
        meaning as before, just now sampled at each cell's real corners
        instead of the macro quad's.
      - r: 0 at the grid's centre -> 1 at its outer edge (distance-to-nearest-
        edge in (u, v) space), unchanged formula.
      - s, e, t: perimeter/edge/triangle-index stay the same approximation as
        before ((u+v)/2, a neutral 0.5, a linear triangle index).
    """
    if rows < 1 or cols < 1 or len(points) != grid_point_count(rows, cols):
        return fan_vertices(points)
    stride = cols + 1

    def cell_corners(ri: int, ci: int) -> tuple[Point, Point, Point, Point]:
        return (points[ri * stride + ci], points[ri * stride + ci + 1],
               points[(ri + 1) * stride + ci + 1], points[(ri + 1) * stride + ci])

    def local_bilinear(corners: tuple[Point, Point, Point, Point], lu: float, lv: float) -> Point:
        p00, p10, p11, p01 = corners
        x = ((1 - lu) * (1 - lv) * p00[0] + lu * (1 - lv) * p10[0]
            + lu * lv * p11[0] + (1 - lu) * lv * p01[0])
        y = ((1 - lu) * (1 - lv) * p00[1] + lu * (1 - lv) * p10[1]
            + lu * lv * p11[1] + (1 - lu) * lv * p01[1])
        return (x, y)

    tri_count = max(rows * cols * 4, 1)
    out: list[float] = []
    idx = 0

    def vert(ri: int, ci: int, corners, lu: float, lv: float, tnorm: float) -> None:
        x, y = local_bilinear(corners, lu, lv)
        u, v = (ci + lu) / cols, (ri + lv) / rows
        r = max(0.0, min(1.0, 1.0 - 2.0 * min(u, 1.0 - u, v, 1.0 - v)))
        out.extend((x, y, u, v, r, (u + v) / 2.0, 0.5, tnorm))

    for ri in range(rows):
        for ci in range(cols):
            corners = cell_corners(ri, ci)
            t = [idx / tri_count, (idx + 1) / tri_count, (idx + 2) / tri_count, (idx + 3) / tri_count]
            idx += 4
            # 4 triangles fanned from the cell's own centre (local 0.5, 0.5) --
            # one vertex is then always strictly interior (r < 1), so no
            # triangle can ever have all 3 corners sitting on the grid's outer
            # edge at once. A 2-triangle diagonal split *could*: whichever
            # corner cell the fixed diagonal happens to touch both of the
            # grid's boundary edges from got one wholly r==1 triangle --
            # rendered by border/structure effects as a solid filled wedge
            # instead of a thin band, even on a perfectly rectangular,
            # undeformed grid (reported alongside the deformation issue this
            # whole grid rework was about, but actually independent of it).
            corner_pts = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))
            for k in range(4):
                lu0, lv0 = corner_pts[k]
                lu1, lv1 = corner_pts[(k + 1) % 4]
                vert(ri, ci, corners, 0.5, 0.5, t[k])
                vert(ri, ci, corners, lu0, lv0, t[k])
                vert(ri, ci, corners, lu1, lv1, t[k])
    return out


def background_image_rect(canvas: tuple[float, float], image_size: tuple[float, float], fit: str,
                          custom: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    """Placement (x, y, w, h), in canvas pixel units, for a View > Show Image
    background per the reference app's four modes. `custom` is (x, y, w, h)."""
    cw, ch = canvas
    iw, ih = image_size
    if iw <= 0 or ih <= 0:
        return (0.0, 0.0, cw, ch)
    if fit == "width":
        w = cw
        h = ih * (cw / iw)
        return ((cw - w) / 2, (ch - h) / 2, w, h)
    if fit == "height":
        h = ch
        w = iw * (ch / ih)
        return ((cw - w) / 2, (ch - h) / 2, w, h)
    if fit == "expand":
        return (0.0, 0.0, cw, ch)
    if fit == "custom":
        x, y, w, h = custom
        return (x, y, w if w > 0 else iw, h if h > 0 else ih)
    raise ValueError(f"unknown background image fit {fit!r}")


def point_in_polygon(p: Point, poly: Sequence[Point]) -> bool:
    x, y = p
    inside = False
    n = len(poly)
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        if (y0 > y) != (y1 > y) and x < (x1 - x0) * (y - y0) / (y1 - y0 + 1e-300) + x0:
            inside = not inside
    return inside


def edge_midpoint(points: Sequence[Point], tangent_mode: Sequence[str], handles: Sequence[Sequence[float]],
                  i: int) -> Point:
    """The point at t=0.5 along edge i -> i+1, following its actual rendered path
    (the bezier curve when either endpoint is curved, the straight-line midpoint
    otherwise) -- used for the "reveal midpoint handles" editing aid so a dragged
    midpoint starts exactly on the shape's outline instead of inside a curved
    edge's control polygon."""
    n = len(points)
    j = (i + 1) % n
    p0, p3 = points[i], points[j]
    if tangent_mode[i] == "corner" and tangent_mode[j] == "corner":
        return ((p0[0] + p3[0]) / 2, (p0[1] + p3[1]) / 2)
    p1 = (p0[0] + handles[i][0], p0[1] + handles[i][1])
    p2 = (p3[0] + handles[j][2], p3[1] + handles[j][3])
    return cubic_bezier_point(p0, p1, p2, p3, 0.5)


def nearest_point(p: Point, points: Sequence[Point], max_dist: float) -> int | None:
    best, best_d = None, max_dist
    for i, q in enumerate(points):
        d = math.dist(p, q)
        if d <= best_d:
            best, best_d = i, d
    return best
