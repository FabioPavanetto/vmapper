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


def grid_vertices(points: Sequence[Point], rows: int, cols: int) -> list[float]:
    """Triangle list for a Shape with kind == "grid": the quad `points` (4 corners,
    TL, TR, BR, BL -- same order `rectangle()` produces) subdivided into rows x cols
    cells by bilinear interpolation, 2 triangles per cell.

    Per-vertex attributes follow the same 8-float layout as `fan_vertices()` so every
    existing effect shader keeps working unchanged:
      - u, v: the cell's parametric position across the quad (0..1), which doubles as
        the bbox-normalised uv used elsewhere since the 4 corners *are* the quad's
        parametric corners.
      - r: 0 at the quad's centre -> 1 at its outer edge (distance-to-nearest-edge in
        (u, v) space), so border/structure effects still trace the *outer* silhouette
        rather than each cell.
      - s, e, t: perimeter/edge/triangle-index are approximated ((u+v)/2, a neutral
        0.5, and a linear triangle index) rather than walked exactly like a fan's,
        since a grid has no single outline to walk; snake/structure.strokes effects
        that lean on those will look plausible but not pixel-identical to a polygon.
    """
    if len(points) != 4 or rows < 1 or cols < 1:
        return fan_vertices(points)
    p00, p10, p11, p01 = points   # TL, TR, BR, BL

    def bilinear(u: float, v: float) -> Point:
        x = ((1 - u) * (1 - v) * p00[0] + u * (1 - v) * p10[0]
            + u * v * p11[0] + (1 - u) * v * p01[0])
        y = ((1 - u) * (1 - v) * p00[1] + u * (1 - v) * p10[1]
            + u * v * p11[1] + (1 - u) * v * p01[1])
        return (x, y)

    tri_count = max(rows * cols * 2, 1)
    out: list[float] = []
    idx = 0

    def vert(u: float, v: float, tnorm: float) -> None:
        x, y = bilinear(u, v)
        r = max(0.0, min(1.0, 1.0 - 2.0 * min(u, 1.0 - u, v, 1.0 - v)))
        out.extend((x, y, u, v, r, (u + v) / 2.0, 0.5, tnorm))

    for ri in range(rows):
        v0, v1 = ri / rows, (ri + 1) / rows
        for ci in range(cols):
            u0, u1 = ci / cols, (ci + 1) / cols
            t0, t1 = idx / tri_count, (idx + 1) / tri_count
            idx += 2
            vert(u0, v0, t0); vert(u1, v0, t0); vert(u1, v1, t0)
            vert(u0, v0, t1); vert(u1, v1, t1); vert(u0, v1, t1)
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


def nearest_point(p: Point, points: Sequence[Point], max_dist: float) -> int | None:
    best, best_d = None, max_dist
    for i, q in enumerate(points):
        d = math.dist(p, q)
        if d <= best_d:
            best, best_d = i, d
    return best
