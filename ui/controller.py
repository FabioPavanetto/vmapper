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
    mapsChanged = Signal()               # maps added / renamed / removed / switched
    mediaLibraryChanged = Signal()       # media library items added / removed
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
        self._source_failed: dict[str, float] = {}   # media id -> when a live source last failed to open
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
        # (re)load the sources of library items that are in use -- e.g. after opening a
        # project or undo: the library keeps the file paths, the sources are runtime only
        for mid in referenced:
            self.media_source(mid)

    # ---- media library -----------------------------------------------------------
    def media_source(self, mid: str | None):
        """The live source for a library item, created on first use (None if unknown)."""
        if not mid:
            return None
        src = self.media.get(mid)
        if src is not None:
            return src
        item = self._project.media.get(mid)
        if item is None:
            return None
        if item.kind in ("ndi", "syphon", "camera"):
            # live sources can be offline (sender not running): don't retry on every frame
            import time as _t
            now = _t.monotonic()
            if now - self._source_failed.get(mid, -1e9) < LIVE_RETRY_S:
                return None
        src = _make_source(item)
        if src is not None:
            self._source_failed.pop(mid, None)
            self.media.add(mid, src)
        elif item.kind in ("ndi", "syphon", "camera"):
            import time as _t
            self._source_failed[mid] = _t.monotonic()
        return src

    def add_media_item(self, kind: str, path: str, name: str | None = None) -> str:
        """Add to the library (reusing an existing item for the same kind + path)."""
        from pathlib import Path as _P
        from vmapper.core.model import MediaItem, new_id
        for mid, item in self._project.media.items():
            if item.kind == kind and item.path == path:
                return mid
        mid = new_id("media")
        self._project.media[mid] = MediaItem(mid, kind, path, name or _P(path).name or kind)
        self.mediaLibraryChanged.emit()
        return mid

    def import_media_files(self, paths) -> list[str]:
        """File > Import Media: put image / video files in the library."""
        from vmapper.core.model import MediaItem
        self.begin_change()
        ids = []
        for path in paths:
            kind = MediaItem.kind_for_file(str(path))
            if kind is not None:
                ids.append(self.add_media_item(kind, str(path)))
        return ids

    def assign_media(self, state, mid: str) -> None:
        """Show library item `mid` on a shape's Media category."""
        self.begin_change()
        state.media_id = mid
        state.enabled = True                 # picking content implies showing it
        self.media_source(mid)
        self.shapesChanged.emit()

    def media_in_use(self, mid: str) -> bool:
        return any(st.media_id == mid for m in self._project.maps.values()
                   for sh in m.shapes.values() for st in sh.effects.values())

    def remove_media_item(self, mid: str) -> bool:
        """Drop an unused item from the library."""
        if mid not in self._project.media or self.media_in_use(mid):
            return False
        self.begin_change()
        del self._project.media[mid]
        self.media.remove(mid)
        self.mediaLibraryChanged.emit()
        return True

    # ---- collect media ---------------------------------------------------------------
    def media_files(self) -> list[str]:
        """Every existing file the project uses: library images / videos, the Timeline
        audio, the sequences' audio and the background image (deduplicated, in order)."""
        from pathlib import Path as _P
        p = self._project
        paths = [it.path for it in p.media.values() if it.kind in ("image", "video")]
        paths.append(p.timeline_audio)
        paths.extend(s.audio for s in p.sequences.values())
        paths.append(p.bg_image.path)
        out: list[str] = []
        for path in paths:
            if path and path not in out and _P(path).is_file():
                out.append(path)
        return out

    def collect_media(self, dest) -> tuple[int, int]:
        """File > Collect Media Files: copy every used file into `dest` and point the project
        at the copies (one undo step), so the project folder can be moved to another machine.
        Returns (files copied, files that could not be copied)."""
        import shutil
        from pathlib import Path as _P
        dest = _P(dest)
        dest.mkdir(parents=True, exist_ok=True)
        files = self.media_files()
        mapping: dict[str, str] = {}
        failed = 0
        taken: set[str] = set()
        for src in files:
            s = _P(src)
            target = dest / s.name
            if s.resolve().parent == dest.resolve():          # already collected
                mapping[src] = str(s)
                taken.add(s.name)
                continue
            n = 1
            # two different files with the same name: "clip.mp4", "clip-2.mp4", ...
            while target.name in taken or (target.exists() and not _same_file(target, s)):
                n += 1
                target = dest / f"{s.stem}-{n}{s.suffix}"
            try:
                if not target.exists():
                    shutil.copy2(s, target)
            except OSError:
                failed += 1
                continue
            taken.add(target.name)
            mapping[src] = str(target)
        collected = len(mapping)
        mapping = {a: b for a, b in mapping.items() if a != b}
        if not mapping:
            return collected, failed           # nothing to rewire (already collected)
        self.begin_change()
        p = self._project
        for mid, it in p.media.items():
            if it.path in mapping:
                it.path = mapping[it.path]
                self.media.remove(mid)                  # reload from the copy
        if p.timeline_audio in mapping:
            p.timeline_audio = mapping[p.timeline_audio]
        for s in p.sequences.values():
            if s.audio in mapping:
                s.audio = mapping[s.audio]
        if p.bg_image.path in mapping:
            p.bg_image.path = mapping[p.bg_image.path]
        self._gc_media()
        self.timeline_audio.reload()
        self.sequence_audio.reload()
        self.mediaLibraryChanged.emit()
        self.shapesChanged.emit()
        return collected, failed

    # ---- map files -------------------------------------------------------------------
    def export_map(self, map_id: str, path) -> None:
        """Save one map (its shapes + welds) as a .vmmap file."""
        import json
        from pathlib import Path as _P
        m = self._project.maps[map_id]
        used = {st.media_id for sh in m.shapes.values() for st in sh.effects.values() if st.media_id}
        data = {"format": MAP_FORMAT, "version": 1, "map": m.to_json(),
                # the library items its shapes show (paths), so the media come along
                "media": [it.to_json() for mid, it in self._project.media.items() if mid in used]}
        _P(path).write_text(json.dumps(data, indent=1))

    def import_maps(self, paths) -> list[str]:
        """Add the maps of .vmmap files and / or project files, with fresh ids (one undo
        step), plus the media library items their shapes use. Returns the new map ids.
        Raises ValueError / OSError for an unreadable file (nothing is imported then)."""
        import json
        from pathlib import Path as _P
        from vmapper.core.model import MediaItem
        from vmapper.core.model import Project as _Project
        blobs: list[tuple[dict, dict[str, MediaItem]]] = []     # (map json, its media items)
        for path in paths:
            d = json.loads(_P(path).read_text())
            if d.get("format") == MAP_FORMAT:
                media = {x["id"]: MediaItem.from_json(x) for x in d.get("media", [])}
                blobs.append((d["map"], media))
            else:
                other = _Project.from_json(d)
                blobs.extend((m.to_json(), other.media) for m in other.maps.values())
        if not blobs:
            return []
        self.begin_change()
        names = {m.name for m in self._project.maps.values()}
        ids = []
        for data, media in blobs:
            # the source's media ids mean nothing here: re-add the items (deduped by path)
            remap = {mid: self.add_media_item(it.kind, it.path, it.name) for mid, it in media.items()}
            new_map = _fresh_map(data, names, remap)
            names.add(new_map.name)
            self._project.maps[new_map.id] = new_map
            ids.append(new_map.id)
        self.mapsChanged.emit()
        return ids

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

    # ---- maps ----------------------------------------------------------------
    def set_sequence_map(self, map_id: str) -> None:
        """Make the edited sequence use another map (its group contents for the old map
        are kept, and restored when switching back)."""
        seq = self.sequence
        if map_id == seq.map_id or map_id not in self._project.maps:
            return
        self.begin_change()
        seq.switch_map(map_id)
        self._selection.clear()
        self.selectionChanged.emit()
        self.mapsChanged.emit()
        self.shapesChanged.emit()

    def new_map(self, name: str | None = None) -> "Map":
        """New, empty map, used right away by the edited sequence."""
        self.begin_change()
        m = self._project.add_map(name)
        self._coalescing = True                  # one undo step for "create + switch"
        try:
            self.set_sequence_map(m.id)
        finally:
            self._coalescing = False
        self.mapsChanged.emit()
        return m

    def rename_map(self, map_id: str, name: str) -> None:
        if name and map_id in self._project.maps:
            self.begin_change()
            self._project.maps[map_id].name = name
            self.mapsChanged.emit()

    def delete_map(self, map_id: str) -> bool:
        """Only a map no sequence uses can be deleted (never the last one)."""
        p = self._project
        if map_id not in p.maps or len(p.maps) <= 1 or p.map_in_use(map_id):
            return False
        self.begin_change()
        del p.maps[map_id]
        for s in p.sequences.values():
            s.map_groups.pop(map_id, None)
        self.mapsChanged.emit()
        return True

    # ---- scene rectangle (real-world area, in cm) ---------------------------
    @property
    def scene_rect(self):
        return self._project.scene_rect.ensure(self._project.canvas)

    def shapes_inside_scene(self) -> list[str]:
        """Shapes (of the edited map) whose centre lies inside the scene rectangle."""
        from vmapper.core.geometry import point_in_polygon
        quad = self.scene_rect.corners
        return [sid for sid, sh in self.map.shapes.items() if point_in_polygon(sh.effective_center(), quad)]

    def snapshot_shapes(self, shape_ids) -> dict:
        """Geometry of some shapes, to transform from (scene / object corner drags)."""
        out = {}
        for sid in shape_ids:
            sh = self.map.shapes[sid]
            out[sid] = (list(sh.points), [list(h) for h in sh.handles], sh.center)
        return out

    def transform_shapes(self, originals: dict, fn) -> None:
        """Set every shape in `originals` to its original geometry mapped through `fn`
        (point -> point): points and centre directly, bezier handles via their tips."""
        for sid, (points, handles, center) in originals.items():
            sh = self.map.shapes.get(sid)
            if sh is None:
                continue
            new_pts = [fn(p) for p in points]
            new_handles = []
            for (px, py), np_, h in zip(points, new_pts, handles):
                o = fn((px + h[0], py + h[1]))
                i = fn((px + h[2], py + h[3]))
                new_handles.append([o[0] - np_[0], o[1] - np_[1], i[0] - np_[0], i[1] - np_[1]])
            sh.points = new_pts
            if len(new_handles) == len(sh.handles):
                sh.handles = new_handles
            sh.center = fn(center) if center is not None else None
        self.shapesChanged.emit()

    def set_scene_corners(self, corners, original_corners=None, originals: dict | None = None) -> None:
        """Move the scene rectangle's corners; the shapes in `originals` (their geometry
        when the drag started, w.r.t. `original_corners`) follow the same deformation."""
        from vmapper.core.geometry import apply_homography, homography
        rect = self.scene_rect
        if originals and original_corners is not None:
            h = homography(original_corners, corners)
            self.transform_shapes(originals, lambda p: apply_homography(h, p))
        rect.corners = [tuple(c) for c in corners]
        rect.update_size_from_corners(self._project.canvas)      # cm follow the new size
        self.shapesChanged.emit()

    def set_scene_size(self, width_cm: float, height_cm: float) -> None:
        """New real-world size: the guide becomes a rectangle of those proportions, same
        centre and about the same width as now. Objects are not moved."""
        from vmapper.core.geometry import bbox, fit_scene_rect
        self.begin_change()
        rect = self.scene_rect
        x0, y0, x1, y1 = bbox(rect.corners)
        rect.width_cm, rect.height_cm = float(width_cm), float(height_cm)
        cw, ch = self._project.canvas
        aspect_n = (width_cm / max(height_cm, 1e-9)) * (ch / max(cw, 1))
        w = x1 - x0
        h = w / aspect_n
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        rect.corners = [(cx - w / 2, cy - h / 2), (cx + w / 2, cy - h / 2), (cx + w / 2, cy + h / 2),
                        (cx - w / 2, cy + h / 2)]
        if w <= 0 or h <= 0:
            rect.corners = fit_scene_rect(width_cm, height_cm, self._project.canvas)
        rect.calibrate(self._project.canvas)                     # new real-world scale
        self.shapesChanged.emit()

    def reset_scene_rect(self) -> None:
        """Back to an undeformed rectangle fitted in the canvas (objects not moved)."""
        from vmapper.core.geometry import fit_scene_rect
        self.begin_change()
        rect = self.scene_rect
        rect.corners = fit_scene_rect(rect.width_cm, rect.height_cm, self._project.canvas)
        rect.calibrate(self._project.canvas)
        self.shapesChanged.emit()

    def set_scene_visible(self, on: bool) -> None:
        self.scene_rect.visible = on
        self.shapesChanged.emit()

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

    # ---- detect / merge / split (top bar, right group) ----------------------
    def shape_outline(self, shape: Shape) -> list[Point]:
        """The shape's real rim (curves tessellated; a grid's outer border)."""
        from vmapper.core.geometry import grid_outline, tessellate_outline
        if shape.kind == "grid":
            return grid_outline(shape.points, shape.grid_rows, shape.grid_cols, shape.tangent_mode, shape.handles)
        return tessellate_outline(shape.points, shape.tangent_mode, shape.handles)

    def _replace_in_groups(self, old_id: str, new_ids: list[str]) -> None:
        """Put `new_ids` where `old_id` sits in every group of the sequences on this map."""
        for s in self._project.sequences.values():
            if s.map_id != self.map.id:
                continue
            for g in s.groups:
                if old_id in g.shape_ids:
                    i = g.shape_ids.index(old_id)
                    g.shape_ids[i:i + 1] = [n for n in new_ids if n not in g.shape_ids]

    def _derived_shape(self, template: Shape, points: list[Point], name: str) -> Shape:
        """A new polygon on this map that keeps `template`'s effects and look."""
        import copy
        shape = self.map.add_shape(points, name, kind="polygon")
        shape.effects = copy.deepcopy(template.effects)
        shape.mask = template.mask
        shape.material_name = template.material_name
        shape.material_size, shape.material_weight = template.material_size, template.material_weight
        shape.material_roughness, shape.material_finish = template.material_roughness, template.material_finish
        shape.render_mode = template.render_mode
        return shape

    def add_detected_shapes(self, polygons: list[list[Point]], colors=None) -> list[str]:
        """Auto-detect: one separate shape per polygon (canvas units) in the active group,
        as one undo step. `colors[i]` (r, g, b 0..1, or None) fills that shape with a
        Plain colour (e.g. its dominant colour in the picture). Returns the new ids
        (they become the selection)."""
        from vmapper.core.anim import AnimParam
        pairs = [(p, colors[i] if colors and i < len(colors) else None)
                 for i, p in enumerate(polygons) if len(p) >= 3]
        if not pairs:
            return []
        self.begin_change()
        ids = []
        for i, (pts, color) in enumerate(pairs):
            shape = self.map.add_shape(list(pts), f"Object {i + 1}", kind="polygon")
            if color is not None:
                cat = shape.category("plain")
                cat.enabled, cat.effect = True, "plain.normal"
                cat.params["plain.normal"] = {
                    "plainColor": AnimParam(value=(float(color[0]), float(color[1]), float(color[2]), 1.0))}
            self.active_group.shape_ids.append(shape.id)
            ids.append(shape.id)
        self._selection = set(ids)
        self.shapesChanged.emit()
        self.selectionChanged.emit()
        return ids

    def merge_shapes(self, ids) -> str:
        """Join 2+ shapes that touch / overlap into one (the first one's effects are kept).
        Returns the new id. Raises ValueError (message for the user) if impossible."""
        from vmapper.core import vision
        order = [sid for g in self.sequence.groups for sid in g.shape_ids if sid in set(ids)]
        order += [sid for sid in ids if sid not in order and sid in self.map.shapes]
        shapes = [self.map.shapes[sid] for sid in order if sid in self.map.shapes]
        if len(shapes) < 2:
            raise ValueError("Select at least 2 objects to merge.")
        outline = vision.union_outline([self.shape_outline(s) for s in shapes], self._project.canvas)
        if outline is None or len(outline) < 3:
            raise ValueError("The objects must touch or overlap to be merged into one.")
        self.begin_change()
        first = shapes[0]
        new = self._derived_shape(first, outline, first.name)
        self._replace_in_groups(first.id, [new.id])
        for s in shapes:
            self._project.remove_shape(self.map.id, s.id)
        self._selection = {new.id}
        self.shapesChanged.emit()
        self.selectionChanged.emit()
        return new.id

    def split_grid(self, sid: str) -> list[str]:
        """A grid -> one separate shape per cell (same effects)."""
        from vmapper.core.geometry import grid_curves, grid_is_curved, cubic_bezier_point
        shape = self.map.shapes[sid]
        rows, cols = shape.grid_rows, shape.grid_cols
        row_seg, col_seg = grid_curves(shape.points, rows, cols, shape.tangent_mode, shape.handles)
        steps = 8 if grid_is_curved(shape.tangent_mode, shape.handles) else 1

        def walk(seg, reverse=False):
            p = list(seg)[::-1] if reverse else list(seg)
            return [cubic_bezier_point(*p, k / steps) for k in range(steps)]
        self.begin_change()
        ids = []
        for r in range(rows):
            for c in range(cols):
                pts = (walk(row_seg[r][c]) + walk(col_seg[r][c + 1])
                       + walk(row_seg[r + 1][c], True) + walk(col_seg[r][c], True))
                ids.append(self._derived_shape(shape, pts, f"{shape.name} {r * cols + c + 1}").id)
        self._replace_in_groups(sid, ids)
        self._project.remove_shape(self.map.id, sid)
        self._selection = set(ids)
        self.shapesChanged.emit()
        self.selectionChanged.emit()
        return ids

    def split_shapes_along(self, ids, a: Point, b: Point) -> list[str]:
        """Cut every shape in `ids` that the line a-b crosses into separate shapes (one
        undo step). Returns the ids of all the pieces ([] if nothing was cut)."""
        from vmapper.core import vision
        cuts = []
        for sid in ids:
            shape = self.map.shapes.get(sid)
            if shape is None or shape.locked:
                continue
            pieces = vision.split_outline(self.shape_outline(shape), a, b, self._project.canvas)
            if len(pieces) >= 2:
                cuts.append((shape, pieces))
        if not cuts:
            return []
        self.begin_change()
        out = []
        for shape, pieces in cuts:
            new_ids = [self._derived_shape(shape, p, f"{shape.name} {i + 1}").id for i, p in enumerate(pieces)]
            self._replace_in_groups(shape.id, new_ids)
            self._project.remove_shape(self.map.id, shape.id)
            out.extend(new_ids)
        self._selection = set(out)
        self.shapesChanged.emit()
        self.selectionChanged.emit()
        return out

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


def _make_source(item):
    """Runtime media source for a library item (None if it can't be opened)."""
    from pathlib import Path as _P
    from vmapper.core import media as m
    try:
        if item.kind == "image":
            return m.ImageSource(item.path) if _P(item.path).is_file() else None
        if item.kind == "video":
            return m.VideoSource(item.path) if _P(item.path).is_file() else None
        if item.kind == "camera":
            return m.CameraSource(item.path)
        if item.kind == "syphon":
            return m.SyphonSource(item.path)
        if item.kind == "ndi":
            return m.NDISource(item.path)
    except Exception:
        return None
    return None


LIVE_RETRY_S = 3.0              # how often an offline NDI / Syphon source is tried again
MAP_FORMAT = "vmapper-map"      # File > Export Map... (.vmmap)


def _same_file(a, b) -> bool:
    """Same size + content (cheap check first)."""
    import filecmp
    try:
        return a.stat().st_size == b.stat().st_size and filecmp.cmp(a, b, shallow=False)
    except OSError:
        return False


def _fresh_map(data: dict, taken_names: set[str], media_remap: dict[str, str] | None = None) -> Map:
    """A Map from json with new map / shape ids (welds and media references follow);
    the name gets a " 2", " 3"... suffix if this project already has it."""
    import copy
    from vmapper.core.model import new_id
    data = copy.deepcopy(data)
    data["id"] = new_id("map")
    shape_ids = {}
    for sd in data.get("shapes", []):
        shape_ids[sd["id"]] = sd["id"] = new_id("shape")
        for st in sd.get("effects", {}).values():
            if st.get("media") is not None:
                st["media"] = (media_remap or {}).get(st["media"])
    data["welds"] = [[[shape_ids[s], i] for s, i in grp if s in shape_ids] for grp in data.get("welds", [])]
    base = data.get("name") or "Map"
    name, n = base, 1
    while name in taken_names:
        n += 1
        name = f"{base} {n}"
    data["name"] = name
    return Map.from_json(data)
