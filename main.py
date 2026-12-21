#!/usr/bin/env python3
"""
Gleek3Deek - ultra-light native 3D asset manager + viewer.

    pip install PySide6 vtk numpy
    # optional extras:
    pip install assimp-py      # in-process FBX / 3DS / LWO / DAE / etc. via Assimp
    pip install cadquery       # STEP/STP fallback if VTK has no OpenCASCADE module

    python main.py [optional_folder_or_file] [--present]
    # --present: open straight into presentation mode (F11) -- just the model, full screen, no chrome
"""

from __future__ import annotations

import html
import os
import shutil
import sys
import tempfile
import traceback
from pathlib import Path

import extras_path

extras_path.add_extras()                                         # packages installed beside the program (the ray tracer)

if len(sys.argv) > 1 and sys.argv[1] == "mitsuba-probe":       # tries to start the ray tracer in a process of its own (see mitsuba_probe.py)
    from mitsuba_probe import main as _mitsuba_probe_main
    sys.exit(_mitsuba_probe_main(sys.argv[2:]))

if len(sys.argv) > 2 and sys.argv[1] == "mitsuba-worker":       # the ray tracer in its own process (see mitsuba_worker.py)
    from mitsuba_worker import main as _mitsuba_worker_main
    sys.exit(_mitsuba_worker_main(sys.argv[2:]))

if len(sys.argv) > 1 and sys.argv[1] == "mitsuba-diag":        # tries the ray tracer's start-up in four set-ups and writes a report to the temp folder
    from mitsuba_probe import diag as _mitsuba_diag
    sys.exit(_mitsuba_diag(sys.argv[2:]))

if len(sys.argv) > 1 and sys.argv[1] == "xatlas-worker":      # the UV generator's separate xatlas process: no window, no Qt
    from xatlas_worker import main as _xatlas_worker_main
    sys.exit(_xatlas_worker_main(sys.argv[2:]))

if len(sys.argv) > 1 and sys.argv[1] == "formats-check":       # do the optional USD / CAD packages work here? (used by install_formats_exe.bat)
    from formats_check import main as _formats_check_main
    sys.exit(_formats_check_main(sys.argv[2:]))

if len(sys.argv) > 1 and sys.argv[1] == "mcp":                  # the MCP server (stdio): no window, no Qt; needs the optional 'mcp' package
    from mcp_server import main as _mcp_main
    sys.exit(_mcp_main(sys.argv[2:]))

if len(sys.argv) > 1 and sys.argv[1] == "visual-index":        # build/search the local visual-search index: no window, no Qt; needs torch + open-clip-torch
    from visual_index_cli import run as _visual_index_run
    sys.exit(_visual_index_run(sys.argv[2:]))

if any(a in ("--version", "--list-formats") for a in sys.argv[1:]):   # answers at once, in any mode, without opening anything
    import cli_info
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    print(cli_info.version_text() if "--version" in sys.argv[1:] else cli_info.formats_text())
    sys.exit(0)

if len(sys.argv) > 3 and sys.argv[1] == "cad-worker":          # the CAD (OpenCASCADE) reader's separate process: no window, no Qt
    extras_path.prefer_extras_for_cad()                          # run.bat: cadquery with its own matching VTK from `extras`, if installed
    from formats import cad_worker
    sys.exit(cad_worker(sys.argv[2], sys.argv[3]))


from PySide6.QtCore import (
    QByteArray, QDir, QEasingCurve, QEvent, QFile, QFileSystemWatcher, QMimeData, QObject, QSettings, QStandardPaths,
    Qt, QThreadPool, QTimer, QUrl, QVariantAnimation, Signal)
from settings_isolation import app_settings
from PySide6.QtGui import QColor, QDesktopServices, QFont, QIcon, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtCore import QPointF, QRectF, QSize
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QTextBrowser, QComboBox, QDialog, QFileDialog, QInputDialog, QLineEdit, QMenu, QMessageBox,
    QPushButton, QSizePolicy, QSlider, QTabWidget)
from PySide6.QtWidgets import QDockWidget, QScrollArea, QTabBar
from PySide6.QtWidgets import (
    QApplication, QFileSystemModel, QFrame, QHBoxLayout, QLabel, QListView, QListWidget, QListWidgetItem,
    QHeaderView, QMainWindow, QSplitter, QStackedWidget, QToolButton, QTreeView, QVBoxLayout, QWidget,
    QAbstractItemView, QStyle, QStyledItemDelegate, QStyleOptionViewItem)
import vtkmodules.vtkRenderingOpenGL2  # noqa: F401  (registers GL backend)
import vtkmodules.vtkInteractionStyle  # noqa: F401  (registers styles)
import vtkmodules.vtkRenderingFreeType  # noqa: F401  (text for the axes gizmo)
from formats import ALL_EXTS, asset_ext
import fileops
import folderops
from preview import PreviewPane
from compare import CameraLink, neighbour
from panels import BatchRenameDialog, TagsDialog, TransferDialog
from library import (
    COLORS, Library, parse_query, push_recent, query_is_empty, resolve_library_path, split_tags)
from gallery import Gallery, LoadTask, asset_icon, drop_plan, ORIENT, SORTS, ThumbnailManager, _setting_int, scan_assets
from procedural_pano import is_procedural
from viewer import ABOUT, APP_NAME, Viewer
from main_widgets import AboutDialog, DARK_QSS, FavouriteDelegate, FolderTree, Pane, PanelDock, ShortcutsDialog, TabDragOut, _ICON_CACHE, _draw_tool_icon, about_html, fileops_companion_count, tool_icon
from main_panes import PanesMixin
from main_docks import DocksMixin
from main_files import FileActionsMixin
from main_folders import FolderActionsMixin
from main_library import LibraryMixin
from main_nav import NavigationMixin
from main_viewer import ViewerOpsMixin
from settings_util import setting_bool


# (without PySide6, as on the test servers, QMainWindow is a stand-in that cannot be a base class)
_QtMain = QMainWindow if isinstance(QMainWindow, type) else object


class MainWindow(PanesMixin, DocksMixin, FileActionsMixin, FolderActionsMixin, LibraryMixin, NavigationMixin, ViewerOpsMixin,
                  _QtMain):
    def __init__(self, start: str | None):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1360, 820)
        self.settings = app_settings()
        self.pool = QThreadPool.globalInstance()
        self.token = 0
        self.current_path = ""
        self._tasks: dict[int, LoadTask] = {}
        # tags, colour labels and ratings: one JSON file next to the program (never inside a model file)
        base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
        fallback = QStandardPaths.writableLocation(QStandardPaths.AppDataLocation) or str(Path.home())
        self.library = Library(resolve_library_path(str(base), fallback,
                                                    str(self.settings.value("library_path", "") or "")))
        self._virtual_query = ""
        if self.library.notice or self.library.error:
            QTimer.singleShot(0, lambda: self.statusBar().showMessage(self.library.notice or self.library.error, 15000))

        # ---- left: file tree
        self.fs = QFileSystemModel()
        self.fs.setFilter(QDir.AllDirs | QDir.Files | QDir.NoDotAndDotDot)
        self.fs.setNameFilters([f"*{e}" for e in sorted(ALL_EXTS)])
        self.fs.setNameFilterDisables(False)  # hide non-3D files
        self.fs.setRootPath("")
        self.tree = FolderTree()
        self.tree.setModel(self.fs)
        self.fav_delegate = FavouriteDelegate(self.tree)
        self.tree.setItemDelegate(self.fav_delegate)
        self.tree.setRootIndex(self.fs.index(""))
        for c in (1, 2, 3):
            self.tree.hideColumn(c)
        self.tree.setHeaderHidden(True)
        hdr = self.tree.header()                       # deep or long paths scroll sideways instead of being cut off
        hdr.setStretchLastSection(False)
        hdr.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.tree.setTextElideMode(Qt.ElideNone)
        self.tree.setUniformRowHeights(True)
        self.tree.setAnimated(False)
        self.tree.selectionModel().currentChanged.connect(self._tree_changed)
        self.tree.doubleClicked.connect(self._tree_double)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        self.fav_label = QLabel("★ Favourites")
        self.fav_label.setObjectName("barLabel")
        self.fav_list = QListWidget()
        self.fav_list.setObjectName("favList")
        self.fav_list.setMaximumHeight(132)
        # Newspaper-style columns (fills one column top to bottom, then wraps to the next) instead of one long
        # single-column list, so the fixed height shows more favourites at once and widening the sidebar
        # (it's in a resizable splitter) reveals further columns rather than just adding empty space.
        self.fav_list.setFlow(QListView.Flow.TopToBottom)
        self.fav_list.setWrapping(True)
        self.fav_list.setResizeMode(QListView.ResizeMode.Adjust)
        self.fav_list.setUniformItemSizes(True)
        self.fav_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.fav_list.itemClicked.connect(lambda it: self._open_folder_entry(it.data(Qt.UserRole)))
        self.fav_list.customContextMenuRequested.connect(self._fav_list_menu)
        self.left_panel = QWidget()
        lp = QVBoxLayout(self.left_panel)
        lp.setContentsMargins(0, 0, 0, 0)
        lp.setSpacing(2)
        lp.addWidget(self.fav_label)
        lp.addWidget(self.fav_list)
        lp.addWidget(self.tree, 1)

        # ---- right: gallery page (toolbar + grid) and viewer, stacked
        self._galleries: list = []                   # the panes: one gallery, or two in dual-pane mode
        self._panes: list = []
        self._active = 0
        first = self._make_gallery()
        self.tree.files_dropped.connect(self._files_dropped)
        self.thumbs = ThumbnailManager()
        import formats as _formats
        _formats.CAD_CACHE_DIR = self.thumbs.cache_dir.parent / "cad"       # converted STEP / IGES / BREP meshes, capped at 2 GB
        self._apply_thumb_look()
        self.thumbs.ready.connect(self._thumb_ready)

        self.gallery_page = QWidget()
        gl = QVBoxLayout(self.gallery_page)
        gl.setContentsMargins(0, 0, 0, 0)
        gl.setSpacing(0)
        bar = QFrame()
        bar.setObjectName("galleryBar")
        bl = QVBoxLayout(bar)                  # two rows: the address bar on top, the tools below it
        bl.setContentsMargins(10, 6, 10, 6)
        bl.setSpacing(6)
        row1, row2 = QHBoxLayout(), QHBoxLayout()
        row1.setSpacing(8)
        row2.setSpacing(8)
        bl.addLayout(row1)
        bl.addLayout(row2)
        self.up_btn = QToolButton()
        self.up_btn.setObjectName("upBtn")
        self.up_btn.setArrowType(Qt.ArrowType.UpArrow)
        self.up_btn.setToolTip("Go to the parent folder  (Alt+Up)")
        self.up_btn.clicked.connect(self._go_up)
        self.back_btn = QToolButton()
        self.back_btn.setObjectName("upBtn")
        self.back_btn.setArrowType(Qt.ArrowType.LeftArrow)
        self.back_btn.setToolTip("Back to the previous folder  (Alt+Left)")
        self.back_btn.clicked.connect(lambda: self._history_go(-1))
        self.fwd_btn = QToolButton()
        self.fwd_btn.setObjectName("upBtn")
        self.fwd_btn.setArrowType(Qt.ArrowType.RightArrow)
        self.fwd_btn.setToolTip("Forward to the next folder  (Alt+Right)")
        self.fwd_btn.clicked.connect(lambda: self._history_go(1))
        self.back_btn.setEnabled(False)
        self.fwd_btn.setEnabled(False)
        self.address = QLineEdit()
        self.address.setObjectName("addressBar")
        self.address.setPlaceholderText("Type a folder path and press Enter…")
        self.address.setClearButtonEnabled(True)
        self.address.setToolTip("Type or paste a folder path and press Enter  (Alt+D to jump here)")
        self.address.returnPressed.connect(self._address_entered)
        self.address.textEdited.connect(lambda _t: self._address_error(False))
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search…  tag:rock  rating:>=4  color:red")
        self.search.setToolTip("Words match the file name or its tags.\n"
                               "tag:name   -tag:name   color:red   rating:4   rating:>=3\n"
                               "Use quotes for several words: tag:\"hard surface\"")
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(480)
        self.library_btn = QToolButton()
        self.library_btn.setText("Library ▾")
        self.library_btn.setToolTip("Tags, colour labels, ratings and smart folders")
        self.library_btn.setPopupMode(QToolButton.InstantPopup)
        self.library_menu = QMenu(self.library_btn)
        self.library_menu.aboutToShow.connect(self._build_library_menu)
        self.library_btn.setMenu(self.library_menu)
        self.search.textChanged.connect(lambda t: self.gallery.set_filter(t))
        self.sort_box = QComboBox()
        self.sort_box.addItems([s[0] for s in SORTS])
        self.sort_box.setCurrentIndex(min(_setting_int(self.settings, "sort_idx", 0), len(SORTS) - 1))
        self.gallery.set_sort(self.sort_box.currentIndex())
        self.sort_box.currentIndexChanged.connect(self._sort_changed)
        self.count_label = QLabel("")
        self.count_label.setObjectName("barLabel")
        size_label = QLabel("Size")
        size_label.setObjectName("barLabel")
        self.size_slider = QSlider(Qt.Horizontal)
        self.size_slider.setRange(64, 192)
        self.size_slider.setFixedWidth(120)
        self.size_slider.setToolTip("Card size")
        card = _setting_int(self.settings, "card_px", 88)
        self.size_slider.setValue(max(64, min(card, 192)))
        self.gallery.set_card_size(self.size_slider.value())
        self.size_slider.valueChanged.connect(self._size_changed)
        row1.addWidget(self.back_btn)
        row1.addWidget(self.fwd_btn)
        row1.addWidget(self.up_btn)
        row1.addWidget(self.address, 1)
        self.dual_btn = QToolButton()
        self.swap_btn = QToolButton()
        self.copy_btn = QToolButton()
        self.move_btn = QToolButton()
        for b in (self.dual_btn, self.swap_btn, self.copy_btn, self.move_btn):
            b.setObjectName("paneBtn")
            b.setIconSize(QSize(22, 22))
            row1.addWidget(b)
        self.dual_btn.setCheckable(True)
        self.dual_btn.setIcon(tool_icon("split"))
        self.dual_btn.setToolTip("Two folders side by side  (F3)\nF6 switches between the panes.")
        self.dual_btn.toggled.connect(self._set_dual)
        self.swap_btn.setIcon(tool_icon("swap"))
        self.swap_btn.setToolTip("Swap the two panes  (left <-> right)")
        self.swap_btn.clicked.connect(self._swap_panes)
        self.copy_btn.clicked.connect(lambda: self._pane_button(False))
        self.move_btn.clicked.connect(lambda: self._pane_button(True))
        for b in (self.swap_btn, self.copy_btn, self.move_btn):
            b.hide()
        row2.addWidget(self.search, 1)
        row2.addWidget(self.sort_box)
        row2.addSpacing(30)                    # room between the sort box and Library
        row2.addWidget(self.library_btn)
        self.related_btn = QToolButton()
        self.related_btn.setObjectName("toggleBtn")
        self.related_btn.setText("Related files")
        self.related_btn.setCheckable(True)
        self.related_btn.setToolTip("Also show the pictures, .mtl, .json and .bin files that sit next to the models.\n"
                                    "Double-click one to open it with its default app.")
        self.related_btn.setChecked(self.settings.value("gallery_related", False, type=bool))
        self.related_btn.toggled.connect(self._related_toggled)
        self.sub_btn = QToolButton()
        self.sub_btn.setObjectName("toggleBtn")
        self.sub_btn.setText("Sub-folders")
        self.sub_btn.setCheckable(True)
        self.sub_btn.setToolTip("Show the models of this folder and of every folder inside it together, as one list.\n"
                                "It is not updated by itself; press Ctrl+R to look again.  (Ctrl+Shift+F)")
        self.sub_btn.setChecked(self.settings.value("gallery_recursive", False, type=bool))
        self.sub_btn.toggled.connect(self._sub_toggled)
        self.preview_btn = QToolButton()
        self.preview_btn.setObjectName("paneBtn")                 # an icon button like the side-by-side one, beside it
        self.preview_btn.setIcon(tool_icon("preview"))
        self.preview_btn.setIconSize(QSize(22, 22))
        self.preview_btn.setCheckable(True)
        self.preview_btn.setToolTip("Preview pane  (F4)\nShows the selected file beside the gallery: a picture, "
                                    "text, or a model's thumbnail.")
        self.details_btn = QToolButton()
        self.details_btn.setObjectName("paneBtn")                 # icon button, like Preview/side-by-side: unlike
        self.details_btn.setIcon(tool_icon("details"))             # Sub-folders/Related, "rows of a table" is a
        self.details_btn.setIconSize(QSize(22, 22))                # near-universal glyph, so it doesn't need a label
        self.details_btn.setCheckable(True)
        self.details_btn.setToolTip("A list with columns (name, type, size, modified, rating, tags) instead of "
                                    "thumbnails.\nClick a heading to sort; drag its edge to resize a column.  (F7)")
        self.details_btn.setChecked(self.settings.value("view_details", False, type=bool))
        self.details_btn.toggled.connect(self._details_toggled)
        row2.addWidget(self.sub_btn)
        row2.addWidget(self.related_btn)
        row1.insertWidget(row1.indexOf(self.dual_btn) + 1, self.preview_btn)
        # Details sits right beside Preview -- both are icon toggles for "see more about the selection", unlike
        # Sub-folders/Related (text toggles that change what the list itself contains, kept together in row 2)
        row1.insertWidget(row1.indexOf(self.preview_btn) + 1, self.details_btn)
        row2.addStretch(1)
        row2.addWidget(self.count_label)
        row2.addWidget(size_label)
        row2.addWidget(self.size_slider)
        gl.addWidget(bar)
        self.pane_split = QSplitter(Qt.Horizontal)
        self.pane_split.setChildrenCollapsible(False)
        self.pane_split.setHandleWidth(5)
        self._panes.append(Pane(first))
        self.pane_split.addWidget(self._panes[0])
        self.preview = PreviewPane()
        self.body_split = QSplitter(Qt.Horizontal)       # the panes, and the preview pane to their right
        self.body_split.setChildrenCollapsible(False)
        self.body_split.setHandleWidth(5)
        self.body_split.addWidget(self.pane_split)
        self.body_split.addWidget(self.preview)
        self.body_split.setStretchFactor(0, 1)
        self.body_split.setStretchFactor(1, 0)
        gl.addWidget(self.body_split, 1)
        self.preview_btn.toggled.connect(self._preview_toggled)
        QShortcut(QKeySequence("F4"), self.gallery_page, activated=self.preview_btn.toggle,
                  context=Qt.WidgetWithChildrenShortcut)
        QShortcut(QKeySequence("F7"), self.gallery_page, activated=self.details_btn.toggle,
                  context=Qt.WidgetWithChildrenShortcut)
        QShortcut(QKeySequence("Ctrl+Shift+F"), self.gallery_page, activated=self.sub_btn.toggle,
                  context=Qt.WidgetWithChildrenShortcut)
        self.size_slider.setEnabled(not self.details_btn.isChecked())
        self.preview_btn.setChecked(self.settings.value("preview_on", False, type=bool))
        self._preview_toggled(self.preview_btn.isChecked())

        self.viewer = Viewer()
        self.viewer.closed.connect(self.close_viewer)
        self.viewer.step.connect(self._step)
        self.viewer.message.connect(lambda m: self.statusBar().showMessage(m, 6000))
        self.viewer.notes_fallback_dir = os.path.join(self.library.root, "notes")
        self.viewer.notes_changed.connect(self._notes_changed)
        self.viewer.orientation_changed.connect(self.thumbs.refresh)
        self.viewer.about_requested.connect(self.show_about)
        self.viewer.panel_requested.connect(self._show_panel)
        self.viewer2 = None                          # the second pane of a side-by-side compare (made when first needed)
        self._link = None
        self._cmp_path = ""
        self._cmp_token = 10 ** 9                    # load numbers of the second pane, apart from the first's
        self._cmp_timer = QTimer(self)
        self._cmp_timer.setInterval(250)
        self._cmp_timer.timeout.connect(self._cmp_follow)
        self.viewer.compare_requested.connect(self._toggle_compare)
        self.viewer.act_link.toggled.connect(self._set_link)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.gallery_page)
        self.stack.addWidget(self.viewer)

        split = QSplitter()
        split.addWidget(self.left_panel)
        split.addWidget(self.stack)
        split.setStretchFactor(1, 1)
        split.setSizes([300, 1060])
        split.setChildrenCollapsible(False)
        holder = QWidget()                           # workspace + a slim edge button that stays visible
        hl = QHBoxLayout(holder)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(0)
        self.left_btn = QToolButton()                # slim edge button: hide / show the folder tree while viewing a model
        self.left_btn.setObjectName("leftBtn")
        self.left_btn.setFixedWidth(18)
        self.left_btn.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        self.left_btn.clicked.connect(self._toggle_left)
        self.left_btn.setVisible(False)
        hl.addWidget(self.left_btn)
        hl.addWidget(split, 1)
        self.drawer_btn = QToolButton()
        self.drawer_btn.setObjectName("drawerBtn")
        self.drawer_btn.setArrowType(Qt.ArrowType.RightArrow)
        self.drawer_btn.setFixedWidth(18)
        self.drawer_btn.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Expanding)
        self.drawer_btn.clicked.connect(self._toggle_drawer)
        hl.addWidget(self.drawer_btn)
        self.setCentralWidget(holder)

        # ---- viewer hotkeys: only enabled while the viewer is showing, so the
        #      tree and gallery keep normal keyboard navigation (arrows, type-ahead)
        v = self.viewer
        # (key, handler, short label for the Keyboard Shortcuts dialog -- see _shortcut_groups). Keep every real
        # binding in this one list (or in the handful of standalone QShortcuts just below it, which _shortcut_groups
        # also reads) rather than a second, hand-written reference: that's the only way the dialog can't drift out
        # of sync with the shortcuts the app actually has.
        bindings = [
            ("W", lambda: v.set_mode("wire"), "Wireframe"),
            ("Q", v.toggle_part_wire, "Part wireframe (UV tab only)"),
            ("P", lambda: v.set_mode("points"), "Points"),
            ("S", lambda: v.set_mode("surface"), "Shaded (surface)"),
            ("M", v.cycle_matcap, "Cycle MatCap presets"),
            ("R", v.reset_camera, "Reset camera"),
            ("O", v.toggle_orbit, "Auto-orbit"),
            ("B", v.cycle_background, "Cycle background"),
            ("A", v.act_axes.toggle, "Axes gizmo"),
            ("C", v.act_ortho.toggle, "Orthographic projection"),
            ("U", v.toggle_up_axis, "Toggle up axis (Y / Z)"),
            ("T", v.toggle_transparency, "Transparency"),
            ("F9", v.toggle_pathtrace, "Path tracing (Mitsuba)"),
            ("N", v.toggle_pt_denoise, "Path-trace denoising"),
            ("F12", v.save_screenshot, "Save screenshot"),
            ("Shift+F12", v.open_reference_sheet_dialog, "Reference sheet…"),
            ("Ctrl+F12", v.open_control_maps_dialog, "Control maps (depth / normal / lines)…"),
            ("Ctrl+Shift+F12", v.open_ai_panel, "AI render panel…"),
            ("Ctrl+C", v.copy_screenshot, "Copy screenshot to clipboard"),
            ("K", self._toggle_compare, "Side-by-side compare"),
            ("Shift+K", v.act_link.toggle, "Link cameras (compare view)"),
            ("Left", lambda: self._step(-1), "Previous file in this folder"),
            ("Right", lambda: self._step(1), "Next file in this folder"),
            ("E", v.open_matcap_editor, "MatCap editor…"),
            ("L", v.toggle_environment, "Environment lighting"),
            ("Shift+L", v.open_environment_panel, "Environment panel…"),
            ("Ctrl+L", v.cycle_lighting_preset, "Cycle lighting presets"),
            ("I", v.toggle_info, "Model info overlay"),
            ("G", v.toggle_grid, "Ground grid"),
            ("F", v.fit_view, "Fit view (selection, else whole model)"),
            ("Home", v.fit_model, "Fit whole model"),
            ("Shift+F", v.fit_model, "Fit whole model"),
            ("H", v.toggle_turntable, "Turntable (drag locks to the horizon)"),
            ("F11", self.toggle_presentation_mode, "Presentation mode (hide panels)"),
            ("V", v.cycle_view_channel, "Cycle view channel (albedo / normals / outline)"),
            ("D", v.toggle_split, "Split view"),
            ("Shift+D", v.cycle_split_style, "Cycle split style"),
            ("Shift+U", v.toggle_uv_view, "UV view"),
            ("Shift+M", v.open_materials_panel, "Materials panel…"),
            ("Shift+R", v.toggle_measure_mode, "Measure mode"),
            ("Shift+W", v.toggle_edges, "Sharp edges"),
            ("Shift+G", v.open_scene_panel, "Scene panel…"),
            ("Esc", self._escape, "Cancel current mode / close overlay"),
        ]
        for i, key in enumerate(("front", "back", "right", "left", "top", "bottom", "iso"), 1):
            bindings.append((str(i), (lambda k=key: v.set_view(k)), f"{key.capitalize()} view"))
        for n in (1, 2, 3):                        # saved camera views
            bindings.append((f"Ctrl+Shift+{n}", (lambda n=n: v.save_bookmark(n)), f"Save camera bookmark {n}"))
            bindings.append((f"Alt+{n}", (lambda n=n: v.go_bookmark(n)), f"Go to camera bookmark {n}"))
        QShortcut(QKeySequence("F3"), self, activated=self.dual_btn.toggle)
        QShortcut(QKeySequence("F6"), self, activated=self._switch_pane)
        QShortcut(QKeySequence("Alt+Left"), self, activated=lambda: self._history_go(-1))
        QShortcut(QKeySequence("Alt+Right"), self, activated=lambda: self._history_go(1))
        QShortcut(QKeySequence("Alt+D"), self, activated=self._focus_address)
        QShortcut(QKeySequence("Alt+Up"), self, activated=self._go_up)
        # Not built from `bindings` (these use QShortcut's own `self`/gallery_page `context=` targeting, set up
        # earlier alongside the widgets they toggle): listed here too, by hand, purely so the Keyboard Shortcuts
        # dialog mentions them. If one of these ever changes, _shortcut_groups below needs updating to match --
        # unlike `bindings`, this one pair of lists isn't self-keeping-in-sync.
        self._nav_shortcuts = [("F3", "Dual pane"), ("F6", "Switch active pane"),
                               ("Alt+Left", "Back in folder history"), ("Alt+Right", "Forward in folder history"),
                               ("Alt+D", "Focus the address bar"), ("Alt+Up", "Go to parent folder")]
        self._gallery_shortcuts = [("F4", "Preview panel"), ("F7", "Details (list) view"), ("Ctrl+Shift+F", "Include subfolders")]
        self._viewer_bindings = bindings            # kept for the Keyboard Shortcuts dialog (see _shortcut_groups)
        self._viewer_shortcuts = [QShortcut(QKeySequence(k), self, activated=fn)
                                  for k, fn, _label in bindings]
        # Watch the open file for external changes (off by default: a reload the user didn't ask for is exactly the
        # kind of surprise the old hover-preview was removed for, so this one needs an explicit opt-in).
        self._watch_on = setting_bool(self.settings, "watch_on", False)
        self._watcher = QFileSystemWatcher(self)
        self._watcher.fileChanged.connect(self._on_watched_file_changed)
        self._watch_timer = QTimer(self)
        self._watch_timer.setSingleShot(True)
        self._watch_timer.timeout.connect(self._reload_watched_file)
        self._build_docks()
        self._build_menus()
        self._sync_shortcuts()

        self.statusBar().setStyleSheet("color:#7c8794;")
        self._restore(start)
        if setting_bool(self.settings, "dual_on", False):
            self.dual_btn.setChecked(True)
        self._drawer_animate_ok = True               # animate from now on, not while starting up

    # ----- the pane buttons (swap, copy / move to the other pane) and folder history (back / forward)
    _hist_nav = False

    def _build_menus(self):
        """A real menu bar so everything is reachable by mouse, keyboard and screen readers."""
        mb = self.menuBar()
        fm = mb.addMenu("&File")
        act = fm.addAction("Open folder…")
        act.setShortcut(QKeySequence("Ctrl+O"))
        act.triggered.connect(self._choose_folder)
        self.act_export = fm.addAction("Export / convert…")
        self.act_export.setShortcut(QKeySequence("Ctrl+E"))
        self.act_export.triggered.connect(lambda _checked=False: self.viewer.open_export_dialog())   # the menu passes a 'checked' flag; it must not reach `only`
        self.act_export.setEnabled(False)
        fm.addAction(self.viewer.act_save_shot)
        fm.addAction(self.viewer.act_copy_shot)
        self.act_export_turn = fm.addAction("Export animation…")           # a GIF / MP4 / PNG frames: the model turning and/or exploding
        self.act_export_turn.triggered.connect(self.viewer.open_turntable_dialog)
        self.act_export_turn.setEnabled(False)
        self.act_contact = fm.addAction("Contact sheet of the shown models…")   # one picture of the gallery's thumbnails
        self.act_contact.triggered.connect(self._contact_sheet)
        fm.addSeparator()
        self.act_watch = fm.addAction("Watch open file for changes")
        self.act_watch.setCheckable(True)
        self.act_watch.setToolTip("Reload the open model in place (keeping the camera and shading) whenever it is "
                                   "re-saved on disk, e.g. from Blender or Substance")
        self.act_watch.setChecked(self._watch_on)
        self.act_watch.toggled.connect(self._set_watch)
        fm.addSeparator()
        quit_act = fm.addAction("Quit")
        quit_act.setShortcut(QKeySequence("Ctrl+Q"))
        quit_act.triggered.connect(self.close)
        self.addAction(quit_act)      # Qt only honours a menu action's shortcut while its menu bar is visible;
                                       # this keeps Ctrl+Q working in presentation mode (F11), where it's hidden
        em = mb.addMenu("&Edit")
        self._undo: list = []                                  # renames and moves, newest last (see _push_undo)
        self.act_undo = em.addAction("Undo")
        self.act_undo.setShortcut(QKeySequence("Ctrl+Z"))
        self.act_undo.triggered.connect(self._undo_last)
        self._update_undo_action()
        self.viewer.measure_changed.connect(self._update_undo_action)
        em.addSeparator()
        self.act_cut = em.addAction("Cut")
        self.act_cut.setShortcut(QKeySequence("Ctrl+X"))
        self.act_cut.triggered.connect(lambda: self.gallery._emit_files(self.gallery.cut_requested))
        self.act_copy = em.addAction("Copy")
        self.act_copy.setShortcut(QKeySequence("Ctrl+C"))
        self.act_copy.triggered.connect(lambda: self.gallery._emit_files(self.gallery.copy_requested))
        self.act_paste = em.addAction("Paste")
        self.act_paste.setShortcut(QKeySequence("Ctrl+V"))
        self.act_paste.triggered.connect(lambda: self.gallery.paste_requested.emit())
        em.aboutToShow.connect(self._update_edit_actions)
        self._update_edit_actions()
        em.addSeparator()
        self.select_menu = em.addMenu("Select all with…")
        self.select_menu.aboutToShow.connect(lambda: self.gallery.fill_select_menu(self.select_menu))
        gm = mb.addMenu("&Go")
        self.go_menu = gm
        gm.addAction("Parent folder\tAlt+Up", self._go_up)
        self.fav_menu = gm.addMenu("&Favourites")
        self.fav_menu.aboutToShow.connect(self._build_fav_menu)
        self.recent_menu = gm.addMenu("&Recent folders")
        self.recent_menu.aboutToShow.connect(self._build_recent_menu)
        self.recent_files_menu = gm.addMenu("Recent &files")
        self.recent_files_menu.aboutToShow.connect(self._build_recent_files_menu)
        self._refresh_favourites()
        vm = mb.addMenu("&View")
        self.viewer.fill_view_menu(vm)
        vm.addSeparator()
        tm_ = vm.addMenu("&Thumbnails")                       # gallery settings: always available
        self.act_thumb_studio = QAction("Studio lighting in thumbnails", tm_, checkable=True)
        self.act_thumb_studio.setChecked(self._thumb_studio_on())
        self.act_thumb_studio.setToolTip("Draw thumbnails with the viewer's PBR lighting, so metal and gloss show reflections")
        self.act_thumb_studio.triggered.connect(self._set_thumb_studio)
        tm_.addAction(self.act_thumb_studio)
        self.act_thumb_transp = QAction("Transparency in thumbnails", tm_, checkable=True)
        self.act_thumb_transp.setChecked(self._thumb_transparent_on())
        self.act_thumb_transp.setToolTip("Show a model's transparent materials (glass, foliage) as they are, instead of solid")
        self.act_thumb_transp.triggered.connect(self._set_thumb_transparent)
        tm_.addAction(self.act_thumb_transp)
        tm_.addAction("Choose thumbnail panorama…", self._choose_thumb_pano)
        tm_.addAction("Use the built-in studio panorama for thumbnails", lambda: self._set_thumb_pano(""))
        tm_.addAction("Refresh all thumbnails", self._refresh_all_thumbnails)
        vm.addAction("Clear the CAD conversion cache…", self._clear_cad_cache)
        self.look_menu = mb.addMenu("&Look")
        self.viewer.fill_look_menu(self.look_menu)
        self.tools_menu = mb.addMenu("&Tools")
        self.viewer.fill_tools_menu(self.tools_menu)
        pm = mb.addMenu("&Panels")
        self.act_drawer = QAction("Show/Hide Panel", pm, checkable=True)
        self.act_drawer.setShortcut(QKeySequence("Ctrl+B"))
        self.act_drawer.triggered.connect(self._set_drawer_pref)
        pm.addAction(self.act_drawer)
        self.act_left = QAction("Show/Hide Folder Tree", pm, checkable=True)
        self.act_left.setShortcut(QKeySequence("Ctrl+Shift+B"))
        self.act_left.triggered.connect(self._set_left_open)
        pm.addAction(self.act_left)
        self.act_present = pm.addAction("Presentation mode: just the model, full screen\tF11", self.toggle_presentation_mode)
        pm.addSeparator()
        self._panel_actions = {}
        for key, title, _factory in self.DOCK_SPECS:       # same left-to-right order as the tabs
            act = QAction(title, pm, checkable=True)
            act.triggered.connect(lambda checked, k=key: self._set_panel_open(k, checked))
            pm.addAction(act)
            self._panel_actions[key] = act
        pm.addSeparator()
        reset = pm.addAction("Reset panel layout")
        reset.triggered.connect(self._reset_layout)
        hm = mb.addMenu("&Help")
        quick = hm.addAction("Quick start guide (opens in your browser)")
        quick.triggered.connect(lambda: QDesktopServices.openUrl(QUrl("https://github.com/astroskiffle/Gleek3Deek/blob/main/QUICKSTART.md")))
        shortcuts = hm.addAction("Keyboard Shortcuts…")
        shortcuts.setShortcut(QKeySequence("?"))
        shortcuts.triggered.connect(self.show_shortcuts)
        about = hm.addAction("About " + ABOUT["app_name"])
        about.setShortcut(QKeySequence("F1"))
        about.triggered.connect(self.show_about)

    def show_about(self):
        AboutDialog(self).exec()

    def _shortcut_groups(self) -> list:
        """[(section title, [(key, description), ...]), ...] for the Keyboard Shortcuts dialog, built from the one
        real bindings list (plus the handful of standalone shortcuts noted alongside it) rather than a separately
        maintained page -- see the comment where `bindings`/`_nav_shortcuts`/`_gallery_shortcuts` are built."""
        by_key = {key: label for key, _fn, label in self._viewer_bindings}

        def rows(*keys):
            return [(k, by_key[k]) for k in keys if k in by_key]

        return [
            ("Viewing & shading", rows("W", "S", "P", "M", "T", "V", "Shift+W", "C", "Shift+U", "D", "Shift+D")),
            ("Camera & views", rows("R", "O", "H", "F", "Home", "Shift+F", "U", "A", "G", "B",
                                    "1", "2", "3", "4", "5", "6", "7")),
            ("Bookmarks", rows("Ctrl+Shift+1", "Ctrl+Shift+2", "Ctrl+Shift+3", "Alt+1", "Alt+2", "Alt+3")),
            ("Lighting & environment", rows("L", "Shift+L", "Ctrl+L")),
            ("Rendering & capture", rows("F9", "N", "F12", "Shift+F12", "Ctrl+F12", "Ctrl+Shift+F12", "Ctrl+C")),
            ("Compare", rows("K", "Shift+K")),
            ("Tools & panels", rows("E", "I", "Shift+M", "Shift+R", "Shift+G", "Q")),
            ("Window", rows("F11", "Esc")),
            ("Gallery", list(self._gallery_shortcuts) + rows("Left", "Right")),
            ("Folder navigation", list(self._nav_shortcuts)),
        ]

    def show_shortcuts(self):
        ShortcutsDialog(self._shortcut_groups(), self).exec()

    # ----- dockable panels: right edge only, one collapsible drawer -----------------
    # Native QDockWidget does the tabbing and vertical stacking. Panels may only dock on the right.
    # The whole right-hand group slides in and out as a "drawer" (YouTube-style), driven by the
    # edge button, the Panels menu or Ctrl+B, and it collapses automatically in the gallery.
    DOCK_STATE_VERSION = 4                           # bumped: older layouts allowed other edges / grouped floating windows
    DOCK_SPECS = [("materials", "Materials", "materials_panel"),
                  ("matcap", "MatCap", "matcap_editor"),
                  ("environment", "Environment", "environment_panel"),
                  ("scene", "Scene", "scene_panel"),
                  ("ai", "AI", "ai_panel")]
    DRAWER_DEFAULT_WIDTH = 380

    # ----- clipboard, copy to / move to (the file work itself is in fileops.py) ------------------
    CUT_MIME = "application/x-gleek3deek-cut"

    # ----- undo (renames and moves; copies and deletes are not undone, deleted files are in the Recycle Bin)
    MAX_UNDO = 20

    def _sync_shortcuts(self):
        on = self.stack.currentWidget() is self.viewer
        self.act_export.setEnabled(on)
        self.act_export_turn.setEnabled(on)
        self.act_contact.setEnabled(not on)                  # the contact sheet is a gallery tool
        self.viewer.set_menus_enabled(on)                    # the viewer's menu items are greyed out in the gallery
        self.look_menu.menuAction().setEnabled(on)
        self.tools_menu.menuAction().setEnabled(on)
        for sc in self._viewer_shortcuts:
            sc.setEnabled(on)
        self._update_undo_action()
        self._apply_drawer(self._drawer_animate_ok)      # closes in the gallery, reopens in the viewer

    # ----- helpers
    def _restore(self, start: str | None):
        target = start or self.settings.value("last_dir", str(Path.home()))
        if os.path.isfile(target):
            folder, file = os.path.dirname(target), target
        else:
            folder, file = target, None
        if not os.path.isdir(folder):
            folder = str(Path.home())
        self.goto_folder(folder)
        if file:
            self.open_asset(file)

    def closeEvent(self, e):
        self._save_layout()
        self.thumbs.shutdown()
        self.viewer.shutdown()
        if self.viewer2 is not None:
            self.viewer2.shutdown()
        super().closeEvent(e)


def _install_crash_handler():
    """The packaged exe has no console, so surface unexpected errors in a dialog + log file."""
    from PySide6.QtWidgets import QMessageBox
    log = os.path.join(tempfile.gettempdir(), "gleek3deek_crash.log")

    def hook(etype, value, tb):
        text = "".join(traceback.format_exception(etype, value, tb))
        try:
            with open(log, "a", encoding="utf-8") as f:
                f.write(text + "\n")
        except OSError:
            pass
        try:
            QMessageBox.critical(None, APP_NAME,
                                 f"Unexpected error:\n\n{value}\n\nDetails were saved to:\n{log}")
        except Exception:
            pass

    sys.excepthook = hook


def _parse_launch_args(argv: list) -> tuple:
    """Pull '--present' (open straight into presentation mode) out of the GUI's launch args, so that on its own
    it never sends the launch to the read-only command-line mode the way every other '-' option does.
    Returns (present, other_args)."""
    return "--present" in argv, [a for a in argv if a != "--present"]


def main():
    try:                                                 # native crashes (access violations) leave a stack in the log
        import faulthandler
        _fh = open(os.path.join(tempfile.gettempdir(), "gleek3deek_native.log"), "a")
        faulthandler.enable(_fh, all_threads=True)
    except Exception:
        pass
    if len(sys.argv) > 1 and sys.argv[1] == "render":
        from render_cli import run as render_run          # image output without the interface
        sys.exit(render_run(sys.argv[2:]))
    if len(sys.argv) > 1 and sys.argv[1] == "export":
        from export_cli import run as export_run          # convert a model to STL/OBJ/GLB/PLY without the interface
        sys.exit(export_run(sys.argv[2:]))
    if len(sys.argv) > 1 and sys.argv[1] == "memcheck":
        from memcheck import run as memcheck_run         # opens models again and again and watches whether memory keeps growing
        sys.exit(memcheck_run(sys.argv[2:]))
    if len(sys.argv) > 1 and sys.argv[1] == "gpucheck":
        from gpucheck import run as gpucheck_run         # draws a test scene on your graphics card, compares with references
        sys.exit(gpucheck_run(sys.argv[2:]))
    if len(sys.argv) > 1 and sys.argv[1] == "selftest":
        from selftest import run as selftest_run         # checks the viewer on real models, writes a report
        sys.exit(selftest_run(sys.argv[2:]))
    present, other_args = _parse_launch_args(sys.argv[1:])
    if any(a.startswith("-") and not a.startswith("-psn") for a in other_args):
        from cli import run                       # any (other) option selects the read-only command-line mode
        sys.exit(run(sys.argv[1:]))
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    _install_crash_handler()
    app.setStyleSheet(DARK_QSS)
    start = other_args[0] if other_args else None
    win = MainWindow(start)
    win.show()
    if present:
        win.toggle_presentation_mode()         # a no-op if there's no model open to present (toggle_presentation_mode's own guard)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
