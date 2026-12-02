"""Sequencer: the grid of sequence tiles, organised in tabs, plus Autopilot.

- click a tile: edit it AND play it (draft sequences are only edited)
- click an empty "+" cell: new sequence, edited but not played; double-click: also played
- drag a tile onto another cell to move it (swap), or onto the Timeline to add a Play cue
- right-click: copy / cut / paste / duplicate / delete / draft, rows & columns
- each tab is its own grid; Autopilot and Previous / Next walk the current tab

BPM/tap-tempo lives in AudioTempoPanel, matching the reference's separate panel.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QMimeData, QSize, Qt, Signal
from PySide6.QtGui import QColor, QDrag
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout,
                               QGridLayout, QHBoxLayout, QInputDialog, QLabel, QMenu, QPushButton, QScrollArea,
                               QTabBar, QToolButton, QVBoxLayout, QWidget)

from vmapper.ui import icons
from vmapper.ui.controller import SceneController
from vmapper.ui.timeline_panel import SEQUENCE_MIME

TILE = QSize(90, 56)
PLAYED_COLOR = "#22c55e"


class _Cell(QPushButton):
    """One grid cell: a sequence tile (`sid` set) or an empty "+" slot. Both accept a
    dragged tile; tiles can be dragged themselves."""

    dropped = Signal(str, int, int)          # sequence id, row, col
    doubleClicked = Signal()

    def __init__(self, row: int, col: int, sid: str | None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.row, self.col, self.sid = row, col, sid
        self._press_pos = None
        self.setFixedSize(TILE)
        self.setAcceptDrops(True)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self.sid:
            self._press_pos = e.position()
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e) -> None:
        self.doubleClicked.emit()
        super().mouseDoubleClickEvent(e)

    def mouseMoveEvent(self, e) -> None:
        if (self._press_pos is not None and e.buttons() & Qt.MouseButton.LeftButton
                and (e.position() - self._press_pos).manhattanLength() > QApplication.startDragDistance()):
            self._press_pos = None
            self.setDown(False)
            drag = QDrag(self)
            mime = QMimeData()
            mime.setData(SEQUENCE_MIME, self.sid.encode("utf-8"))
            drag.setMimeData(mime)
            drag.setPixmap(self.grab())
            drag.exec(Qt.DropAction.CopyAction | Qt.DropAction.MoveAction)
            return
        super().mouseMoveEvent(e)

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasFormat(SEQUENCE_MIME):
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        sid = bytes(e.mimeData().data(SEQUENCE_MIME)).decode("utf-8")
        if sid and sid != self.sid:
            self.dropped.emit(sid, self.row, self.col)
        e.acceptProposedAction()


class AutopilotSettingsDialog(QDialog):
    def __init__(self, controller: SceneController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctl = controller
        self.setWindowTitle("Autopilot Settings")
        form = QFormLayout(self)
        self.trigger = QComboBox()
        self.trigger.addItem("Duration", "Duration")
        self.trigger.addItem("Source", "Source")
        form.addRow("Trigger next", self.trigger)
        drow = QWidget()
        dl = QHBoxLayout(drow)
        dl.setContentsMargins(0, 0, 0, 0)
        self.duration = QDoubleSpinBox()
        self.duration.setRange(0.1, 100000.0)
        self.duration.setDecimals(2)
        self.unit = QComboBox()
        self.unit.addItem("beats", False)
        self.unit.addItem("seconds", True)
        dl.addWidget(self.duration, 1)
        dl.addWidget(self.unit)
        form.addRow("Duration", drow)
        self.source = QComboBox()
        self.source.addItem("First source ends", "First")
        self.source.addItem("Last source ends", "Last")
        form.addRow("Source", self.source)
        self.direction = QComboBox()
        self.direction.addItem("Left to right", "LeftToRight")
        self.direction.addItem("Random", "Random")
        form.addRow("Direction", self.direction)
        self.loop = QCheckBox()
        form.addRow("Loop", self.loop)
        self.follow = QCheckBox()
        form.addRow("Scroll follows playback", self.follow)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        form.addRow(close)
        self.load()
        for w in (self.trigger, self.unit, self.source, self.direction):
            w.currentIndexChanged.connect(self.apply)
        self.duration.valueChanged.connect(self.apply)
        self.loop.toggled.connect(self.apply)
        self.follow.toggled.connect(self.apply)

    def load(self) -> None:
        ap = self.ctl.project.autopilot
        widgets = (self.trigger, self.unit, self.source, self.direction, self.duration, self.loop, self.follow)
        for w in widgets:
            w.blockSignals(True)
        self.trigger.setCurrentIndex(self.trigger.findData(ap.trigger))
        self.unit.setCurrentIndex(self.unit.findData(ap.uses_time))
        self.duration.setValue(ap.duration_ms / 1000.0 if ap.uses_time else ap.duration_beats)
        self.source.setCurrentIndex(max(0, self.source.findData(ap.source_mode)))
        self.direction.setCurrentIndex(self.direction.findData(ap.direction))
        self.loop.setChecked(ap.loop)
        self.follow.setChecked(ap.follow_playback)
        for w in widgets:
            w.blockSignals(False)
        self._sync_enabled()

    def _sync_enabled(self) -> None:
        by_duration = self.trigger.currentData() == "Duration"
        self.duration.setEnabled(by_duration)
        self.unit.setEnabled(by_duration)
        self.source.setEnabled(not by_duration)
        ltr = self.direction.currentData() == "LeftToRight"
        self.loop.setEnabled(ltr)            # Random always keeps going

    def apply(self, *_a) -> None:
        ap = self.ctl.project.autopilot
        unit_changed = ap.uses_time != self.unit.currentData()
        ap.trigger = self.trigger.currentData()
        ap.uses_time = self.unit.currentData()
        ap.source_mode = self.source.currentData()
        ap.direction = self.direction.currentData()
        ap.loop = self.loop.isChecked() or ap.direction == "Random"
        ap.follow_playback = self.follow.isChecked()
        if unit_changed:                     # show the stored value of the newly chosen unit
            self.duration.blockSignals(True)
            self.duration.setValue(ap.duration_ms / 1000.0 if ap.uses_time else ap.duration_beats)
            self.duration.blockSignals(False)
        elif ap.uses_time:
            ap.duration_ms = int(round(self.duration.value() * 1000))
        else:
            ap.duration_beats = self.duration.value()
        self._sync_enabled()


class SequencerPanel(QWidget):
    playRequested = Signal(str)       # show this sequence on the output
    autopilotToggled = Signal(bool)
    stepRequested = Signal(int)       # -1 previous / +1 next sequence of the tab

    def __init__(self, controller: SceneController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctl = controller
        self.played_id: Callable[[], str | None] = lambda: None   # set by the main window
        self._clipboard: tuple[str, dict, str] | None = None      # ("copy"|"cut", seq json, sid)
        self._shown_played: str | None = None
        self._ap_dialog: AutopilotSettingsDialog | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)

        from vmapper.ui.flow_layout import flow_host
        top_host, top = flow_host(6)          # wraps when narrow instead of widening the window
        top.addWidget(QLabel("Sequences"))
        self.tab_prev = QToolButton()
        self.tab_prev.setText("\u2039")
        self.tab_prev.setToolTip("Previous tab")
        self.tab_prev.clicked.connect(lambda: self.ctl.set_tab(self.ctl.project.active_grid - 1))
        top.addWidget(self.tab_prev)
        self.tabs = QTabBar()
        self.tabs.setExpanding(False)
        self.tabs.setDrawBase(False)
        self.tabs.setElideMode(Qt.TextElideMode.ElideNone)
        # the app-wide tab style (uppercase + letter-spacing, for the Panels tabs) makes
        # Qt under-size these tabs and clip their names: plain, compact tabs here
        self.tabs.setStyleSheet("QTabBar::tab { padding: 3px 10px; letter-spacing: 0px; "
                                "text-transform: none; font-weight: 500; }"
                                "QTabBar::tab:selected { background: #2a2015; color: #ff9f0a; }")
        self.tabs.currentChanged.connect(self._tab_changed)
        self.tabs.tabBarDoubleClicked.connect(self._rename_tab)
        self.tabs.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tabs.customContextMenuRequested.connect(self._tab_menu)
        top.addWidget(self.tabs)
        self.tab_next = QToolButton()
        self.tab_next.setText("\u203a")
        self.tab_next.setToolTip("Next tab")
        self.tab_next.clicked.connect(lambda: self.ctl.set_tab(self.ctl.project.active_grid + 1))
        top.addWidget(self.tab_next)
        add_tab = QToolButton()
        add_tab.setText("+")
        add_tab.setToolTip("Add a tab")
        add_tab.clicked.connect(self.ctl.add_tab)
        top.addWidget(add_tab)
        top.addStretch(1)
        self.prev_btn = QPushButton("\u23ee")
        self.prev_btn.setToolTip("Play the previous sequence of this tab")
        self.prev_btn.clicked.connect(lambda: self.stepRequested.emit(-1))
        top.addWidget(self.prev_btn)
        self.next_btn = QPushButton("\u23ed")
        self.next_btn.setToolTip("Play the next sequence of this tab")
        self.next_btn.clicked.connect(lambda: self.stepRequested.emit(1))
        top.addWidget(self.next_btn)
        self.ap = QPushButton("Autopilot")
        self.ap.setCheckable(True)
        self.ap.setChecked(controller.project.autopilot.active)
        self.ap.toggled.connect(self._toggle_autopilot)
        top.addWidget(self.ap)
        self.ap_settings = QPushButton("\u2699")
        self.ap_settings.setFixedWidth(30)
        self.ap_settings.setToolTip("Autopilot settings")
        self.ap_settings.clicked.connect(self.open_autopilot_settings)
        top.addWidget(self.ap_settings)
        lay.addWidget(top_host)

        self.warning = QLabel()
        self.warning.setStyleSheet("background: #3a2a0a; color: #ffcf70; padding: 3px 6px; border-radius: 3px;")
        self.warning.hide()
        lay.addWidget(self.warning)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self._grid_host = QWidget()
        self.cells = QGridLayout(self._grid_host)
        self.cells.setSpacing(6)
        self.cells.setContentsMargins(0, 0, 0, 0)
        self.scroll.setWidget(self._grid_host)
        lay.addWidget(self.scroll, 1)

        controller.projectChanged.connect(self.rebuild)
        controller.sequenceChanged.connect(lambda _s: self.rebuild())
        controller.shapesChanged.connect(self.rebuild)
        controller.sequencesChanged.connect(self.rebuild)
        self.rebuild()

    # ---- building ----------------------------------------------------------------
    def _tiles(self) -> list[_Cell]:
        return [self.cells.itemAt(i).widget() for i in range(self.cells.count())
                if isinstance(self.cells.itemAt(i).widget(), _Cell)]

    def tile_for(self, sid: str) -> _Cell | None:
        return next((t for t in self._tiles() if t.sid == sid), None)

    def empty_cell(self, row: int, col: int) -> _Cell | None:
        return next((t for t in self._tiles() if t.sid is None and (t.row, t.col) == (row, col)), None)

    def rebuild(self) -> None:
        p = self.ctl.project
        self.tabs.blockSignals(True)
        while self.tabs.count():
            self.tabs.removeTab(0)
        for g in p.grids:
            self.tabs.addTab(g.name)
        self.tabs.setCurrentIndex(p.active_grid)
        self.tabs.blockSignals(False)
        self.tab_prev.setEnabled(p.active_grid > 0)
        self.tab_next.setEnabled(p.active_grid < len(p.grids) - 1)

        while self.cells.count():
            item = self.cells.takeAt(0)
            w = item.widget()
            if w is not None:
                # hide now: deleteLater() only runs once control returns to the main loop,
                # and until then the stale tile stays drawn at its old spot
                w.hide()
                w.deleteLater()
        grid = p.grid
        played = self.played_id()
        self._shown_played = played
        for r in range(grid.rows):
            for c in range(grid.cols):
                sid = grid.cells.get((r, c))
                cell = _Cell(r, c, sid if sid in p.sequences else None)
                cell.dropped.connect(self._on_drop)
                cell.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                cell.customContextMenuRequested.connect(lambda _pos, cl=cell: self._cell_menu(cl))
                if cell.sid:
                    self._style_tile(cell, played)
                    cell.clicked.connect(lambda _c=False, s=cell.sid: self._tile_clicked(s))
                else:
                    cell.setText("+")
                    cell.setToolTip("New sequence, copying the edited one (double-click: new and played)")
                    cell.setStyleSheet(_EMPTY_STYLE)
                    cell.clicked.connect(lambda _c=False, rc=(r, c): self._empty_clicked(rc))
                    cell.doubleClicked.connect(lambda rc=(r, c): self._empty_double_clicked(rc))
                self.cells.addWidget(cell, r, c)
        self.cells.setRowStretch(grid.rows, 1)
        self.cells.setColumnStretch(grid.cols, 1)
        self._update_warning(played)

    def _style_tile(self, cell: _Cell, played: str | None) -> None:
        seq = self.ctl.project.sequences[cell.sid]
        edited = cell.sid == self.ctl.sequence_id
        is_played = cell.sid == played
        cell.setText(seq.name + ("\nDRAFT" if seq.draft else ""))
        tip = [seq.comment] if seq.comment else []
        if edited:
            tip.append("Edited")
        if is_played:
            tip.append("Played")
        if seq.draft:
            tip.append("Draft: never played")
        cell.setToolTip(" \u00b7 ".join(tip))
        cell.setStyleSheet(_cell_style(seq.color, edited, is_played, seq.draft))
        corner = QVBoxLayout(cell)
        corner.setContentsMargins(0, 0, 2, 2)
        corner.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        pencil = QToolButton(cell)
        light = QColor(seq.color).lightnessF() > 0.45
        pencil.setIcon(icons.icon_pen("#141414" if light else "#f2f2f2"))
        pencil.setIconSize(QSize(12, 12))
        pencil.setFixedSize(16, 16)
        pencil.setToolTip("Rename")
        pencil.setStyleSheet("QToolButton { background: transparent; border: none; }")
        pencil.clicked.connect(lambda _c=False, s=cell.sid: self._rename(s))
        row.addWidget(pencil)
        corner.addLayout(row)

    def _update_warning(self, played: str | None) -> None:
        p = self.ctl.project
        edited = self.ctl.sequence_id
        if played is not None and played != edited and played in p.sequences:
            self.warning.setText(f"Editing \u201c{p.sequences[edited].name}\u201d \u2014 "
                                 f"playing \u201c{p.sequences[played].name}\u201d")
            self.warning.show()
        else:
            self.warning.hide()

    def refresh_playing(self) -> None:
        """Called every frame: restyle the tiles when the played sequence changed, and keep
        it in view when Autopilot's "Scroll follows playback" is on."""
        played = self.played_id()
        if played != self._shown_played:
            self._shown_played = played
            for t in self._tiles():
                if t.sid:
                    t.setStyleSheet(_cell_style(self.ctl.project.sequences[t.sid].color,
                                                t.sid == self.ctl.sequence_id, t.sid == played,
                                                self.ctl.project.sequences[t.sid].draft))
            self._update_warning(played)
            tile = self.tile_for(played) if played else None
            if tile is not None and self.ctl.project.autopilot.follow_playback:
                self.scroll.ensureWidgetVisible(tile)
        if self.ap.isChecked() != self.ctl.project.autopilot.active:
            self.ap.blockSignals(True)
            self.ap.setChecked(self.ctl.project.autopilot.active)
            self.ap.blockSignals(False)

    # ---- clicks / drops ------------------------------------------------------------
    def _tile_clicked(self, sid: str) -> None:
        """Clicking a tile edits that sequence AND plays it (shows it on the output) --
        the way to bring a sequence, and its audio, on air. Draft sequences stay editable
        but are never played."""
        self.ctl.set_sequence(sid)
        if not self.ctl.project.sequences[sid].draft:
            self.playRequested.emit(sid)

    def _empty_clicked(self, rc: tuple[int, int]) -> None:
        self.ctl.new_sequence_at(rc)           # edited, not played: safe during a live show

    def _empty_double_clicked(self, rc: tuple[int, int]) -> None:
        sid = self.ctl.project.grid.cells.get(rc)
        if sid is not None:                    # the first click of the double-click created it
            self.playRequested.emit(sid)

    def _on_drop(self, sid: str, row: int, col: int) -> None:
        if sid in self.ctl.project.sequences:
            self.ctl.move_sequence(sid, (row, col))

    # ---- context menus -----------------------------------------------------------------
    def build_cell_menu(self, cell: _Cell) -> QMenu:
        menu = QMenu(self)
        rc = (cell.row, cell.col)
        if cell.sid:
            sid = cell.sid
            seq = self.ctl.project.sequences[sid]
            menu.addAction("Copy", lambda: self.copy(sid))
            menu.addAction("Cut", lambda: self.cut(sid))
            menu.addAction("Duplicate", lambda: self.ctl.duplicate_sequence(sid))
            menu.addAction("Delete", lambda: self.ctl.delete_sequence(sid)).setEnabled(
                len(self.ctl.project.sequences) > 1)
            menu.addSeparator()
            if seq.draft:
                menu.addAction("Mark as Ready", lambda: self.ctl.set_draft(sid, False))
            else:
                menu.addAction("Mark as Draft", lambda: self.ctl.set_draft(sid, True))
        else:
            menu.addAction("New sequence (copy of the edited one)", lambda: self.ctl.new_sequence_at(rc))
            menu.addAction("New empty sequence", lambda: self.ctl.new_sequence_at(rc, blank=True))
            paste = menu.addAction("Paste", lambda: self.paste(rc))
            paste.setEnabled(self._clipboard is not None)
        menu.addSeparator()
        menu.addAction("Insert column before", lambda: self.ctl.grid_edit("insert_column", cell.col))
        menu.addAction("Insert column after", lambda: self.ctl.grid_edit("insert_column", cell.col + 1))
        menu.addAction("Insert row above", lambda: self.ctl.grid_edit("insert_row", cell.row))
        menu.addAction("Insert row below", lambda: self.ctl.grid_edit("insert_row", cell.row + 1))
        g = self.ctl.project.grid
        rm_col = menu.addAction("Remove column", lambda: self.ctl.grid_edit("delete_column", cell.col))
        rm_col.setEnabled(g.cols > 1 and not any(c == cell.col for _, c in g.cells))
        rm_row = menu.addAction("Remove row", lambda: self.ctl.grid_edit("delete_row", cell.row))
        rm_row.setEnabled(g.rows > 1 and not any(r == cell.row for r, _ in g.cells))
        return menu

    def _cell_menu(self, cell: _Cell) -> None:
        self.build_cell_menu(cell).exec(cell.mapToGlobal(cell.rect().center()))

    def copy(self, sid: str) -> None:
        self._clipboard = ("copy", self.ctl.project.sequences[sid].to_json(), sid)

    def cut(self, sid: str) -> None:
        self._clipboard = ("cut", self.ctl.project.sequences[sid].to_json(), sid)

    def paste(self, rc: tuple[int, int]) -> None:
        """Copy pastes a new sequence; Cut moves the original (also to another tab)."""
        if self._clipboard is None or rc in self.ctl.project.grid.cells:
            return
        mode, data, sid = self._clipboard
        if mode == "cut" and sid in self.ctl.project.sequences:
            self.ctl.move_sequence(sid, rc)
            self._clipboard = None
        else:
            self.ctl.paste_sequence(data, rc)

    # ---- tabs ----------------------------------------------------------------------
    def _tab_changed(self, index: int) -> None:
        self.ctl.set_tab(index)

    def _rename_tab(self, index: int) -> None:
        if index < 0:
            return
        name, ok = QInputDialog.getText(self, "Rename tab", "Name:", text=self.ctl.project.grids[index].name)
        if ok and name:
            self.ctl.rename_tab(index, name)

    def _tab_menu(self, pos) -> None:
        index = self.tabs.tabAt(pos)
        if index < 0:
            return
        menu = QMenu(self)
        menu.addAction("Rename\u2026", lambda: self._rename_tab(index))
        rm = menu.addAction("Remove tab", lambda: self.ctl.remove_tab(index))
        rm.setEnabled(len(self.ctl.project.grids) > 1 and not self.ctl.project.grids[index].cells)
        menu.exec(self.tabs.mapToGlobal(pos))

    # ---- misc ---------------------------------------------------------------------------
    def _rename(self, sid: str) -> None:
        seq = self.ctl.project.sequences[sid]
        name, ok = QInputDialog.getText(self, "Rename sequence", "Name:", text=seq.name)
        if ok and name:
            self.ctl.begin_change()
            seq.name = name
            self.ctl.shapesChanged.emit()

    def _toggle_autopilot(self, on: bool) -> None:
        self.ctl.project.autopilot.active = on
        self.autopilotToggled.emit(on)

    def open_autopilot_settings(self) -> None:
        if self._ap_dialog is None:
            self._ap_dialog = AutopilotSettingsDialog(self.ctl, self)
        self._ap_dialog.load()
        self._ap_dialog.show()
        self._ap_dialog.raise_()


_EMPTY_STYLE = ("QPushButton { background-color: #222222; color: #5a5a5a; border: 1px dashed #3a3a3a; "
                "border-radius: 5px; font-size: 18px; }"
                "QPushButton:hover { color: #cfcfcf; border-color: #6a6a6a; }")


def _cell_style(color: str, active: bool, played: bool = False, draft: bool = False) -> str:
    """Tile filled with the sequence's own colour; the edited one gets a white outline,
    the played one a green one (both: a thicker green one), drafts are dimmed."""
    c = QColor(color)
    if draft:
        c = QColor.fromHslF(c.hslHueF() % 1.0, c.hslSaturationF() * 0.35, min(0.35, c.lightnessF()))
    text = "#141414" if c.lightnessF() > 0.45 else "#f2f2f2"
    if active and played:
        border = f"3px solid {PLAYED_COLOR}"
    elif active:
        border = "2px solid #ffffff"
    elif played:
        border = f"2px solid {PLAYED_COLOR}"
    else:
        border = "2px solid transparent"
    weight = "font-weight: 600;" if active else ""
    style = "font-style: italic;" if draft else ""
    return (f"QPushButton {{ background-color: {c.name()}; color: {text}; {weight} {style} border: {border}; "
            f"border-radius: 5px; text-align: left; padding: 4px 6px; }}"
            f"QPushButton:hover {{ background-color: {c.lighter(115).name()}; }}")
