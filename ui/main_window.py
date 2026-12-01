"""VMapper main window: HeavyM-style layout wired to the SceneController."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import (QApplication, QDialog, QDockWidget, QFileDialog, QLabel,
                               QMainWindow, QMessageBox, QSizePolicy, QTabWidget, QToolButton,
                               QVBoxLayout, QWidget)

from vmapper.core.model import Project
from vmapper.core.playback import Show
from vmapper.io.artnet_manager import ArtnetManager
from vmapper.io.midi_manager import MidiManager
from vmapper.io.osc_manager import OscManager
from vmapper.settings import Settings
from vmapper.ui.audio_tempo_panel import AudioTempoPanel
from vmapper.ui.canvas import MappingCanvas
from vmapper.ui.controller import SceneController
from vmapper.ui.cue_settings_panel import CueSettingsPanel
from vmapper.ui.effects_panel import EffectsPanel
from vmapper.ui.layers_panel import LayersPanel
from vmapper.ui.master_shaders_panel import MasterShadersPanel
from vmapper.ui.output_window import OutputWindow
from vmapper.ui.param_binding import ParamBindings
from vmapper.ui.properties_panel import PropertiesPanel
from vmapper.ui.sequence_settings_panel import SequenceSettingsPanel
from vmapper.ui.sequencer_panel import SequencerPanel
from vmapper.ui.sources_panel import SourcesPanel
from vmapper.ui.timeline_panel import TimelinePanel
from vmapper.ui.toolbar import EditorToolBar
from vmapper.ui.warp_panel import WarpPanel

DARK_QSS = """
QMainWindow, QWidget { background-color: #1b1b1b; color: #d8d8d8; font-size: 11px; }
QMainWindow::separator { background: #3c3c3c; width: 2px; height: 2px; }
QMainWindow::separator:hover { background: #ff9f0a; }

QDockWidget { titlebar-close-icon: none; }
QDockWidget::title {
    background: #141414; color: #9a9a9a; padding: 5px 8px;
    font-weight: 600; letter-spacing: 1px; text-transform: uppercase;
    border-bottom: 1px solid #000;
}

QTabWidget::pane { background: #1b1b1b; border: 1px solid #000; border-top: none; top: -1px; }
QTabBar { background: #141414; }
QTabBar::tab {
    background: #1e1e1e; color: #9a9a9a; padding: 6px 14px;
    border: 1px solid #000; border-bottom: none;
    font-weight: 600; letter-spacing: 1px; text-transform: uppercase;
}
QTabBar::tab:selected { background: #2a2015; color: #ff9f0a; }
QTabBar::tab:hover:!selected { background: #262626; }

QToolBar { background: #141414; border: none; border-bottom: 1px solid #000; spacing: 6px; padding: 3px 6px; }
QToolBar QLabel { color: #8a8a8a; }
QToolButton { background: transparent; border: none; border-radius: 4px; padding: 4px; }
QToolButton:hover { background: #2a2a2a; }
QToolButton:checked { background: #ff9f0a; }

QMenuBar { background: #141414; color: #d8d8d8; border-bottom: 1px solid #000; }
QMenuBar::item:selected { background: #ff9f0a; color: #141414; }
QMenu { background: #1e1e1e; color: #d8d8d8; border: 1px solid #333; }
QMenu::item:selected { background: #ff9f0a; color: #141414; }

QTreeWidget, QListWidget { background: #161616; border: 1px solid #000; alternate-background-color: #1a1a1a; }
QTreeWidget::item, QListWidget::item { padding: 2px 0; }
QTreeWidget::item:selected, QListWidget::item:selected { background: #3a2a14; color: #ffb454; }
QHeaderView::section { background: #1e1e1e; color: #8a8a8a; border: none; padding: 3px; }

QComboBox, QDoubleSpinBox, QSpinBox, QLineEdit {
    background: #141414; border: 1px solid #333; border-radius: 3px; padding: 2px 4px; color: #d8d8d8;
}
QComboBox::drop-down { border: none; width: 16px; }
QComboBox QAbstractItemView { background: #1e1e1e; selection-background-color: #ff9f0a; selection-color: #141414; }

QPushButton {
    background: #2a2a2a; border: 1px solid #000; border-radius: 3px;
    padding: 4px 10px; color: #d8d8d8;
}
QPushButton:hover { background: #333333; }
QPushButton:pressed { background: #202020; }
QPushButton:checked { background: #ff9f0a; color: #141414; border-color: #ff9f0a; font-weight: 600; }
QPushButton:disabled { color: #5a5a5a; }

QGroupBox {
    border: none; border-top: 1px solid #2a2a2a; margin-top: 10px;
    font-weight: 600; color: #b8b8b8;
}
QGroupBox::title {
    subcontrol-origin: margin; left: 2px; padding: 2px 4px; color: #b8b8b8;
}
QGroupBox::indicator { width: 11px; height: 11px; }

QCheckBox::indicator { width: 13px; height: 13px; background: #141414; border: 1px solid #444; border-radius: 2px; }
QCheckBox::indicator:checked { background: #ff9f0a; border-color: #ff9f0a; }
QRadioButton::indicator { width: 13px; height: 13px; background: #141414; border: 1px solid #444; border-radius: 7px; }
QRadioButton::indicator:checked { background: #ff9f0a; border-color: #ff9f0a; }

QSlider::groove:horizontal { background: #141414; height: 3px; border-radius: 1px; }
QSlider::handle:horizontal { background: #ff9f0a; width: 10px; margin: -4px 0; border-radius: 5px; }

QScrollBar:vertical, QScrollBar:horizontal { background: #161616; border: none; width: 10px; height: 10px; }
QScrollBar::handle { background: #3a3a3a; border-radius: 4px; min-height: 20px; }
QScrollBar::handle:hover { background: #4a4a4a; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }

QProgressBar { background: #0e0e0e; border: 1px solid #333; border-radius: 2px; }
QProgressBar::chunk { background: #ff9f0a; }

QScrollArea { border: none; }
QLabel { color: #d8d8d8; }
QStatusBar { background: #141414; color: #8a8a8a; border-top: 1px solid #000; }
"""


class MainWindow(QMainWindow):
    def __init__(self, project: Project | None = None) -> None:
        super().__init__()
        self.ctl = SceneController(project)
        self.show_obj = Show(self.ctl.project)
        self._wire_sequence_audio()
        self.bindings = ParamBindings()
        self._path: Path | None = None
        self._output: OutputWindow | None = None
        self._live = False
        self.setWindowTitle("VMapper")
        self.resize(1360, 900)
        self.setStyleSheet(DARK_QSS)

        self._setup_io()

        self.addToolBar(EditorToolBar(self.ctl, self))
        self.canvas = MappingCanvas(self.ctl)
        central = QWidget()
        col = QVBoxLayout(central)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        col.addWidget(self.canvas, 1)
        self._bottom_docks: list[QDockWidget] = []
        self._bottom_hidden: list[QDockWidget] = []
        self.bottom_toggle = QToolButton()
        self.bottom_toggle.setAutoRaise(True)
        self.bottom_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.bottom_toggle.setFixedHeight(14)
        self.bottom_toggle.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.bottom_toggle.setToolTip("Show/hide Sequencer, Timeline and bottom panels")
        self.bottom_toggle.setStyleSheet("QToolButton { background: #141414; color: #9a9a9a; border: 0; }"
                                         "QToolButton:hover { background: #222; }")
        self.bottom_toggle.clicked.connect(lambda: self.set_bottom_bar_visible(not self.bottom_bar_visible()))
        col.addWidget(self.bottom_toggle)
        self.setCentralWidget(central)
        self._apply_bottom_toggle_label()

        self.effects_panel = EffectsPanel(self.ctl, self.bindings)
        self._dock("Layers", LayersPanel(self.ctl), Qt.DockWidgetArea.LeftDockWidgetArea)
        self.properties_panel = PropertiesPanel(self.ctl, self.canvas.overlay)
        self._dock("Properties", self.properties_panel, Qt.DockWidgetArea.LeftDockWidgetArea)
        self.sources_panel = SourcesPanel(self.ctl, self.effects_panel)
        self.master_shaders_panel = MasterShadersPanel(self.ctl)
        self.panels_tabs = QTabWidget()
        self.panels_tabs.addTab(self.effects_panel, "Effects")
        self.panels_tabs.addTab(self.sources_panel, "Sources")
        self.panels_tabs.addTab(self.master_shaders_panel, "Shaders")
        self._dock("Panels", self.panels_tabs, Qt.DockWidgetArea.RightDockWidgetArea,
                  collapsible=True)
        self.warp_panel = WarpPanel(self.ctl)
        self.warp_panel.changed.connect(self._on_warp_changed)
        wdock = self._dock("Warp", self.warp_panel, Qt.DockWidgetArea.RightDockWidgetArea)
        wdock.hide()
        self._warp_dock = wdock
        self.timeline = TimelinePanel(self.ctl, self.show_obj)
        self.timeline.heightToggleRequested.connect(self.toggle_timeline_height)
        self.sequencer_panel = SequencerPanel(self.ctl)
        self.sequencer_panel.playRequested.connect(lambda sid: self.show_obj.display(sid))
        self.sequencer_panel.played_id = lambda: self.show_obj.displayed
        self.sequencer_panel.autopilotToggled.connect(lambda on: self.show_obj.set_autopilot(on))
        self.sequencer_panel.stepRequested.connect(
            lambda d: self.show_obj.next() if d > 0 else self.show_obj.previous())
        self._dock("Sequencer", self.sequencer_panel, Qt.DockWidgetArea.BottomDockWidgetArea)
        self._dock("Timeline", self.timeline, Qt.DockWidgetArea.BottomDockWidgetArea)
        self.sequence_settings_panel = SequenceSettingsPanel(self.ctl)
        self.sequence_settings_panel.previewRequested.connect(self.preview_transition)
        self._dock("Sequence Settings", self.sequence_settings_panel, Qt.DockWidgetArea.BottomDockWidgetArea)
        self.cue_settings_panel = CueSettingsPanel(self.ctl)
        self._dock("Cue Settings", self.cue_settings_panel, Qt.DockWidgetArea.BottomDockWidgetArea)
        self.audio_tempo_panel = AudioTempoPanel(self.ctl, self.show_obj)
        self._dock("Audio Analysis & Tempo", self.audio_tempo_panel, Qt.DockWidgetArea.BottomDockWidgetArea)
        self.timeline.ruler.cueSelected.connect(self.cue_settings_panel.set_cue)
        self.cue_settings_panel.deleted.connect(self.timeline.ruler.update)
        self.cue_settings_panel.changed.connect(self.timeline.ruler.update)
        self.ctl.shapesChanged.connect(self.timeline.ruler.update)    # e.g. a sequence's colour
        self.timeline.ruler.cueEdited.connect(self.cue_settings_panel.set_cue)
        self._build_menu()
        self._update_title()

        # keep the live show in sync with the project and drive its clock
        self.ctl.projectChanged.connect(self._rebuild_show)
        self._last = 0.0
        self._clock = QTimer(self)
        self._clock.setInterval(16)
        self._clock.timeout.connect(self._on_frame)
        self._clock.start()
        self._autosave = QTimer(self)
        self._autosave.setInterval(120_000)      # 2 minutes
        self._autosave.timeout.connect(self._do_autosave)
        self._autosave.start()

    def _do_autosave(self) -> None:
        if self._path is not None:
            try:
                self.ctl.project.autosave(self._path)
            except OSError:
                pass

    def _setup_io(self) -> None:
        """Start OSC/Art-Net/MIDI inputs and route them into the binding hub."""
        self.settings = Settings()
        self.osc = OscManager(self)
        self.artnet = ArtnetManager(self)
        self.midi = MidiManager(self)
        self.osc.messageReceived.connect(self.bindings.on_osc)
        self.artnet.dmxReceived.connect(self.bindings.on_dmx)
        self.midi.midiEvent.connect(self.bindings.on_midi)
        self.bindings.on_changed.append(self._on_binding_input)
        try:
            self.osc.start(int(self.settings.get("osc/inputPort")))
        except Exception:
            pass
        try:
            self.artnet.network = str(self.settings.get("artnet/networkIp"))
            self.artnet.set_universe(0, int(self.settings.get("artnet/subnet")),
                                     int(self.settings.get("artnet/universe")))
            self.artnet.start()
        except Exception:
            pass
        if self.midi.available and self.midi.ports():
            self.midi.open(0)

    def _on_binding_input(self) -> None:
        self.ctl.shapesChanged.emit()
        self.effects_panel.refresh_rows()

    def _dock(self, title: str, widget: QWidget, area: Qt.DockWidgetArea,
             collapsible: bool = False) -> QDockWidget:
        d = QDockWidget(title, self)
        d.setWidget(widget)
        d.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetMovable |
                      QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        self.addDockWidget(area, d)
        if area == Qt.DockWidgetArea.BottomDockWidgetArea:
            self._bottom_docks.append(d)
        if collapsible:
            from vmapper.ui.collapsible_dock import make_collapsible
            make_collapsible(d, title)
        return d

    def preview_transition(self, sid: str) -> None:
        """Replay `sid`'s entry transition on the output: from what is playing now (or from
        black if that is `sid` itself)."""
        show = self.show_obj
        if sid not in self.ctl.project.sequences or self.ctl.project.sequences[sid].draft:
            return
        if show.displayed == sid:
            show.display(None)                          # blackout is immediate
        show.display(sid)

    def toggle_timeline_height(self) -> None:
        """Timeline "adjust height" button: switch the bottom panels between a compact
        height and half of the window."""
        docks = [d for d in self._bottom_docks if not d.isHidden()]
        if not docks:
            return
        compact, tall = 230, max(230, self.height() // 2)
        target = compact if docks[0].height() > (compact + tall) // 2 else tall
        self.resizeDocks(docks, [target] * len(docks), Qt.Orientation.Vertical)

    def bottom_bar_visible(self) -> bool:
        return not self._bottom_hidden

    def set_bottom_bar_visible(self, visible: bool) -> None:
        """Hide/show the whole bottom area (Sequencer, Timeline, settings...).
        Docks the user had already closed stay closed when the bar comes back."""
        if visible:
            for d in self._bottom_hidden:
                d.show()
            self._bottom_hidden = []
        else:
            self._bottom_hidden = [d for d in self._bottom_docks if not d.isHidden()]
            for d in self._bottom_hidden:
                d.hide()
        self._apply_bottom_toggle_label()

    def _apply_bottom_toggle_label(self) -> None:
        self.bottom_toggle.setText("\u25be" if self.bottom_bar_visible() else "\u25b4")

    def _build_menu(self) -> None:
        self._build_file_menu()
        self._build_edit_menu()
        self._build_controls_menu()
        self._build_output_menu()
        self._build_view_menu()

    # ---- menu helpers -----------------------------------------------------
    def _act(self, menu, text, shortcut, slot) -> QAction:
        a = QAction(text, self)
        if shortcut is not None:
            a.setShortcut(shortcut)
        a.triggered.connect(slot)
        menu.addAction(a)
        return a

    def _checkable_act(self, menu, text, checked: bool, slot, shortcut=None) -> QAction:
        a = self._act(menu, text, shortcut, slot)
        a.setCheckable(True)
        a.setChecked(checked)
        return a

    def _section_label(self, menu, text: str) -> None:
        """Non-interactive heading inside a menu (reference app uses greyed, unclickable
        rows like "Default Assignments" to group items -- Qt disabled QActions render
        the same way)."""
        a = QAction(text, self)
        a.setEnabled(False)
        menu.addAction(a)

    def _stub_act(self, menu, text: str, message: str) -> QAction:
        """A menu entry for a feature that isn't implemented yet: clicking it explains
        why, rather than being silently disabled with no feedback."""
        return self._act(menu, text, None, lambda: QMessageBox.information(self, text, message))

    def _update_history_actions(self) -> None:
        self.undo_act.setEnabled(self.ctl.can_undo())
        self.redo_act.setEnabled(self.ctl.can_redo())

    # ---- File ---------------------------------------------------------------
    def _build_file_menu(self) -> None:
        m = self.menuBar().addMenu("&File")
        self._act(m, "New", QKeySequence.StandardKey.New, self.new_project)
        self._act(m, "Open\u2026", QKeySequence.StandardKey.Open, self.open_project)
        self._act(m, "Save", QKeySequence.StandardKey.Save, self.save_project)
        self._act(m, "Save As\u2026", QKeySequence.StandardKey.SaveAs, self.save_project_as)
        self._act(m, "Collect Media Files\u2026", None, self._collect_media_files)
        m.addSeparator()
        self._act(m, "Import Media\u2026", None, self._import_media)
        self._act(m, "Import Maps\u2026", None, self._import_maps)
        m.addSeparator()
        self._stub_act(m, "Export As Video\u2026 (Pro+)",
                       "Not implemented: frame-accurate video export needs a capture + encoding "
                       "pipeline (e.g. ffmpeg) that isn't wired in yet.")
        self._act(m, "Export As Image\u2026", QKeySequence("Shift+Ctrl+P"), self._export_image)

    def _import_media(self) -> None:
        names, _ = QFileDialog.getOpenFileNames(
            self, "Import media", "",
            "Media (*.png *.jpg *.jpeg *.gif *.bmp *.webp *.mp4 *.mov *.m4v *.avi *.mkv *.webm)")
        if not names:
            return
        from vmapper.core.media import ImageSource, VideoSource
        from vmapper.core.model import new_id
        video_ext = (".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm")
        for name in names:
            src = VideoSource(name) if name.lower().endswith(video_ext) else ImageSource(name)
            self.ctl.media.add(new_id("media"), src)
        QMessageBox.information(self, "Import Media",
                                f"Added {len(names)} media item(s). Assign them to a shape from "
                                "the Effects panel's Media category.")

    def _import_maps(self) -> None:
        name, _ = QFileDialog.getOpenFileName(self, "Import maps from project", "",
                                              "VMapper (*.vmap *.json)")
        if not name:
            return
        from vmapper.core.model import Map, new_id
        from vmapper.core.model import Project as _Project
        other = _Project.load(Path(name))
        self.ctl.begin_change()
        n = 0
        for m in other.maps.values():
            # fresh ids for the map and every shape: the source file's new_id() counter
            # started from its own 1, so it can easily collide with this project's ids
            data = m.to_json()
            data["id"] = new_id("map")
            for sd in data["shapes"]:
                sd["id"] = new_id("shape")
            new_map = Map.from_json(data)
            self.ctl.project.maps[new_map.id] = new_map
            n += 1
        self.ctl.shapesChanged.emit()
        QMessageBox.information(self, "Import Maps", f"Imported {n} map(s) with fresh ids. Create "
                                "a sequence to use them (sequences aren't imported).")

    def _export_image(self) -> None:
        name, _ = QFileDialog.getSaveFileName(self, "Export as image", "output.png", "PNG (*.png)")
        if not name:
            return
        from vmapper.render.scene_view import SceneView
        cw, ch = self.ctl.project.canvas
        w, h = min(int(cw), 4096), min(int(ch), 4096)
        view = SceneView(self.ctl.project, self.ctl.sequence_id, animate=False, fixed_time=0.0,
                         media=self.ctl.media)
        view.resize(w, h)
        view.show()

        def grab_and_save() -> None:
            view.grabFramebuffer().save(name)
            view.close()
        QTimer.singleShot(200, grab_and_save)

    def _collect_media_files(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Collect media files into\u2026")
        if not folder:
            return
        import shutil
        dest = Path(folder) / "Media"
        dest.mkdir(parents=True, exist_ok=True)
        n = 0
        for src in self.ctl.media.sources.values():
            path = getattr(src, "path", None)
            if path and Path(path).is_file():
                try:
                    shutil.copy2(path, dest / Path(path).name)
                    n += 1
                except OSError:
                    pass
        QMessageBox.information(self, "Collect Media Files", f"Copied {n} file(s) into {dest}.")

    # ---- Edit -----------------------------------------------------------
    def _build_edit_menu(self) -> None:
        e = self.menuBar().addMenu("&Edit")
        self.undo_act = self._act(e, "Undo", QKeySequence.StandardKey.Undo, self.ctl.undo)
        self.redo_act = self._act(e, "Redo", QKeySequence.StandardKey.Redo, self.ctl.redo)
        e.addSeparator()
        d = self._act(e, "Delete selection", QKeySequence.StandardKey.Delete, self.ctl.delete_selection)
        d.setShortcuts([QKeySequence.StandardKey.Delete, QKeySequence(Qt.Key.Key_Backspace)])
        self.ctl.historyChanged.connect(self._update_history_actions)
        self._update_history_actions()

    # ---- Controls ---------------------------------------------------------
    def _build_controls_menu(self) -> None:
        m = self.menuBar().addMenu("&Controls")
        self._section_label(m, "Default Assignments")
        self._act(m, "Keyboard Shortcuts List\u2026", QKeySequence("Ctrl+'"), self._show_shortcuts)
        m.addSeparator()
        self._section_label(m, "Custom Assignments")
        self._stub_act(m, "Edit Keyboard Assignments",
                       "Not implemented: there's no action-binding system yet beyond the built-in "
                       "shortcuts shown in Keyboard Shortcuts List.")
        self._stub_act(m, "Edit MIDI Assignments",
                       "Not implemented for discrete actions. MIDI already drives animated effect "
                       "parameters via the Effects panel's \u25cf \"learn\" button.")
        self._stub_act(m, "Edit OSC Assignments",
                       "Not implemented for discrete actions (same as MIDI assignments).")
        self._stub_act(m, "Edit DMX Assignments",
                       "Not implemented. vmapper's Art-Net input drives animated parameters, not "
                       "a DMX-channel-to-action binding editor.")
        m.addSeparator()
        self._stub_act(m, "Controls Settings\u2026", "Not implemented yet.")

    def _show_shortcuts(self) -> None:
        rows = [
            ("C / S / A", "Set active point tangent: Corner / Symmetric / Asymmetric"),
            ("W", "Toggle warp-handle editing on the open output"),
            ("Shift+Click", "Add to selection"),
            ("Delete / Backspace", "Delete selection"),
            ("Cmd+Z", "Undo"), ("Shift+Cmd+Z", "Redo"),
            ("Cmd+N / Cmd+O / Cmd+S", "New / Open / Save project"),
            ("Shift+Cmd+P", "Export as image"),
            ("Cmd+M", "Toggle magnet snap"), ("Cmd+0", "Zoom to fit"),
            ("Cmd++ / Cmd+-", "Zoom in / out"),
            ("Esc", "Close full-screen output"),
        ]
        text = "\n".join(f"{k:<22} {v}" for k, v in rows)
        QMessageBox.information(self, "Keyboard Shortcuts List", text)

    # ---- Output ---------------------------------------------------------
    def _build_output_menu(self) -> None:
        out = self.menuBar().addMenu("&Output")
        self.live_act = self._checkable_act(out, "Live preview (canvas follows show)", False,
                                            self._toggle_live)
        out.addSeparator()

        self._section_label(out, "Display")
        self.screen_menu = out.addMenu("Fullscreen")
        self._populate_screens()
        self._act(out, "Windowed", None, self._open_output_windowed)
        self._act(out, "Setup\u2026", None, self._open_output_setup)
        out.addSeparator()
        self._act(out, "Identify displays", None, self._identify_displays)
        out.addSeparator()

        self._section_label(out, "Sharing")
        self._stub_act(out, "Enable Syphon",
                       "Publishing vmapper's own output as a Syphon server isn't implemented yet "
                       "(vmapper can already *consume* a Syphon source as media input).")
        self._stub_act(out, "Enable NDI",
                       "Publishing vmapper's own output as an NDI sender isn't implemented yet "
                       "(vmapper can already *consume* an NDI source as media input).")
        out.addSeparator()

        self._section_label(out, "Overlay")
        self.show_cursor_act = self._checkable_act(out, "Show Canvas Cursor",
                                                    self.ctl.project.output_show_cursor,
                                                    self._toggle_show_cursor)
        self.show_geometry_out_act = self._checkable_act(out, "Show Canvas Geometry",
                                                          self.ctl.project.output_show_geometry,
                                                          self._toggle_output_show_geometry)
        self.show_selection_act = self._checkable_act(out, "Show Canvas Selection Highlight",
                                                       self.ctl.project.output_show_selection_highlight,
                                                       self._toggle_show_selection_highlight)
        self.show_testcard_act = self._checkable_act(out, "Show Test Card",
                                                      self.ctl.project.show_test_card,
                                                      self._toggle_show_test_card)
        out.addSeparator()

        self.warp_edit_act = self._act(out, "Edit warp handles (W)", QKeySequence(Qt.Key.Key_W),
                                       self._toggle_warp_edit)
        self.warp_edit_act.setCheckable(True)
        self.warp_edit_act.setEnabled(False)
        self.warp_edit_act.setShortcutContext(Qt.ShortcutContext.ApplicationShortcut)
        self._act(out, "Close output", None, self._close_output)

    def _populate_screens(self) -> None:
        self.screen_menu.clear()
        group = QActionGroup(self)
        for i, screen in enumerate(QApplication.screens()):
            g = screen.geometry()
            a = QAction(f"Screen {i + 1}  ({g.width()}\u00d7{g.height()})", self)
            a.triggered.connect(lambda _c=False, s=screen: self._open_output(s))
            group.addAction(a)
            self.screen_menu.addAction(a)

    def _identify_displays(self) -> None:
        self._identify_widgets = []
        for i, screen in enumerate(QApplication.screens()):
            w = QLabel(str(i + 1), None)
            w.setAlignment(Qt.AlignmentFlag.AlignCenter)
            w.setStyleSheet("background: #ff9f0a; color: #141414; font-size: 96px; "
                           "font-weight: 800; border-radius: 16px;")
            w.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint |
                            Qt.WindowType.Tool)
            w.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
            g = screen.geometry()
            size = max(120, min(g.width(), g.height()) // 3)
            w.setFixedSize(size, size)
            w.move(g.x() + (g.width() - size) // 2, g.y() + (g.height() - size) // 2)
            w.show()
            self._identify_widgets.append(w)
        QTimer.singleShot(1800, self._clear_identify_displays)

    def _clear_identify_displays(self) -> None:
        for w in getattr(self, "_identify_widgets", []):
            w.close()
        self._identify_widgets = []

    def _toggle_show_cursor(self, on: bool) -> None:
        self.ctl.project.output_show_cursor = on
        if self._output is not None:
            self._output.apply_cursor_visibility()

    def _toggle_output_show_geometry(self, on: bool) -> None:
        self.ctl.project.output_show_geometry = on
        if self._output is not None and self._output.display_overlay is not None:
            self._output.display_overlay.update()

    def _toggle_show_selection_highlight(self, on: bool) -> None:
        self.ctl.project.output_show_selection_highlight = on
        if self._output is not None and self._output.display_overlay is not None:
            self._output.display_overlay.update()

    def _toggle_show_test_card(self, on: bool) -> None:
        self.ctl.project.show_test_card = on
        if self._output is not None and self._output.display_overlay is not None:
            self._output.display_overlay.update()

    def _open_output_windowed(self) -> None:
        screen = (self._output.screen() if self._output is not None and self._output.screen()
                 else QApplication.primaryScreen())
        self._close_output()
        self._output = OutputWindow(self.ctl.project, self.show_obj, screen, ctl=self.ctl)
        self._output.on_closed = self._on_output_closed
        self._output.scene.set_media(self.ctl.media)
        self._warp_dock.show()
        self.warp_edit_act.setEnabled(True)
        self._output.set_warp_edit_mode(self.warp_edit_act.isChecked())
        self._output.show_windowed()

    def _open_output_setup(self) -> None:
        from vmapper.ui.output_setup_dialog import OutputSetupDialog
        current_name = (self._output.screen().name()
                        if self._output is not None and self._output.screen() else None)
        dlg = OutputSetupDialog(self.ctl, QApplication.screens(), current_name, self)
        dlg.exec()
        self.warp_panel._reload()
        self.canvas.scene.update()
        self.canvas.overlay.update()
        if self._output is not None:
            self._output.apply_cursor_visibility()
            self._output.scene.update()
            if self._output.display_overlay is not None:
                self._output.display_overlay.update()
            screen = dlg.selected_screen()
            if screen is not None and dlg.result() == QDialog.DialogCode.Accepted:
                self._output.setScreen(screen)
                if self._output.isFullScreen():
                    self._output.setGeometry(screen.geometry())

    # ---- View -------------------------------------------------------------
    def _build_view_menu(self) -> None:
        v = self.menuBar().addMenu("&View")
        self._section_label(v, "Canvas Background")
        self._stub_act(v, "Show Preview", "Not implemented yet.")
        v.addSeparator()
        self._checkable_act(v, "Show All Centers", self.canvas.overlay.show_all_centers,
                            self._toggle_show_all_centers)
        self._checkable_act(v, "Show Geometry", self.canvas.overlay.show_geometry,
                            self._toggle_show_geometry_editor)
        screens_act = self._checkable_act(v, "Show Screens", False, lambda _on: None)
        screens_act.setEnabled(False)
        screens_act.setToolTip("Only one output screen is supported currently.")
        v.addSeparator()
        self.show_image_act = self._checkable_act(v, "Show Image", self.ctl.project.bg_image.visible,
                                                  self._toggle_show_image)
        self._act(v, "Image Settings\u2026", None, self._open_image_settings)
        v.addSeparator()
        self._act(v, "Zoom In", QKeySequence.StandardKey.ZoomIn, lambda: self.canvas.zoom_in())
        self._act(v, "Zoom Out", QKeySequence.StandardKey.ZoomOut, lambda: self.canvas.zoom_out())
        self._act(v, "Zoom to Fit", QKeySequence("Ctrl+0"), lambda: self.canvas.zoom_to_fit())
        v.addSeparator()
        self._checkable_act(v, "Enable Magnet Snap", self.canvas.overlay.magnet_enabled,
                            self._toggle_magnet, QKeySequence("Ctrl+M"))
        self._act(v, "Enter Full Screen", QKeySequence("Ctrl+Meta+F"), self._toggle_main_fullscreen)

    def _toggle_show_all_centers(self, on: bool) -> None:
        self.canvas.overlay.show_all_centers = on
        self.canvas.overlay.update()

    def _toggle_show_geometry_editor(self, on: bool) -> None:
        self.canvas.overlay.show_geometry = on
        self.canvas.overlay.update()

    def _toggle_magnet(self, on: bool) -> None:
        self.canvas.overlay.magnet_enabled = on

    def _toggle_show_image(self, on: bool) -> None:
        self.ctl.project.bg_image.visible = on
        self.canvas.overlay.update()

    def _open_image_settings(self) -> None:
        from vmapper.ui.image_settings_dialog import ImageSettingsDialog
        dlg = ImageSettingsDialog(self.ctl.project, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.show_image_act.setChecked(self.ctl.project.bg_image.visible)
        self.canvas.overlay.update()

    def _toggle_main_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    # ---- frame loop -----------------------------------------------------
    def _on_frame(self) -> None:
        import time
        now = time.monotonic()
        dt = 0.0 if not self._last else min(0.1, now - self._last)
        self._last = now
        self.show_obj.tick(dt)
        self.ctl.media.advance(dt)
        self.ctl.timeline_audio.sync(self.show_obj)
        self.ctl.audio_analyzer.update(self.show_obj, dt)
        self.timeline.refresh()
        self.sequencer_panel.refresh_playing()
        self.audio_tempo_panel.refresh()
        if self._live:
            self.canvas.overlay.hide()

    def _wire_sequence_audio(self) -> None:
        """Per-sequence audio follows the Show: starts when a sequence becomes displayed
        (or is re-triggered by a Play cue). The sequence already showing at startup counts
        as displayed, so giving it audio plays it right away."""
        audio = self.ctl.sequence_audio
        self.show_obj.on_displayed_changed.append(audio.on_displayed)
        self.show_obj.on_sequence_replayed.append(lambda sid: audio.on_displayed(sid, restart=True))
        audio.displayed = self.show_obj.displayed
        self.show_obj.source_end_counts = self._source_end_counts

    def _source_end_counts(self, sid: str) -> list[int]:
        """`ended_count` of every media source shown by a sequence (Autopilot "Source")."""
        seq = self.ctl.project.sequences.get(sid)
        if seq is None:
            return []
        shapes = self.ctl.project.maps[seq.map_id].shapes
        ids = {st.media_id for g in seq.groups for shid in g.shape_ids if shid in shapes
               for st in shapes[shid].effects.values() if st.enabled and st.media_id}
        srcs = [self.ctl.media.get(m) for m in sorted(ids)]
        return [s.ended_count for s in srcs if s is not None and s.kind == "video"]

    def _rebuild_show(self) -> None:
        self.show_obj = Show(self.ctl.project)
        self._wire_sequence_audio()
        self.timeline.show_obj = self.show_obj
        self.timeline.ruler.show_obj = self.show_obj
        self.audio_tempo_panel.show_obj = self.show_obj
        if self._output is not None:
            self._output.scene.project = self.ctl.project    # projectChanged can swap the object itself
            self._output.scene.set_show(self.show_obj)
        if self._live:
            self.canvas.scene.set_show(self.show_obj)

    def _toggle_live(self, on: bool) -> None:
        self._live = on
        self.canvas.scene.set_show(self.show_obj if on else None)
        self.canvas.overlay.setVisible(not on)

    # ---- output ---------------------------------------------------------
    def _on_warp_changed(self) -> None:
        if self._output is not None:
            self._output.scene.update()

    def _open_output(self, screen) -> None:
        self._close_output()
        self._output = OutputWindow(self.ctl.project, self.show_obj, screen, ctl=self.ctl)
        self._output.on_closed = self._on_output_closed
        self._output.scene.set_media(self.ctl.media)
        self._warp_dock.show()
        self.warp_edit_act.setEnabled(True)
        self._output.set_warp_edit_mode(self.warp_edit_act.isChecked())
        self._output.show_fullscreen()

    def _close_output(self) -> None:
        if self._output is not None:
            out, self._output = self._output, None
            out.on_closed = None   # avoid a second call back into _on_output_closed
            out.close()
        self.warp_edit_act.setEnabled(False)

    def _on_output_closed(self) -> None:
        """Called from OutputWindow.closeEvent for any close path (Esc, native close)."""
        self._output = None
        self.warp_edit_act.setEnabled(False)

    def _toggle_warp_edit(self, on: bool) -> None:
        if self._output is not None:
            self._output.set_warp_edit_mode(on)

    # ---- file -----------------------------------------------------------
    def new_project(self) -> None:
        self.ctl.set_project(Project.new())
        self._path = None
        self._update_title()

    def open_project(self) -> None:
        name, _ = QFileDialog.getOpenFileName(self, "Open project", "", "VMapper (*.vmap *.json)")
        if name:
            self.ctl.set_project(Project.load(Path(name)))
            self._path = Path(name)
            self._update_title()

    def save_project(self) -> None:
        if self._path is None:
            self.save_project_as()
        else:
            self.ctl.project.save(self._path)

    def save_project_as(self) -> None:
        name, _ = QFileDialog.getSaveFileName(self, "Save project", "untitled.vmap", "VMapper (*.vmap)")
        if name:
            self._path = Path(name)
            self.ctl.project.save(self._path)
            self._update_title()

    def _update_title(self) -> None:
        self.setWindowTitle(f"VMapper \u2014 {self._path.name if self._path else 'untitled'}")

    def closeEvent(self, e) -> None:
        self._close_output()
        super().closeEvent(e)
