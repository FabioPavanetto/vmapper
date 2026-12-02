"""Project data model (maps, shapes, sequences, groups, effects, grid) + JSON I/O.

Structure follows the reconstructed reference model (docs/HEAVYM_FUNCTIONAL_SPEC.md):
a Map owns Shapes; a Sequence uses one Map and owns Groups; a Group references
shapes of that map and carries per-category effect state.
"""
from __future__ import annotations

import itertools
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import math

from vmapper.core.anim import AnimParam
from vmapper.core.geometry import TANGENT_MODES, Point, centroid, grid_point_count, resample_grid_points

FORMAT = "vmapper-project"
VERSION = 1
_ids = itertools.count(1)


def new_id(prefix: str) -> str:
    return f"{prefix}{next(_ids)}"


def _bump_ids(existing: list[str]) -> None:
    global _ids
    nums = [int("".join(ch for ch in i if ch.isdigit()) or 0) for i in existing]
    start = max(nums, default=0) + 1
    current = next(_ids)
    _ids = itertools.count(max(start, current))


# ---------------------------------------------------------------- effects
@dataclass
class CategoryState:
    """Effect category state on a shape: enabled flag, chosen effect, params per effect.

    `instances`/`inner_offset` back the universal "Duplications" group seen in the
    reference app on every effect category: the shape is drawn `instances` times,
    each one scaled a bit further towards the shape's centre, down to
    `inner_offset` (1.0 = all instances the same size, i.e. no visible effect) at
    the innermost copy -- a cheap way to get concentric/nested repeats of border,
    structure, etc. without a per-effect-shader feature.
    """
    enabled: bool = False
    effect: str = ""
    params: dict[str, dict[str, AnimParam]] = field(default_factory=dict)  # effect id -> name -> param
    media_id: str | None = None   # for sampler effects (media.texture)
    instances: int = 1            # Duplications > Number
    inner_offset: float = 0.5     # Duplications > Inner Offset (0..1, scale of the innermost copy)

    def to_json(self) -> dict:
        d = {"enabled": self.enabled, "effect": self.effect,
             "params": {e: {n: p.to_json() for n, p in ps.items()} for e, ps in self.params.items()},
             "instances": self.instances, "innerOffset": self.inner_offset}
        if self.media_id is not None:
            d["media"] = self.media_id
        return d

    @classmethod
    def from_json(cls, d: dict) -> "CategoryState":
        return cls(d.get("enabled", False), d.get("effect", ""),
                   {e: {n: AnimParam.from_json(p) for n, p in ps.items()} for e, ps in d.get("params", {}).items()},
                   d.get("media"), int(d.get("instances", 1)), float(d.get("innerOffset", 0.5)))


# ---------------------------------------------------------------- shapes / maps
@dataclass
class Shape:
    id: str
    name: str
    points: list[Point]
    kind: str = "polygon"          # polygon | ellipse | grid
    center: Point | None = None    # None = automatic centroid
    locked: bool = False
    visible: bool = True
    mask: bool = False
    effects: dict[str, CategoryState] = field(default_factory=dict)   # category -> state (per shape)
    tangent_mode: list[str] = field(default_factory=list)   # per point: corner | symmetric | asymmetric
    handles: list[list[float]] = field(default_factory=list)  # per point: [out_dx, out_dy, in_dx, in_dy]
    grid_rows: int = 3   # kind == "grid" only: subdivisions of the 4-corner quad
    grid_cols: int = 4
    # "3D Texture" (Properties panel): a material from `render/materials/<name>/`
    # (see `vmapper.ui.materials`) draped over the shape. `material_name` is None
    # for "(none)". Rendering this is not wired up yet -- stored and editable, but
    # every shape still renders through its normal effect categories only; see
    # PYTHON_REWRITE_PLAN.md for the deferred GPU work.
    material_name: str | None = None
    material_size: float = 25.0        # tiling scale, 0..100 (reference app's range)
    material_weight: float = 100.0     # blend/intensity, 0..100
    material_roughness: float = 50.0   # 0..100
    material_finish: str = "matte"     # "matte" | "metallic"
    render_mode: str = "fast"          # "fast" | "accurate" (Properties panel > Rendering > Mode)

    def __post_init__(self) -> None:
        if (self.kind == "grid" and len(self.points) == 4
                and grid_point_count(self.grid_rows, self.grid_cols) != 4):
            self._upgrade_legacy_grid_points(self.grid_rows, self.grid_cols)
        self._sync_tangents()

    def _sync_tangents(self) -> None:
        n = len(self.points)
        while len(self.tangent_mode) < n:
            self.tangent_mode.append("corner")
        del self.tangent_mode[n:]
        while len(self.handles) < n:
            self.handles.append([0.0, 0.0, 0.0, 0.0])
        del self.handles[n:]

    def category(self, key: str) -> CategoryState:
        return self.effects.setdefault(key, CategoryState())

    def effective_center(self) -> Point:
        return self.center if self.center is not None else centroid(self.points)

    def has_curve_at(self, index: int) -> bool:
        return self.tangent_mode[index] != "corner"

    def set_tangent_mode(self, index: int, mode: str) -> None:
        if mode not in TANGENT_MODES:
            raise ValueError(f"unknown tangent mode {mode!r}")
        was_flat = self.tangent_mode[index] == "corner" and self.handles[index] == [0.0, 0.0, 0.0, 0.0]
        self.tangent_mode[index] = mode
        if mode == "corner":
            self.handles[index] = [0.0, 0.0, 0.0, 0.0]
        elif was_flat:
            self._seed_handle(index)       # give a visible, draggable default along the local tangent
        elif mode == "symmetric":
            self.handles[index][2] = -self.handles[index][0]
            self.handles[index][3] = -self.handles[index][1]

    def _seed_handle(self, index: int) -> None:
        n = len(self.points)
        prev, nxt = self.points[(index - 1) % n], self.points[(index + 1) % n]
        if self.kind == "grid" and n == grid_point_count(self.grid_rows, self.grid_cols):
            # a grid point's neighbours are along its grid lines, not the next list entry
            from vmapper.core.geometry import grid_handle_roles, grid_neighbour
            d_out, d_in = grid_handle_roles(self.grid_rows, self.grid_cols, index)
            a = grid_neighbour(self.grid_rows, self.grid_cols, index, d_in)
            b = grid_neighbour(self.grid_rows, self.grid_cols, index, d_out)
            p = self.points[index]
            prev = self.points[a] if a is not None else p
            nxt = self.points[b] if b is not None else p
        dx, dy = nxt[0] - prev[0], nxt[1] - prev[1]
        length = math.hypot(dx, dy)
        if length < 1e-9:
            return
        scale = length * 0.15
        ux, uy = dx / length * scale, dy / length * scale
        self.handles[index] = [ux, uy, -ux, -uy]

    def set_handle_out(self, index: int, dx: float, dy: float) -> None:
        h = self.handles[index]
        h[0], h[1] = dx, dy
        if self.tangent_mode[index] == "symmetric":
            h[2], h[3] = -dx, -dy

    def set_handle_in(self, index: int, dx: float, dy: float) -> None:
        h = self.handles[index]
        h[2], h[3] = dx, dy
        if self.tangent_mode[index] == "symmetric":
            h[0], h[1] = -dx, -dy

    def resize_grid(self, new_rows: int, new_cols: int) -> None:
        """Resample a `kind == "grid"` shape's point grid to a new rows x cols
        subdivision, bilinearly sampling the CURRENT -- possibly already-warped
        -- grid so existing edits are preserved as closely as possible instead
        of resetting to a flat quad. A no-op field update for any other kind
        (grid_rows/grid_cols just sit there unused, same as before)."""
        if self.kind != "grid":
            self.grid_rows, self.grid_cols = new_rows, new_cols
            return
        if len(self.points) == grid_point_count(self.grid_rows, self.grid_cols):
            self.points = resample_grid_points(self.points, self.grid_rows, self.grid_cols,
                                               new_rows, new_cols)
        else:
            self._upgrade_legacy_grid_points(new_rows, new_cols)
        if (new_rows, new_cols) != (self.grid_rows, self.grid_cols):
            # point indices changed meaning: per-point curve settings no longer line up
            self.tangent_mode = []
            self.handles = []
        self.grid_rows, self.grid_cols = new_rows, new_cols
        self._sync_tangents()

    def _upgrade_legacy_grid_points(self, rows: int, cols: int) -> None:
        """A `kind == "grid"` shape saved before the full-point-grid rework only
        has its 4 outer corners (TL, TR, BR, BL -- the old `rectangle()` winding
        order). Expand them into a proper (rows+1)x(cols+1) grid via
        `resample_grid_points()`'s 1x1-grid case, so old projects keep
        rendering as a subdivided grid instead of silently degrading to
        `fan_vertices()`'s flat-quad fallback."""
        if len(self.points) != 4:
            return
        tl, tr, br, bl = self.points
        self.points = resample_grid_points([tl, tr, bl, br], 1, 1, rows, cols)

    def insert_point(self, index: int, point: Point, tangent_mode: str = "corner") -> None:
        """Insert a new point *before* `index` (so `index == len(points)` appends),
        shifting `tangent_mode`/`handles` along with it -- used to turn a displayed
        edge midpoint into a real, draggable point. Unlike `_sync_tangents()` (which
        only pads/truncates at the *end*, for a points list resized some other way),
        this keeps every other point's tangent/handle correctly aligned to its own
        point after the insertion."""
        if tangent_mode not in TANGENT_MODES:
            raise ValueError(f"unknown tangent mode {tangent_mode!r}")
        self.points.insert(index, point)
        self.tangent_mode.insert(index, tangent_mode)
        self.handles.insert(index, [0.0, 0.0, 0.0, 0.0])

    def translate(self, dx: float, dy: float) -> None:
        self.points = [(x + dx, y + dy) for x, y in self.points]
        if self.center is not None:
            self.center = (self.center[0] + dx, self.center[1] + dy)

    def to_json(self) -> dict:
        d = {"id": self.id, "name": self.name, "kind": self.kind, "points": [list(p) for p in self.points],
             "locked": self.locked, "visible": self.visible, "mask": self.mask,
             "effects": {k: v.to_json() for k, v in self.effects.items()},
             "tangentMode": list(self.tangent_mode), "handles": [list(h) for h in self.handles],
             "gridRows": self.grid_rows, "gridCols": self.grid_cols,
             "materialName": self.material_name, "materialSize": self.material_size,
             "materialWeight": self.material_weight, "materialRoughness": self.material_roughness,
             "materialFinish": self.material_finish, "renderMode": self.render_mode}
        if self.center is not None:
            d["center"] = list(self.center)
        return d

    @classmethod
    def from_json(cls, d: dict) -> "Shape":
        modes = d.get("tangentMode", [])
        for m in modes:
            if m not in TANGENT_MODES:
                raise ValueError(f"unknown tangent mode {m!r}")
        s = cls(d["id"], d["name"], [tuple(p) for p in d["points"]], d.get("kind", "polygon"),
                tuple(d["center"]) if d.get("center") else None, d.get("locked", False),
                d.get("visible", True), d.get("mask", False), tangent_mode=list(modes),
                handles=[list(h) for h in d.get("handles", [])],
                grid_rows=int(d.get("gridRows", 3)), grid_cols=int(d.get("gridCols", 4)),
                material_name=d.get("materialName"), material_size=float(d.get("materialSize", 25.0)),
                material_weight=float(d.get("materialWeight", 100.0)),
                material_roughness=float(d.get("materialRoughness", 50.0)),
                material_finish=d.get("materialFinish", "matte"),
                render_mode=d.get("renderMode", "fast"))
        s.effects = {k: CategoryState.from_json(v) for k, v in d.get("effects", {}).items()}
        s._sync_tangents()
        return s


PointKey = tuple[str, int]   # (shape_id, point index)


@dataclass
class Map:
    id: str
    name: str
    shapes: dict[str, Shape] = field(default_factory=dict)
    # "Glue" groups: sets of (shape_id, point index) across *different* shapes that must
    # stay coincident. Dragging one welded point in the editor moves every point in its
    # group; it does not resist dragging a whole shape (that would need a constraint
    # solver, out of scope here) -- it only keeps individually-dragged points together.
    welds: list[set[PointKey]] = field(default_factory=list)

    def add_shape(self, points: list[Point], name: str | None = None, kind: str = "polygon") -> Shape:
        sid = new_id("shape")
        s = Shape(sid, name or f"Face {len(self.shapes) + 1}", list(points), kind)
        self.shapes[sid] = s
        return s

    # ---- point welding ---------------------------------------------------
    def weld_group_of(self, key: PointKey) -> set[PointKey] | None:
        for grp in self.welds:
            if key in grp:
                return grp
        return None

    def weld(self, a: PointKey, b: PointKey) -> None:
        """Glue point `a` to point `b` (must be on different shapes); merges their
        existing weld groups if either point was already glued to others."""
        if a[0] == b[0]:
            return
        ga, gb = self.weld_group_of(a), self.weld_group_of(b)
        if ga is not None and ga is gb:
            return
        merged = (ga or {a}) | (gb or {b})
        self.welds = [g for g in self.welds if g is not ga and g is not gb]
        self.welds.append(merged)

    def unweld(self, key: PointKey) -> None:
        grp = self.weld_group_of(key)
        if grp is None:
            return
        grp.discard(key)
        if len(grp) < 2:
            self.welds.remove(grp)

    def set_point(self, shape_id: str, index: int, pos: Point) -> None:
        """Move one shape's point, propagating the same position to every point
        welded to it (on other shapes)."""
        self.shapes[shape_id].points[index] = pos
        grp = self.weld_group_of((shape_id, index))
        if grp is None:
            return
        for sid, idx in grp:
            if (sid, idx) == (shape_id, index):
                continue
            shape = self.shapes.get(sid)
            if shape is not None and idx < len(shape.points):
                shape.points[idx] = pos

    def _drop_shape_welds(self, shape_id: str) -> None:
        self.welds = [{(s, i) for s, i in grp if s != shape_id} for grp in self.welds]
        self.welds = [g for g in self.welds if len(g) >= 2]

    def to_json(self) -> dict:
        return {"id": self.id, "name": self.name, "shapes": [s.to_json() for s in self.shapes.values()],
                "welds": [[[s, i] for s, i in grp] for grp in self.welds]}

    @classmethod
    def from_json(cls, d: dict) -> "Map":
        m = cls(d["id"], d["name"])
        for sd in d.get("shapes", []):
            s = Shape.from_json(sd)
            m.shapes[s.id] = s
        m.welds = [{(s, i) for s, i in grp} for grp in d.get("welds", [])]
        return m


# ---------------------------------------------------------------- groups
BLEND_MODES = ("normal", "add", "multiply", "screen")


@dataclass
class Group:
    id: str
    name: str
    color: str = "#ff7f00"
    shape_ids: list[str] = field(default_factory=list)
    visible: bool = True
    locked: bool = False
    folded: bool = False
    blend_mode: str = "normal"
    opacity: AnimParam = field(default_factory=lambda: AnimParam(1.0, minimum=0.0, maximum=1.0))

    def to_json(self) -> dict:
        return {"id": self.id, "name": self.name, "color": self.color, "shapes": list(self.shape_ids),
                "visible": self.visible, "locked": self.locked, "folded": self.folded,
                "blendMode": self.blend_mode, "opacity": self.opacity.to_json()}

    @classmethod
    def from_json(cls, d: dict) -> "Group":
        if d.get("blendMode", "normal") not in BLEND_MODES:
            raise ValueError(f"unknown blend mode {d.get('blendMode')}")
        return cls(d["id"], d["name"], d.get("color", "#ff7f00"), list(d.get("shapes", [])),
                   d.get("visible", True), d.get("locked", False), d.get("folded", False),
                   d.get("blendMode", "normal"), AnimParam.from_json(d.get("opacity", {"value": 1.0}), 0.0, 1.0))


# ---------------------------------------------------------------- sequences / grid
@dataclass
class Sequence:
    id: str
    name: str
    map_id: str
    color: str = "#ffb000"
    comment: str = ""
    groups: list[Group] = field(default_factory=list)   # bottom -> top draw order
    transition: str = "fade"
    transition_duration: float = 0.2                     # seconds (UI default 0.20 s)
    draft: bool = False
    audio: str | None = None                             # file played while this sequence is displayed
    # adjustable transition parameters, per transition id: {"wipe_left": {"smoothness": [0.2]}}
    # (kept per id so switching transitions back and forth keeps the earlier settings)
    transition_params: dict[str, dict[str, list[float]]] = field(default_factory=dict)
    # group contents this sequence had on its OTHER maps ({map id: {group id: shape ids}}),
    # so switching the sequence to another map and back restores its groups
    map_groups: dict[str, dict[str, list[str]]] = field(default_factory=dict)

    def switch_map(self, map_id: str) -> None:
        if map_id == self.map_id:
            return
        self.map_groups[self.map_id] = {g.id: list(g.shape_ids) for g in self.groups}
        stored = self.map_groups.pop(map_id, {})
        for g in self.groups:
            g.shape_ids = list(stored.get(g.id, []))
        self.map_id = map_id

    def group(self, gid: str) -> Group:
        for g in self.groups:
            if g.id == gid:
                return g
        raise KeyError(gid)

    def add_group(self, name: str | None = None) -> Group:
        g = Group(new_id("group"), name or f"Group {len(self.groups) + 1}")
        self.groups.append(g)
        return g

    def group_of_shape(self, shape_id: str) -> Group | None:
        for g in self.groups:
            if shape_id in g.shape_ids:
                return g
        return None

    def move_shapes_to_group(self, shape_ids: list[str], gid: str) -> None:
        target = self.group(gid)
        for g in self.groups:
            g.shape_ids = [s for s in g.shape_ids if s not in shape_ids]
        target.shape_ids.extend(s for s in shape_ids if s not in target.shape_ids)

    def move_group(self, gid: str, delta: int) -> None:
        i = [g.id for g in self.groups].index(gid)
        j = max(0, min(len(self.groups) - 1, i + delta))
        self.groups.insert(j, self.groups.pop(i))

    def to_json(self) -> dict:
        return {"id": self.id, "name": self.name, "map": self.map_id, "color": self.color,
                "comment": self.comment, "groups": [g.to_json() for g in self.groups],
                "transition": self.transition, "transitionDuration": self.transition_duration,
                "draft": self.draft, "audio": self.audio,
                "transitionParams": {t: {k: list(v) for k, v in ps.items()}
                                     for t, ps in self.transition_params.items() if ps},
                "mapGroups": {m: {g: list(ids) for g, ids in gs.items()} for m, gs in self.map_groups.items()}}

    @classmethod
    def from_json(cls, d: dict) -> "Sequence":
        return cls(d["id"], d["name"], d["map"], d.get("color", "#ffb000"), d.get("comment", ""),
                   [Group.from_json(g) for g in d.get("groups", [])],
                   {"cut": "none"}.get(d.get("transition", "fade"), d.get("transition", "fade")),
                   float(d.get("transitionDuration", 0.2)), d.get("draft", False), d.get("audio"),
                   {t: {k: [float(x) for x in (v if isinstance(v, list) else [v])] for k, v in ps.items()}
                    for t, ps in (d.get("transitionParams") or {}).items()},
                   {m: {g: list(ids) for g, ids in gs.items()} for m, gs in (d.get("mapGroups") or {}).items()})


@dataclass
class SequencesGrid:
    id: str
    name: str = "Tab 1"
    rows: int = 2
    cols: int = 9
    cells: dict[tuple[int, int], str] = field(default_factory=dict)   # (row, col) -> sequence id

    def coord_of(self, sid: str) -> tuple[int, int] | None:
        for c, s in self.cells.items():
            if s == sid:
                return c
        return None

    def first_empty(self) -> tuple[int, int]:
        for r in range(self.rows):
            for c in range(self.cols):
                if (r, c) not in self.cells:
                    return (r, c)
        self.insert_row(self.rows)
        return (self.rows - 1, 0)

    def next_empty_after(self, coord: tuple[int, int] | None) -> tuple[int, int]:
        """First free cell after `coord` in reading order (wrapping), adding a row if full."""
        cells = [(r, c) for r in range(self.rows) for c in range(self.cols)]
        start = cells.index(coord) + 1 if coord in cells else 0
        for cell in cells[start:] + cells[:start]:
            if cell not in self.cells:
                return cell
        return self.first_empty()

    def place(self, sid: str, coord: tuple[int, int]) -> None:
        r, c = coord
        if not (0 <= r < self.rows and 0 <= c < self.cols):
            raise IndexError(coord)
        if coord in self.cells:
            raise ValueError(f"cell {coord} occupied")
        old = self.coord_of(sid)
        if old is not None:
            del self.cells[old]
        self.cells[coord] = sid

    def swap(self, a: tuple[int, int], b: tuple[int, int]) -> None:
        va, vb = self.cells.pop(a, None), self.cells.pop(b, None)
        if va is not None:
            self.cells[b] = va
        if vb is not None:
            self.cells[a] = vb

    def insert_row(self, index: int) -> None:
        self.cells = {((r + 1) if r >= index else r, c): s for (r, c), s in self.cells.items()}
        self.rows += 1

    def insert_column(self, index: int) -> None:
        self.cells = {(r, (c + 1) if c >= index else c): s for (r, c), s in self.cells.items()}
        self.cols += 1

    def delete_row(self, index: int) -> list[str]:
        removed = [s for (r, _), s in self.cells.items() if r == index]
        self.cells = {((r - 1) if r > index else r, c): s for (r, c), s in self.cells.items() if r != index}
        self.rows = max(1, self.rows - 1)
        return removed

    def delete_column(self, index: int) -> list[str]:
        removed = [s for (_, c), s in self.cells.items() if c == index]
        self.cells = {(r, (c - 1) if c > index else c): s for (r, c), s in self.cells.items() if c != index}
        self.cols = max(1, self.cols - 1)
        return removed

    def ordered(self) -> list[str]:
        """Sequence ids in reading order (row-major) – autopilot LeftToRight order."""
        return [self.cells[k] for k in sorted(self.cells)]

    def to_json(self) -> dict:
        return {"id": self.id, "name": self.name, "rows": self.rows, "cols": self.cols,
                "cells": [[r, c, s] for (r, c), s in sorted(self.cells.items())]}

    @classmethod
    def from_json(cls, d: dict) -> "SequencesGrid":
        return cls(d["id"], d.get("name", "Grid"), d.get("rows", 2), d.get("cols", 9),
                   {(r, c): s for r, c, s in d.get("cells", [])})


# ---------------------------------------------------------------- output warp
@dataclass
class OutputWarp:
    """Editable warp grid for the projector output.

    A (rows+1) x (cols+1) lattice of destination points in normalised output
    space (0..1, y down). Each point also carries its source uv (fixed, uniform
    grid). Moving destination points warps the rendered scene; soft-edge values
    feather the four edges. An identity warp maps the grid to the full output.
    """
    rows: int = 1
    cols: int = 1
    points: list[list[float]] = field(default_factory=list)   # flat [x,y] per vertex, row-major
    soft_edge: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)  # L,R,T,B (0..0.5)
    soft_gamma: float = 1.0

    def __post_init__(self) -> None:
        if not self.points:
            self.reset()

    def reset(self) -> None:
        self.points = []
        for r in range(self.rows + 1):
            for c in range(self.cols + 1):
                self.points.append([c / self.cols, r / self.rows])

    def index(self, r: int, c: int) -> int:
        return r * (self.cols + 1) + c

    def dest(self, r: int, c: int) -> tuple[float, float]:
        p = self.points[self.index(r, c)]
        return (p[0], p[1])

    def set_dest(self, r: int, c: int, x: float, y: float) -> None:
        self.points[self.index(r, c)] = [x, y]

    def source(self, r: int, c: int) -> tuple[float, float]:
        return (c / self.cols, r / self.rows)

    def resize(self, rows: int, cols: int) -> None:
        self.rows, self.cols = max(1, rows), max(1, cols)
        self.reset()

    def to_json(self) -> dict:
        return {"rows": self.rows, "cols": self.cols, "points": self.points,
                "softEdge": list(self.soft_edge), "softGamma": self.soft_gamma}

    @classmethod
    def from_json(cls, d: dict) -> "OutputWarp":
        w = cls(d.get("rows", 1), d.get("cols", 1), [list(p) for p in d.get("points", [])],
                tuple(d.get("softEdge", (0, 0, 0, 0))), float(d.get("softGamma", 1.0)))
        expected = (w.rows + 1) * (w.cols + 1)
        if len(w.points) != expected:
            w.reset()
        return w


# ---------------------------------------------------------------- timeline
CUE_ACTIONS = ("PlaySequence", "Pause", "Stop", "JumpToCue", "None")
CUE_TRIGGERS = ("Instant", "Manual")
DEFAULT_CUE_COLOR = "#ffb000"
JUMP_TO_START = "start"    # JumpToCue target meaning "00:00.000" rather than another cue


@dataclass
class Cue:
    id: str
    timestamp: float                      # seconds
    action: str = "PlaySequence"
    sequence_id: str | None = None
    jump_cue_id: str | None = None
    trigger: str = "Instant"
    name: str = ""
    color: str | None = None              # None = automatic: a Play cue shows its sequence's colour
    duration: float = 0.0                 # seconds; PlaySequence only. 0 = stays until another cue
                                          # takes over (old behaviour); >0 auto-blackouts when it elapses.

    def __post_init__(self) -> None:
        if self.action not in CUE_ACTIONS:
            raise ValueError(self.action)
        if self.trigger not in CUE_TRIGGERS:
            raise ValueError(self.trigger)
        if self.duration < 0:
            raise ValueError("duration must be >= 0")

    def is_active(self, project: "Project") -> bool:
        """False when the object this cue targets was deleted: it then only acts as a
        marker until the target comes back or the action is changed."""
        if self.action == "PlaySequence" and self.sequence_id is not None:
            return self.sequence_id in project.sequences
        if self.action == "JumpToCue" and self.jump_cue_id != JUMP_TO_START:
            return any(c.id == self.jump_cue_id for c in project.cues)
        return True

    def display_color(self, project: "Project") -> str:
        """Colour drawn on the timeline: the cue's own colour if one was picked, otherwise
        (for a Play cue) the colour of the sequence it plays, so tiles and cues match."""
        if self.color:
            return self.color
        if self.action == "PlaySequence" and self.sequence_id in project.sequences:
            return project.sequences[self.sequence_id].color
        return DEFAULT_CUE_COLOR

    def to_json(self) -> dict:
        return {"id": self.id, "t": self.timestamp, "action": self.action, "sequence": self.sequence_id,
                "jumpCue": self.jump_cue_id, "trigger": self.trigger, "name": self.name, "color": self.color,
                "duration": self.duration}

    @classmethod
    def from_json(cls, d: dict) -> "Cue":
        color = d.get("color")
        if color == DEFAULT_CUE_COLOR:
            color = None      # older files stored the default explicitly: treat it as automatic
        return cls(d["id"], float(d["t"]), d.get("action", "PlaySequence"), d.get("sequence"),
                   d.get("jumpCue"), d.get("trigger", "Instant"), d.get("name", ""), color,
                   float(d.get("duration", 0.0)))


# ---------------------------------------------------------------- project
@dataclass
class AudioAnalysisSettings:
    """Audio Analysis module: which frequency ranges (Hz) feed the Bass / Mid / High
    levels that parameters can react to, and how loud each is scaled."""
    enabled: bool = False
    gain: float = 1.0                                  # global gain (panel slider)
    bass: tuple[float, float] = (20.0, 250.0)
    mid: tuple[float, float] = (250.0, 2500.0)
    high: tuple[float, float] = (2500.0, 12000.0)
    band_gains: tuple[float, float, float] = (1.0, 1.0, 1.0)

    def to_json(self) -> dict:
        return {"enabled": self.enabled, "gain": self.gain, "bass": list(self.bass),
                "mid": list(self.mid), "high": list(self.high), "bandGains": list(self.band_gains)}

    @classmethod
    def from_json(cls, d: dict) -> "AudioAnalysisSettings":
        base = cls()
        def pair(key, default):
            v = d.get(key, default)
            return (float(v[0]), float(v[1]))
        return cls(bool(d.get("enabled", False)), float(d.get("gain", 1.0)),
                   pair("bass", base.bass), pair("mid", base.mid), pair("high", base.high),
                   tuple(float(x) for x in d.get("bandGains", base.band_gains)))


@dataclass
class AutoPilotSettings:
    active: bool = False
    trigger: str = "Duration"          # Duration | Source
    direction: str = "LeftToRight"     # LeftToRight | Random
    loop: bool = True
    uses_time: bool = False            # False -> beats
    duration_ms: int = 4000
    duration_beats: float = 16.0
    source_mode: str = "First"         # Source trigger: First (any source ends) | Last (all ended)
    follow_playback: bool = True       # Sequencer scrolls to keep the played sequence in view

    def to_json(self) -> dict:
        return dict(active=self.active, trigger=self.trigger, direction=self.direction, loop=self.loop,
                    usesTime=self.uses_time, durationMs=self.duration_ms, durationBeats=self.duration_beats,
                    sourceMode=self.source_mode, followPlayback=self.follow_playback)

    @classmethod
    def from_json(cls, d: dict) -> "AutoPilotSettings":
        return cls(d.get("active", False), d.get("trigger", "Duration"), d.get("direction", "LeftToRight"),
                   d.get("loop", True), d.get("usesTime", False), int(d.get("durationMs", 4000)),
                   float(d.get("durationBeats", 16.0)), d.get("sourceMode", "First"),
                   bool(d.get("followPlayback", True)))


@dataclass
class MasterShaderSlot:
    """One entry in the Output's Master Shaders chain: a full-frame post-processing
    effect applied after every sequence is composited, independent of which one is
    playing (reference app: Output > "+ Master Shaders"). `params` holds plain
    floats (not AnimParam) -- keeping this simple for the first pass; the effect's
    own default is used for anything not overridden."""
    effect_id: str
    enabled: bool = True
    params: dict[str, float] = field(default_factory=dict)

    def to_json(self) -> dict:
        return {"effect": self.effect_id, "enabled": self.enabled, "params": dict(self.params)}

    @classmethod
    def from_json(cls, d: dict) -> "MasterShaderSlot":
        return cls(d["effect"], d.get("enabled", True), dict(d.get("params", {})))


BG_IMAGE_FITS = ("width", "height", "expand", "custom")


MEDIA_KINDS = ("image", "video", "camera", "syphon", "ndi")
VIDEO_EXTS = (".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm")
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp")


@dataclass
class MediaItem:
    """One entry of the project's media library (File > Import Media, or picked in the
    Sources panel). `path` is the file for image/video, the device id / server / source
    name for camera / syphon / ndi."""
    id: str
    kind: str
    path: str
    name: str = ""

    @staticmethod
    def kind_for_file(path: str) -> str | None:
        low = path.lower()
        if low.endswith(VIDEO_EXTS):
            return "video"
        if low.endswith(IMAGE_EXTS):
            return "image"
        return None

    def to_json(self) -> dict:
        return {"id": self.id, "kind": self.kind, "path": self.path, "name": self.name}

    @classmethod
    def from_json(cls, d: dict) -> "MediaItem":
        return cls(d["id"], d.get("kind", "image"), d.get("path", ""), d.get("name", ""))


@dataclass
class SceneRect:
    """The real-world area (width x height in cm) the objects are mapped onto, shown as a
    guide rectangle in the editor. `corners` (TL, TR, BR, BL in canvas 0..1 coords) start
    as a rectangle with the right proportions and can be dragged into any quad --
    deforming the objects inside with it."""
    width_cm: float = 300.0
    height_cm: float = 200.0
    corners: list[Point] = field(default_factory=list)
    visible: bool = True
    clip_output: bool = True        # the projection shows only what is inside the rectangle
    cm_per_px: float | None = None  # real-world scale: cm per canvas pixel (sizes follow resizing)

    def ensure(self, canvas: tuple[int, int]) -> "SceneRect":
        if len(self.corners) != 4:
            from vmapper.core.geometry import fit_scene_rect
            self.corners = fit_scene_rect(self.width_cm, self.height_cm, canvas)
            self.cm_per_px = None
        if not self.cm_per_px:
            self.calibrate(canvas)
        return self

    def measure_px(self, canvas: tuple[int, int]) -> tuple[float, float]:
        """(width, height) of the quad in canvas pixels: the mean of its top/bottom and
        left/right edge lengths (exact for a rectangle, sensible for a deformed quad)."""
        cw, ch = canvas
        p = [(x * cw, y * ch) for x, y in self.corners]

        def d(a, b):
            return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5
        return (d(p[0], p[1]) + d(p[3], p[2])) / 2, (d(p[0], p[3]) + d(p[1], p[2])) / 2

    def calibrate(self, canvas: tuple[int, int]) -> None:
        """Fix the cm-per-pixel scale from the current size in cm and the current corners."""
        w_px, h_px = self.measure_px(canvas)
        self.cm_per_px = self.width_cm / w_px if w_px > 1e-9 else None

    def update_size_from_corners(self, canvas: tuple[int, int]) -> None:
        """After the corners moved: the size in cm follows, at the calibrated scale."""
        if not self.cm_per_px:
            self.calibrate(canvas)
            return
        w_px, h_px = self.measure_px(canvas)
        self.width_cm = round(w_px * self.cm_per_px, 1)
        self.height_cm = round(h_px * self.cm_per_px, 1)

    def to_json(self) -> dict:
        return {"widthCm": self.width_cm, "heightCm": self.height_cm,
                "corners": [list(c) for c in self.corners], "visible": self.visible,
                "clipOutput": self.clip_output, "cmPerPx": self.cm_per_px}

    @classmethod
    def from_json(cls, d: dict) -> "SceneRect":
        corners = [tuple(map(float, c)) for c in d.get("corners", [])]
        return cls(float(d.get("widthCm", 300.0)), float(d.get("heightCm", 200.0)),
                   corners if len(corners) == 4 else [], bool(d.get("visible", True)),
                   bool(d.get("clipOutput", True)),
                   float(d["cmPerPx"]) if d.get("cmPerPx") else None)


@dataclass
class BackgroundImage:
    """View > Show Image / Image Settings...: a reference photo -- or a live camera
    (`source == "camera"`) -- traced over in the editor (never rendered to the
    output). It is placed INSIDE the scene rectangle and follows its deformation, so
    zooming / distorting the rectangle frames the picture on the real surface.

    - "width"/"height": scaled to the rectangle's width/height, aspect kept, centred.
    - "expand": stretched to fill the rectangle exactly, aspect ignored.
    - "custom": a fixed size/position in the rectangle's pixels (0,0 = its corner).
    """
    visible: bool = False
    path: str | None = None
    fit: str = "width"
    custom_w: float = 0.0
    custom_h: float = 0.0
    custom_x: float = 0.0
    custom_y: float = 0.0
    opacity: float = 1.0
    source: str = "image"             # "image" (path) | "camera" (camera_id)
    camera_id: str = ""               # QCameraDevice.id(); "" = the default camera

    def __post_init__(self) -> None:
        if self.fit not in BG_IMAGE_FITS:
            raise ValueError(f"unknown background image fit {self.fit!r}")
        if self.source not in ("image", "camera"):
            raise ValueError(f"unknown background source {self.source!r}")

    @property
    def has_content(self) -> bool:
        return self.source == "camera" or bool(self.path)

    def to_json(self) -> dict:
        return {"visible": self.visible, "path": self.path, "fit": self.fit,
                "customW": self.custom_w, "customH": self.custom_h,
                "customX": self.custom_x, "customY": self.custom_y, "opacity": self.opacity,
                "source": self.source, "cameraId": self.camera_id}

    @classmethod
    def from_json(cls, d: dict) -> "BackgroundImage":
        return cls(d.get("visible", False), d.get("path"), d.get("fit", "width"),
                   float(d.get("customW", 0.0)), float(d.get("customH", 0.0)),
                   float(d.get("customX", 0.0)), float(d.get("customY", 0.0)),
                   float(d.get("opacity", 1.0)), d.get("source", "image"), d.get("cameraId", ""))


@dataclass
class Project:
    canvas: tuple[int, int] = (1920, 1080)
    maps: dict[str, Map] = field(default_factory=dict)
    sequences: dict[str, Sequence] = field(default_factory=dict)
    # Sequencer tabs: each tab is its own grid of sequences (a sequence lives in exactly one)
    grids: list[SequencesGrid] = field(default_factory=lambda: [SequencesGrid(new_id("grid"))])
    active_grid: int = 0
    cues: list[Cue] = field(default_factory=list)
    timeline_duration: float = 600.0
    timeline_audio: str | None = None       # path of the audio file placed on the Timeline
    timeline_audio_offset: float = 0.0      # seconds: "Start audio at"
    timeline_pause_opacity: float | None = None   # master opacity while the timeline is paused (None = unchanged)
    autopilot: AutoPilotSettings = field(default_factory=AutoPilotSettings)
    audio_analysis: AudioAnalysisSettings = field(default_factory=AudioAnalysisSettings)
    bpm: float = 120.0
    master_opacity: float = 1.0
    warp: OutputWarp = field(default_factory=OutputWarp)
    # Output Setup overlay toggles (reference app's Output > Overlay / Setup dialog).
    # Defaults follow the reference: cursor shown by default (you're usually still
    # positioning things), geometry/selection/test-card overlays off by default.
    output_show_cursor: bool = True
    output_show_geometry: bool = False
    output_show_selection_highlight: bool = False
    show_test_card: bool = False
    bg_image: BackgroundImage = field(default_factory=BackgroundImage)
    scene_rect: SceneRect = field(default_factory=SceneRect)
    master_shaders: list[MasterShaderSlot] = field(default_factory=list)
    media: dict[str, MediaItem] = field(default_factory=dict)       # media library

    # ---- factories -------------------------------------------------------
    @classmethod
    def new(cls) -> "Project":
        p = cls()
        m = Map(new_id("map"), "Map 1")
        p.maps[m.id] = m
        p.add_sequence("Seq 1", m.id)
        return p

    # ---- sequencer tabs ------------------------------------------------------
    @property
    def grid(self) -> SequencesGrid:
        """The grid of the Sequencer tab currently shown."""
        self.active_grid = min(max(self.active_grid, 0), len(self.grids) - 1)
        return self.grids[self.active_grid]

    @grid.setter
    def grid(self, g: SequencesGrid) -> None:
        self.grids[self.active_grid] = g

    def grid_of(self, sid: str) -> SequencesGrid | None:
        return next((g for g in self.grids if g.coord_of(sid) is not None), None)

    def add_grid(self, name: str | None = None) -> SequencesGrid:
        g = SequencesGrid(new_id("grid"), name or f"Tab {len(self.grids) + 1}")
        self.grids.append(g)
        return g

    def add_sequence(self, name: str | None = None, map_id: str | None = None,
                     coord: tuple[int, int] | None = None) -> Sequence:
        map_id = map_id or next(iter(self.maps))
        s = Sequence(new_id("seq"), name or f"Seq {len(self.sequences) + 1}", map_id)
        s.add_group("Group 1")
        self.sequences[s.id] = s
        self.grid.place(s.id, coord or self.grid.first_empty())
        return s

    def clone_sequence_data(self, data: dict, name: str, grid: "SequencesGrid | None" = None,
                            coord: tuple[int, int] | None = None) -> Sequence:
        """New sequence copying everything in `data` (a Sequence.to_json()): groups and their
        settings, transition, audio, AND its objects -- every shape is cloned (new id, same
        geometry, effects, material...) so the copy can be edited without touching the
        original. Welds between cloned shapes are cloned too. Shapes no longer in the map
        are skipped."""
        data = dict(data)
        data["id"] = new_id("seq")
        data["name"] = name
        data["draft"] = False
        data["mapGroups"] = {}          # other maps' shapes are not cloned: start clean there
        if data.get("map") not in self.maps:
            data["map"] = next(iter(self.maps))
        m = self.maps[data["map"]]
        mapping: dict[str, str] = {}
        groups = []
        for g in data.get("groups", []):
            g = dict(g, id=new_id("group"))
            new_ids = []
            for shid in g.get("shapes", []):
                src = m.shapes.get(shid)
                if src is None:
                    continue
                if shid not in mapping:
                    clone = Shape.from_json(dict(src.to_json(), id=new_id("shape")))
                    m.shapes[clone.id] = clone
                    mapping[shid] = clone.id
                new_ids.append(mapping[shid])
            g["shapes"] = new_ids
            groups.append(g)
        data["groups"] = groups
        for weld in list(m.welds):
            copied = {(mapping[sh], i) for sh, i in weld if sh in mapping}
            if len(copied) >= 2:
                m.welds.append(copied)
        seq = Sequence.from_json(data)
        if not seq.groups:
            seq.add_group("Group 1")
        self.sequences[seq.id] = seq
        grid = grid or self.grid
        grid.place(seq.id, coord if coord is not None else grid.first_empty())
        return seq

    def add_map(self, name: str | None = None) -> Map:
        names = {m.name for m in self.maps.values()}
        n = len(self.maps) + 1
        while f"Map {n}" in names:
            n += 1
        m = Map(new_id("map"), name or f"Map {n}")
        self.maps[m.id] = m
        return m

    def map_in_use(self, map_id: str) -> bool:
        return any(s.map_id == map_id for s in self.sequences.values())

    def next_sequence_name(self) -> str:
        names = {s.name for s in self.sequences.values()}
        n = len(self.sequences) + 1
        while f"Seq {n}" in names:
            n += 1
        return f"Seq {n}"

    def duplicate_sequence(self, sid: str) -> Sequence:
        src = self.sequences[sid]
        grid = self.grid_of(sid) or self.grid
        return self.clone_sequence_data(src.to_json(), f"{src.name} copy", grid,
                                        grid.next_empty_after(grid.coord_of(sid)))

    def remove_sequence(self, sid: str) -> None:
        self.sequences.pop(sid)
        g = self.grid_of(sid)
        if g is not None:
            del g.cells[g.coord_of(sid)]
        # cues that played it are kept: they become inactive markers (Cue.is_active)

    def remove_shape(self, map_id: str, shape_id: str) -> None:
        self.maps[map_id].shapes.pop(shape_id)
        self.maps[map_id]._drop_shape_welds(shape_id)
        for s in self.sequences.values():
            if s.map_id == map_id:
                for g in s.groups:
                    if shape_id in g.shape_ids:
                        g.shape_ids.remove(shape_id)

    # ---- I/O ---------------------------------------------------------------
    def to_json(self) -> dict:
        return {"format": FORMAT, "version": VERSION, "canvas": list(self.canvas),
                "maps": [m.to_json() for m in self.maps.values()],
                "sequences": [s.to_json() for s in self.sequences.values()],
                "grids": [g.to_json() for g in self.grids], "activeGrid": self.active_grid, "cues": [c.to_json() for c in self.cues],
                "timelineDuration": self.timeline_duration, "timelineAudio": self.timeline_audio,
                "timelineAudioOffset": self.timeline_audio_offset,
                "timelinePauseOpacity": self.timeline_pause_opacity, "autopilot": self.autopilot.to_json(),
                "audioAnalysis": self.audio_analysis.to_json(),
                "bpm": self.bpm, "masterOpacity": self.master_opacity, "warp": self.warp.to_json(),
                "outputShowCursor": self.output_show_cursor, "outputShowGeometry": self.output_show_geometry,
                "outputShowSelectionHighlight": self.output_show_selection_highlight,
                "showTestCard": self.show_test_card, "bgImage": self.bg_image.to_json(),
                "sceneRect": self.scene_rect.to_json(),
                "masterShaders": [s.to_json() for s in self.master_shaders],
                "media": [m.to_json() for m in self.media.values()]}

    @classmethod
    def from_json(cls, d: dict) -> "Project":
        if d.get("format") != FORMAT:
            raise ValueError("not a vmapper project")
        if int(d.get("version", 0)) > VERSION:
            raise ValueError(f"project version {d.get('version')} is newer than supported {VERSION}")
        p = cls(tuple(d.get("canvas", (1920, 1080))))
        for md in d.get("maps", []):
            m = Map.from_json(md)
            p.maps[m.id] = m
        for sd in d.get("sequences", []):
            s = Sequence.from_json(sd)
            if s.map_id not in p.maps:
                raise ValueError(f"sequence {s.id} references unknown map {s.map_id}")
            p.sequences[s.id] = s
        if d.get("grids"):
            p.grids = [SequencesGrid.from_json(g) for g in d["grids"]]
        elif "grid" in d:                                   # files from before Sequencer tabs
            p.grids = [SequencesGrid.from_json(d["grid"])]
        p.active_grid = int(d.get("activeGrid", 0))
        p.cues = [Cue.from_json(c) for c in d.get("cues", [])]
        p.timeline_duration = float(d.get("timelineDuration", 600.0))
        p.timeline_audio = d.get("timelineAudio")
        p.timeline_audio_offset = float(d.get("timelineAudioOffset", 0.0))
        po = d.get("timelinePauseOpacity")
        p.timeline_pause_opacity = None if po is None else float(po)
        p.autopilot = AutoPilotSettings.from_json(d.get("autopilot", {}))
        p.audio_analysis = AudioAnalysisSettings.from_json(d.get("audioAnalysis", {}))
        p.bpm = float(d.get("bpm", 120.0))
        p.master_opacity = float(d.get("masterOpacity", 1.0))
        if "warp" in d:
            p.warp = OutputWarp.from_json(d["warp"])
        p.output_show_cursor = bool(d.get("outputShowCursor", True))
        p.output_show_geometry = bool(d.get("outputShowGeometry", False))
        p.output_show_selection_highlight = bool(d.get("outputShowSelectionHighlight", False))
        p.show_test_card = bool(d.get("showTestCard", False))
        p.bg_image = BackgroundImage.from_json(d.get("bgImage", {}))
        p.scene_rect = SceneRect.from_json(d.get("sceneRect", {}))
        p.master_shaders = [MasterShaderSlot.from_json(s) for s in d.get("masterShaders", [])]
        p.media = {m.id: m for m in (MediaItem.from_json(x) for x in d.get("media", []))}
        all_ids = list(p.maps) + list(p.sequences) + [g.id for s in p.sequences.values() for g in s.groups] + \
            [sh for m in p.maps.values() for sh in m.shapes] + [c.id for c in p.cues] + [g.id for g in p.grids] + list(p.media)
        _bump_ids(all_ids)
        return p

    def save(self, path: Path, backup: bool = True, keep: int = 10) -> None:
        import datetime
        path = Path(path)
        if backup and path.exists():
            bdir = path.parent / "Backups"
            bdir.mkdir(exist_ok=True)
            stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            (bdir / f"{path.stem}_previousSave_{stamp}{path.suffix}").write_bytes(path.read_bytes())
            backups = sorted(bdir.glob(f"{path.stem}_previousSave_*{path.suffix}"))
            for old in backups[:-keep]:
                old.unlink()
        tmp = Path(str(path) + ".tmp")
        tmp.write_text(json.dumps(self.to_json(), indent=1))
        tmp.replace(path)

    def autosave(self, path: Path, keep: int = 5) -> Path:
        """Write a timestamped autosave next to the project; returns the file path."""
        import datetime
        path = Path(path)
        bdir = path.parent / "Backups"
        bdir.mkdir(exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        out = bdir / f"{path.stem}_autoSave_{stamp}{path.suffix}"
        out.write_text(json.dumps(self.to_json(), indent=1))
        autos = sorted(bdir.glob(f"{path.stem}_autoSave_*{path.suffix}"))
        for old in autos[:-keep]:
            old.unlink()
        return out

    @classmethod
    def load(cls, path: Path) -> "Project":
        return cls.from_json(json.loads(Path(path).read_text()))
