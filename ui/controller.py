"""Editing state that sits on top of the project model and drives the UI.

Holds the current sequence, selection, active tool and group, and emits Qt
signals so the Layers panel, canvas and effects panel stay in sync. Shape
mutations go through here so undo and change notification are centralised.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from PySide6.QtCore import QObject, Signal

from vmapper.core.analysis import AudioAnalyzer
from vmapper.core.audio import SequenceAudio, TimelineAudio
from vmapper.core.geometry import Point, bbox, circle_bezier, edge_midpoint, regular_polygon
from vmapper.core.media import MediaLibrary
from vmapper.core.model import Group, Map, Project, Sequence, Shape


@dataclass
class UndoStack:
    """Snapshot-based undo/redo of whole-project JSON states."""
    _undo: list = field(default_factory=list)
    _redo: list = field(default_factory=list)
    limit: int = 100

    def record(self, snapshot: dict) -> None:
        """Push the state that existed *before* a change; clears redo."""
        self._undo.append(snapshot)
        del self._undo[: max(0, len(self._undo) - self.limit)]
        self._redo.clear()

    def undo(self, current: dict) -> dict | None:
        if not self._undo:
            return None
        self._redo.append(current)
        return self._undo.pop()

    def redo(self, current: dict) -> dict | None:
        if not self._redo:
            return None
        self._undo.append(current)
        return self._redo.pop()

    def clear(self) -> None:
        self._undo.clear()
        self._redo.clear()

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)


TOOLS = ("select", "rectangle", "ellipse", "triangle", "pen", "grid")


class SceneController(QObject):
    projectChanged = Signal()
    sequencesChanged = Signal()          # sequences / grid / tabs changed (Sequencer)
    sequenceChanged = Signal(str)
    shapesChanged = Signal()           # geometry/visibility/order changed
    selectionChanged = Signal()
    groupChanged = Signal()
    toolChanged = Signal(str)
    historyChanged = Signal()          # undo/redo availability changed

    def __init__(self, project: Project | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._project = project or Project.new()
        self._sequence_id = next(iter(self._project.sequences))
        self._active_group_id = self.sequence.groups[0].id
        self._selection: set[str] = set()
        self._tool = "select"
        self._undo = UndoStack()
        self._coalescing = False       # suppress snapshots during a continuous drag
        self.media = MediaLibrary()
        self.timeline_audio = TimelineAudio(lambda: self._project)
        self.projectChanged.connect(self.timeline_audio.reload)
        self.sequence_audio = SequenceAudio(lambda: self._project)
        self.projectChanged.connect(self.sequence_audio.reload)
        self.audio_analyzer = AudioAnalyzer(lambda: self._project, self.timeline_audio, self.sequence_audio)
        # Any structural change (disabling a Media effect, deleting its shape, loading a
        # different project, undo/redo) can orphan a camera/video/Syphon/NDI source; GC it
        # from both signals so every path that touches shapes or swaps the project is covered.
        self.shapesChanged.connect(self._gc_media)
        self.projectChanged.connect(self._gc_media)

    def _gc_media(self) -> None:
        referenced = {
            state.media_id
            for m in self._project.maps.values()
            for shape in m.shapes.values()
            for state in shape.effects.values()
            if state.enabled and state.media_id
        }
        self.media.gc(referenced)

    # ---- undo/redo ------------------------------------------------------
    def begin_change(self) -> None:
        """Record the current project state before a mutation (unless coalescing)."""
        if self._coalescing:
            return
        self._undo.record(self._project.to_json())
        self.historyChanged.emit()

    def begin_coalesced(self) -> None:
        """Start a drag: record once, then suppress further snapshots until end."""
        if not self._coalescing:
            self.begin_change()
            self._coalescing = True

    def end_coalesced(self) -> None:
        self._coalescing = False

    def can_undo(self) -> bool:
        return self._undo.can_undo()

    def can_redo(self) -> bool:
        return self._undo.can_redo()

    def undo(self) -> None:
        snap = self._undo.undo(self._project.to_json())
        if snap is not None:
            self._reload(snap)

    def redo(self) -> None:
        snap = self._undo.redo(self._project.to_json())
        if snap is not None:
            self._reload(snap)

    def _reload(self, snapshot: dict) -> None:
        self._project = Project.from_json(snapshot)
        if self._sequence_id not in self._project.sequences:
            self._sequence_id = next(iter(self._project.sequences))
        if not any(g.id == self._active_group_id for g in self.sequence.groups):
            self._active_group_id = self.sequence.groups[0].id
        self._selection &= set(self.map.shapes)
        self.projectChanged.emit()
        self.sequenceChanged.emit(self._sequence_id)
        self.shapesChanged.emit()
        self.selectionChanged.emit()
        self.historyChanged.emit()

    # ---- accessors ------------------------------------------------------
    @property
    def project(self) -> Project:
        return self._project

    @property
    def sequence(self) -> Sequence:
        return self._project.sequences[self._sequence_id]

    @property
    def sequence_id(self) -> str:
        return self._sequence_id

    @property
    def map(self) -> Map:
        return self._project.maps[self.sequence.map_id]

    @property
    def active_group(self) -> Group:
        return self.sequence.group(self._active_group_id)

    @property
    def selection(self) -> set[str]:
        return set(self._selection)

    @property
    def tool(self) -> str:
        return self._tool

    # ---- project / sequence --------------------------------------------
    def set_project(self, project: Project) -> None:
        self._project = project
        self._sequence_id = next(iter(project.sequences))
        self._active_group_id = self.sequence.groups[0].id
        self._selection.clear()
        self._undo.clear()
        self._coalescing = False
        self.historyChanged.emit()
        self.projectChanged.emit()
        self.sequenceChanged.emit(self._sequence_id)
        self.selectionChanged.emit()

    def set_sequence(self, sid: str) -> None:
        if sid not in self._project.sequences or sid == self._sequence_id:
            return
        self._sequence_id = sid
        if not any(g.id == self._active_group_id for g in self.sequence.groups):
            self._active_group_id = self.sequence.groups[0].id
        self._selection.clear()
        self.sequenceChanged.emit(sid)
        self.selectionChanged.emit()

    # ---- sequencer (tiles, tabs) -----------------------------------------
    def _sequences_changed(self) -> None:
        self.sequencesChanged.emit()
        self.shapesChanged.emit()          # tiles + timeline cues repaint

    def new_sequence_at(self, coord: tuple[int, int], blank: bool = False) -> Sequence:
        """New sequence in an empty cell of the current tab; it becomes the edited one.
        It starts as a copy of the sequence being edited (objects, groups, effects,
        transition, audio...), unless `blank`."""
        self.begin_change()
        if blank:
            seq = self._project.add_sequence(coord=coord)
        else:
            seq = self._project.clone_sequence_data(self.sequence.to_json(), self._project.next_sequence_name(),
                                                    coord=coord)
        self.set_sequence(seq.id)
        self._sequences_changed()
        return seq

    def duplicate_sequence(self, sid: str) -> Sequence:
        self.begin_change()
        seq = self._project.duplicate_sequence(sid)
        self._sequences_changed()
        return seq

    def delete_sequence(self, sid: str) -> bool:
        """Remove a sequence (never the last one). False if refused."""
        if sid not in self._project.sequences or len(self._project.sequences) <= 1:
            return False
        self.begin_change()
        if sid == self._sequence_id:
            self.set_sequence(next(s for s in self._project.sequences if s != sid))
        self._project.remove_sequence(sid)
        self._sequences_changed()
        return True

    def paste_sequence(self, data: dict, coord: tuple[int, int]) -> Sequence:
        """Paste a copied sequence (its JSON) as a new, independent sequence into an empty cell."""
        self.begin_change()
        seq = self._project.clone_sequence_data(data, data.get("name") or self._project.next_sequence_name(),
                                                coord=coord)
        self._sequences_changed()
        return seq

    def move_sequence(self, sid: str, coord: tuple[int, int]) -> None:
        """Move a tile to a cell of the current tab (swapping with whatever is there);
        from another tab it simply moves over (cut & paste between tabs)."""
        src = self._project.grid_of(sid)
        dst = self._project.grid
        if src is None:
            return
        self.begin_change()
        if src is dst:
            src.swap(src.coord_of(sid), coord)
        else:
            other = dst.cells.get(coord)
            old = src.coord_of(sid)
            del src.cells[old]
            if other is not None:
                del dst.cells[coord]
                src.cells[old] = other
            dst.cells[coord] = sid
        self._sequences_changed()

    def set_draft(self, sid: str, draft: bool) -> None:
        self.begin_change()
        self._project.sequences[sid].draft = draft
        self._sequences_changed()

    def grid_edit(self, op: str, index: int) -> bool:
        """insert_row / insert_column / delete_row / delete_column on the current tab.
        Deleting is refused unless that row/column is empty (never deletes sequences)."""
        g = self._project.grid
        if op == "delete_row" and (g.rows <= 1 or any(r == index for r, _ in g.cells)):
            return False
        if op == "delete_column" and (g.cols <= 1 or any(c == index for _, c in g.cells)):
            return False
        self.begin_change()
        getattr(g, op)(index)
        self._sequences_changed()
        return True

    def add_tab(self) -> None:
        self.begin_change()
        self._project.add_grid()
        self._project.active_grid = len(self._project.grids) - 1
        self._sequences_changed()

    def set_tab(self, index: int) -> None:
        if 0 <= index < len(self._project.grids) and index != self._project.active_grid:
            self._project.active_grid = index
            self._sequences_changed()

    def rename_tab(self, index: int, name: str) -> None:
        self.begin_change()
        self._project.grids[index].name = name
        self._sequences_changed()

    def remove_tab(self, index: int) -> bool:
        """Only an empty tab can be removed, and never the last one."""
        grids = self._project.grids
        if len(grids) <= 1 or grids[index].cells:
            return False
        self.begin_change()
        del grids[index]
        self._project.active_grid = min(self._project.active_grid, len(grids) - 1)
        self._sequences_changed()
        return True

    # ---- tool / group ---------------------------------------------------
    def set_tool(self, tool: str) -> None:
        if tool not in TOOLS:
            raise ValueError(tool)
        self._tool = tool
        self.toolChanged.emit(tool)

    def set_active_group(self, gid: str) -> None:
        self._active_group_id = gid
        self.groupChanged.emit()

    def add_group(self, name: str | None = None) -> Group:
        self.begin_change()
        g = self.sequence.add_group(name)
        self._active_group_id = g.id
        self.shapesChanged.emit()
        self.groupChanged.emit()
        return g

    def remove_group(self, gid: str) -> None:
        groups = self.sequence.groups
        if len(groups) <= 1:
            return
        self.begin_change()
        shapes = [s for g in groups if g.id == gid for s in g.shape_ids]
        for sid in shapes:
            self.map.shapes.pop(sid, None)
        self.sequence.groups = [g for g in groups if g.id != gid]
        if self._active_group_id == gid:
            self._active_group_id = self.sequence.groups[0].id
        self._selection -= set(shapes)
        self.shapesChanged.emit()
        self.groupChanged.emit()
        self.selectionChanged.emit()

    # ---- shapes ---------------------------------------------------------
    def add_shape_points(self, points: list[Point], kind: str = "polygon") -> Shape:
        self.begin_change()
        shape = self.map.add_shape(points, kind=kind)
        self.active_group.shape_ids.append(shape.id)
        self._selection = {shape.id}
        self.shapesChanged.emit()
        self.selectionChanged.emit()
        return shape

    def add_primitive(self, tool: str, cx: float, cy: float, radius: float = 0.18) -> Shape:
        aspect = self._project.canvas[0] / self._project.canvas[1]
        if tool == "rectangle":
            w = radius / aspect
            pts = [(cx - w, cy - radius), (cx + w, cy - radius), (cx + w, cy + radius), (cx - w, cy + radius)]
            return self.add_shape_points(pts, "polygon")
        if tool == "ellipse":
            # 4 real points + symmetric bezier handles (circle_bezier), not a dense
            # many-sided polygon: matches the reference app (a circle starts with
            # just 4 draggable points) while still rendering smoothly, since the
            # curve pipeline (tessellate_outline) already supports bezier corners.
            points, handles = circle_bezier(cx, cy, radius / aspect, radius)
            shape = self.add_shape_points(points, "ellipse")
            shape.tangent_mode = ["symmetric"] * 4
            shape.handles = handles
            self.shapesChanged.emit()
            return shape
        if tool == "triangle":
            return self.add_shape_points(regular_polygon(cx, cy, radius, 3, aspect=aspect), "polygon")
        if tool == "grid":
            w = radius / aspect
            pts = [(cx - w, cy - radius), (cx + w, cy - radius), (cx + w, cy + radius), (cx - w, cy + radius)]
            return self.add_shape_points(pts, "grid")
        raise ValueError(tool)

    def move_shape(self, shape_id: str, dx: float, dy: float) -> None:
        self.map.shapes[shape_id].translate(dx, dy)
        self.shapesChanged.emit()

    def move_point(self, shape_id: str, index: int, pos: Point) -> None:
        self.map.set_point(shape_id, index, pos)
        self.shapesChanged.emit()

    def weld_points(self, a: tuple[str, int], b: tuple[str, int]) -> None:
        """Glue point `a` (just dragged) onto point `b` (drop target, different shape):
        snaps `a` exactly onto `b`'s position and keeps them together afterwards."""
        self.begin_change()
        self.map.weld(a, b)
        self.map.set_point(*b, self.map.shapes[b[0]].points[b[1]])   # re-propagate to the new group
        self.shapesChanged.emit()

    def set_tangent_mode(self, shape_id: str, index: int, mode: str) -> None:
        self.begin_change()
        self.map.shapes[shape_id].set_tangent_mode(index, mode)
        self.shapesChanged.emit()

    def insert_point_at_edge(self, shape_id: str, edge_index: int) -> int:
        """Turn a displayed edge-midpoint handle into a real point, at its current
        position along the actual rendered edge (straight or bezier -- see
        `geometry.edge_midpoint`). Returns the new point's index so the caller (a
        drag that started on the midpoint handle) can immediately continue
        dragging it, rather than needing a separate click afterwards."""
        self.begin_change()
        shape = self.map.shapes[shape_id]
        mid = edge_midpoint(shape.points, shape.tangent_mode, shape.handles, edge_index)
        new_index = edge_index + 1
        shape.insert_point(new_index, mid)
        self.shapesChanged.emit()
        return new_index

    # ---- Properties panel: position / size / material -------------------
    def set_shape_rect(self, shape_id: str, x: float, y: float, w: float, h: float) -> None:
        """Rescale/reposition every point (and bezier handle, so curves keep their
        shape) to match a new bounding box -- the Properties panel's X/Y/W/H
        fields. A zero-size source bbox (a single-point degenerate shape) is
        guarded against rather than dividing by zero."""
        self.begin_change()
        shape = self.map.shapes[shape_id]
        x0, y0, x1, y1 = bbox(shape.points)
        ow, oh = max(x1 - x0, 1e-9), max(y1 - y0, 1e-9)
        sx, sy = w / ow, h / oh
        shape.points = [((px - x0) * sx + x, (py - y0) * sy + y) for px, py in shape.points]
        shape.handles = [[hx * sx, hy * sy, ix * sx, iy * sy] for hx, hy, ix, iy in shape.handles]
        if shape.center is not None:
            cx, cy = shape.center
            shape.center = ((cx - x0) * sx + x, (cy - y0) * sy + y)
        self.shapesChanged.emit()

    def set_shape_center(self, shape_id: str, cx: float, cy: float) -> None:
        self.begin_change()
        self.map.shapes[shape_id].center = (cx, cy)
        self.shapesChanged.emit()

    def reset_shape_position(self, shape_id: str) -> None:
        """Clear the custom centre override (Properties panel "Reset position"),
        back to the shape's automatic area centroid."""
        self.begin_change()
        self.map.shapes[shape_id].center = None
        self.shapesChanged.emit()

    def set_shape_material(self, shape_id: str, name: str | None) -> None:
        self.begin_change()
        self.map.shapes[shape_id].material_name = name
        self.shapesChanged.emit()

    def set_shape_material_params(self, shape_id: str, *, size: float | None = None,
                                  weight: float | None = None, roughness: float | None = None,
                                  finish: str | None = None) -> None:
        shape = self.map.shapes[shape_id]
        if size is not None:
            shape.material_size = size
        if weight is not None:
            shape.material_weight = weight
        if roughness is not None:
            shape.material_roughness = roughness
        if finish is not None:
            shape.material_finish = finish
        self.shapesChanged.emit()

    def set_shape_render_mode(self, shape_id: str, mode: str) -> None:
        self.begin_change()
        self.map.shapes[shape_id].render_mode = mode
        self.shapesChanged.emit()

    def move_handle(self, shape_id: str, index: int, which: str, dx: float, dy: float) -> None:
        """Drag a bezier handle; `which` is 'out' or 'in'. Wrap calls in
        begin_coalesced()/end_coalesced() so a whole drag is one undo step."""
        shape = self.map.shapes[shape_id]
        if which == "out":
            shape.set_handle_out(index, dx, dy)
        elif which == "in":
            shape.set_handle_in(index, dx, dy)
        else:
            raise ValueError(which)
        self.shapesChanged.emit()

    def delete_selection(self) -> None:
        if not self._selection:
            return
        self.begin_change()
        for sid in self._selection:
            self._project.remove_shape(self.map.id, sid)
        self._selection.clear()
        self.shapesChanged.emit()
        self.selectionChanged.emit()

    # ---- selection ------------------------------------------------------
    def set_selection(self, ids: set[str]) -> None:
        self._selection = set(ids)
        self.selectionChanged.emit()

    def toggle_selection(self, sid: str) -> None:
        self._selection ^= {sid}
        self.selectionChanged.emit()

    def select_shape(self, sid: str, additive: bool = False) -> None:
        if additive:
            self._selection.add(sid)
        else:
            self._selection = {sid}
        g = self.sequence.group_of_shape(sid)
        if g is not None:
            self._active_group_id = g.id
            self.groupChanged.emit()
        self.selectionChanged.emit()

    def clear_selection(self) -> None:
        if self._selection:
            self._selection.clear()
            self.selectionChanged.emit()
