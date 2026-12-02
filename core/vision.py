"""Image analysis for the editor (needs OpenCV: `pip install opencv-python`).

- `detect_regions`: find the main surfaces / objects in a picture (the background
  image or a camera frame, as framed by the scene rectangle) as simple polygons, so
  each can become its own shape to fill with effects.
- `union_outline` / `split_outline`: raster-based polygon boolean ops behind the
  toolbar's Merge (2+ shapes -> 1) and Split (cut 1 shape along a line).

Polygons are lists of (x, y). Detection works in the picture's unit space (0..1);
merge / split in canvas units (0..1, with the canvas aspect for a true-scale raster).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import numpy as np

Point = tuple[float, float]
METHODS = ("edges", "brightness", "colors")
METHOD_LABELS = {"edges": "Edges (surfaces separated by contours)",
                 "brightness": "Brightness (light objects on a dark background)",
                 "colors": "Colours (areas of similar colour)"}


def available() -> bool:
    try:
        import cv2  # noqa: F401
        return True
    except ImportError:
        return False


def _cv2():
    try:
        import cv2
    except ImportError as exc:
        raise RuntimeError("This needs OpenCV: pip install opencv-python") from exc
    return cv2


@dataclass
class DetectSettings:
    method: str = "edges"
    sensitivity: float = 0.5      # 0..1: more = more / smaller regions
    min_area: float = 0.004       # fraction of the picture
    max_area: float = 0.7         # bigger regions are the background
    simplify: float = 0.5         # 0..1: polygon simplification (0 = keep detail)
    max_objects: int = 40
    ignore_border: bool = False   # drop regions touching the picture's edge
    invert: bool = False          # brightness: look for dark objects instead

    def __post_init__(self) -> None:
        if self.method not in METHODS:
            raise ValueError(f"unknown detection method {self.method!r}")


def qimage_to_rgb(img) -> np.ndarray:
    """QImage -> HxWx3 uint8 RGB (a copy)."""
    from PySide6.QtGui import QImage
    img = img.convertToFormat(QImage.Format.Format_RGB888)
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    buf = np.frombuffer(bytes(img.constBits())[: bpl * h], dtype=np.uint8).reshape(h, bpl)
    return buf[:, : w * 3].reshape(h, w, 3).copy()


def _working(rgb: np.ndarray, max_side: int = 640) -> np.ndarray:
    cv2 = _cv2()
    h, w = rgb.shape[:2]
    s = max_side / max(h, w)
    if s < 1.0:
        rgb = cv2.resize(rgb, (max(1, int(w * s)), max(1, int(h * s))), interpolation=cv2.INTER_AREA)
    return rgb


def _label_masks(rgb: np.ndarray, st: DetectSettings) -> list[np.ndarray]:
    """Binary uint8 masks, one per candidate region."""
    cv2 = _cv2()
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    s = float(np.clip(st.sensitivity, 0.0, 1.0))
    masks: list[np.ndarray] = []
    if st.method == "edges":
        blur = cv2.GaussianBlur(gray, (5, 5), 0)
        high = 220 - 180 * s
        edges = cv2.Canny(blur, high / 2.5, high)
        k = max(1, int(round(3 - 2 * s)))                 # thicker = closes gaps between edges
        edges = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=k)
        regions = (edges == 0).astype(np.uint8)
        n, labels = cv2.connectedComponents(regions, connectivity=4)
        for i in range(1, n):
            m = (labels == i).astype(np.uint8)
            masks.append(cv2.dilate(m, np.ones((3, 3), np.uint8), iterations=k))   # give back the edge
    elif st.method == "brightness":
        blur = cv2.GaussianBlur(gray, (5, 5), 0)
        otsu, _ = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        t = float(np.clip(otsu + (0.5 - s) * 120, 1, 254))
        mode = cv2.THRESH_BINARY_INV if st.invert else cv2.THRESH_BINARY
        _, bw = cv2.threshold(blur, t, 1, mode)
        bw = cv2.morphologyEx(bw.astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
        n, labels = cv2.connectedComponents(bw, connectivity=8)
        masks = [(labels == i).astype(np.uint8) for i in range(1, n)]
    else:   # colors
        k = 2 + int(round(s * 6))
        lab = cv2.cvtColor(cv2.GaussianBlur(rgb, (5, 5), 0), cv2.COLOR_RGB2LAB)
        data = lab.reshape(-1, 3).astype(np.float32)
        crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 1.0)
        cv2.setRNGSeed(1)
        _c, lbl, _centers = cv2.kmeans(data, k, None, crit, 2, cv2.KMEANS_PP_CENTERS)
        lbl = lbl.reshape(gray.shape)
        for c in range(k):
            m = cv2.morphologyEx((lbl == c).astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
            n, labels = cv2.connectedComponents(m, connectivity=4)
            masks.extend((labels == i).astype(np.uint8) for i in range(1, n))
    return masks


def _mask_polygon(mask: np.ndarray, simplify: float, min_eps_px: float = 1.0) -> list[tuple[float, float]] | None:
    """Biggest outer contour of a mask, simplified, in pixel coordinates."""
    cv2 = _cv2()
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    c = max(contours, key=cv2.contourArea)
    eps = max(min_eps_px, float(np.clip(simplify, 0, 1)) * 0.03 * cv2.arcLength(c, True))
    approx = cv2.approxPolyDP(c, eps, True).reshape(-1, 2)
    if len(approx) < 3:
        return None
    return [(float(x), float(y)) for x, y in approx]


def detect_regions(rgb: np.ndarray, st: DetectSettings | None = None) -> list[list[Point]]:
    """Main regions of the picture as polygons in its unit space (0..1, y down),
    biggest first."""
    cv2 = _cv2()
    st = st or DetectSettings()
    rgb = _working(np.ascontiguousarray(rgb[..., :3]))
    h, w = rgb.shape[:2]
    total = float(w * h)
    found: list[tuple[float, list[Point]]] = []
    for m in _label_masks(rgb, st):
        area = float(m.sum())
        if not (st.min_area * total <= area <= st.max_area * total):
            continue
        if st.ignore_border and (m[0].any() or m[-1].any() or m[:, 0].any() or m[:, -1].any()):
            continue
        poly = _mask_polygon(m, st.simplify)
        if poly is None or abs(cv2.contourArea(np.array(poly, np.float32))) < st.min_area * total * 0.5:
            continue
        found.append((area, [(x / w, y / h) for x, y in poly]))
    found.sort(key=lambda t: -t[0])
    return [p for _a, p in found[: max(1, st.max_objects)]]


def dominant_color(rgb: np.ndarray, polygon: Sequence[Point], k: int = 3) -> tuple[float, float, float]:
    """Predominant colour (r, g, b in 0..1) of the picture inside a unit-space polygon:
    the biggest k-means cluster of its pixels, so highlights / shadows / edges don't
    pull it towards grey like a plain average would."""
    cv2 = _cv2()
    rgb = _working(np.ascontiguousarray(rgb[..., :3]), 320)
    h, w = rgb.shape[:2]
    mask = np.zeros((h, w), np.uint8)
    pts = np.round(np.array([(x * w, y * h) for x, y in polygon]) * 16).astype(np.int32)
    cv2.fillPoly(mask, [pts], 1, cv2.LINE_8, shift=4)
    mask = cv2.erode(mask, np.ones((3, 3), np.uint8))        # skip the border pixels
    px = rgb[mask.astype(bool)]
    if len(px) == 0:
        px = rgb[np.clip(int(polygon[0][1] * h), 0, h - 1), np.clip(int(polygon[0][0] * w), 0, w - 1)][None]
    if len(px) < k * 4:
        c = px.astype(np.float64).mean(axis=0)
    else:
        crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 15, 1.0)
        cv2.setRNGSeed(1)
        _c, labels, centers = cv2.kmeans(px.astype(np.float32), k, None, crit, 1, cv2.KMEANS_PP_CENTERS)
        c = centers[np.bincount(labels.ravel(), minlength=k).argmax()]
    return tuple(float(np.clip(v / 255.0, 0.0, 1.0)) for v in c)


# ---------------------------------------------------------------- merge / split
class _Raster:
    """Canvas-units <-> pixels for a set of outlines (true aspect, `res` px wide bbox)."""

    def __init__(self, outlines: Sequence[Sequence[Point]], canvas: tuple[float, float], res: int,
                 pad: int = 4) -> None:
        cw, ch = canvas
        xs = [p[0] * cw for o in outlines for p in o]
        ys = [p[1] * ch for o in outlines for p in o]
        self.cw, self.ch = cw, ch
        self.x0, self.y0 = min(xs), min(ys)
        span = max(max(xs) - self.x0, max(ys) - self.y0, 1e-9)
        self.k = res / span                            # pixels per canvas pixel
        self.pad = pad
        self.w = int((max(xs) - self.x0) * self.k) + 2 * self.pad + 1
        self.h = int((max(ys) - self.y0) * self.k) + 2 * self.pad + 1

    def to_px(self, pts: Sequence[Point]) -> np.ndarray:
        return np.array([((x * self.cw - self.x0) * self.k + self.pad, (y * self.ch - self.y0) * self.k + self.pad)
                         for x, y in pts], dtype=np.float64)

    def to_canvas(self, pts) -> list[Point]:
        return [(((x - self.pad) / self.k + self.x0) / self.cw, ((y - self.pad) / self.k + self.y0) / self.ch)
                for x, y in pts]

    def fill(self, outline: Sequence[Point]) -> np.ndarray:
        cv2 = _cv2()
        m = np.zeros((self.h, self.w), np.uint8)
        cv2.fillPoly(m, [np.round(self.to_px(outline) * 16).astype(np.int32)], 1, cv2.LINE_8, shift=4)
        return m


def union_outline(outlines: Sequence[Sequence[Point]], canvas: tuple[float, float],
                  res: int = 2000, gap: float = 0.01) -> list[Point] | None:
    """One outline covering all `outlines` (they must overlap or touch; gaps up to
    `gap` x the size are bridged). None if they stay separate pieces."""
    cv2 = _cv2()
    close = max(1, int(round(gap * res / 2)))
    r = _Raster(outlines, canvas, res, pad=close + 4)
    m = np.zeros((r.h, r.w), np.uint8)
    for o in outlines:
        m |= r.fill(o)
    for size in (0, close):                      # as they are first, then bridging small gaps
        if size:
            k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * size + 1, 2 * size + 1))
            merged = cv2.morphologyEx(m, cv2.MORPH_CLOSE, k)
        else:
            merged = m
        n, _ = cv2.connectedComponents(merged, connectivity=8)
        if n - 1 == 1:
            poly = _mask_polygon(merged, 0.0, min_eps_px=res / 1000)
            return r.to_canvas(poly) if poly else None
    return None


def split_outline(outline: Sequence[Point], a: Point, b: Point, canvas: tuple[float, float],
                  res: int = 2000) -> list[list[Point]]:
    """Cut `outline` along the segment a-b (extended a little past both ends). Returns
    the pieces (just the original if the line doesn't cross it)."""
    cv2 = _cv2()
    r = _Raster([outline], canvas, res)          # the cut line may run off the raster: clipped
    m = r.fill(outline)
    pa, pb = r.to_px([a, b])
    d = pb - pa
    if np.hypot(*d) < 1e-9:
        return [list(outline)]
    d = d / np.hypot(*d) * 6
    cut = np.zeros_like(m)
    cv2.line(cut, tuple(np.round(pa - d).astype(int)), tuple(np.round(pb + d).astype(int)), 1, 2)
    n, labels = cv2.connectedComponents(m & (1 - cut), connectivity=4)
    if n - 1 < 2:
        return [list(outline)]
    pieces = []
    for i in range(1, n):
        piece = (labels == i).astype(np.uint8)
        if piece.sum() < 0.0005 * m.sum():
            continue                                            # crumbs along the cut
        piece = cv2.dilate(piece, np.ones((3, 3), np.uint8)) & m   # close the cut seam
        poly = _mask_polygon(piece, 0.0, min_eps_px=res / 1000)
        if poly:
            pieces.append(r.to_canvas(poly))
    return pieces if len(pieces) >= 2 else [list(outline)]
