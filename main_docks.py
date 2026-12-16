"""The dockable panels, the drawer and the saved layout.

Methods of MainWindow, split out of main.py. The widget classes they use are in main_widgets.py."""
from __future__ import annotations

from PySide6.QtCore import QByteArray, QEasingCurve, Qt, QTimer, QVariantAnimation
from PySide6.QtWidgets import QTabWidget
from PySide6.QtWidgets import QDockWidget, QScrollArea
from PySide6.QtWidgets import QApplication, QFrame, QMainWindow
from gallery import _setting_int
from main_widgets import PanelDock, TabDragOut
from settings_util import setting_bool


class DocksMixin:
    """The dockable panels, the drawer and the saved layout."""

    def _make_dock(self, key: str, title: str, panel) -> "PanelDock":
        scroll = QScrollArea()                       # scrolls cleanly when the dock is short or narrow
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(panel)
        scroll.setMinimumSize(280, 220)              # a panel can never be squeezed to nothing
        dock = PanelDock(key, title, self)
        dock.setObjectName(f"dock_{key}")            # required for saveState / restoreState
        dock.setAllowedAreas(Qt.DockWidgetArea.RightDockWidgetArea)      # right edge only
        dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable
                         | QDockWidget.DockWidgetFeature.DockWidgetMovable
                         | QDockWidget.DockWidgetFeature.DockWidgetFloatable)   # can float; re-docks right only
        dock.setWidget(scroll)
        dock.closed.connect(self._on_dock_closed)
        return dock

    def _group_docks(self):
        """Default arrangement: one tabbed group on the right, in DOCK_SPECS order, left to right."""
        for dock in self.docks.values():
            if self._docks_added and dock.isFloating():
                dock.setFloating(False)              # bring floating panels home first
            if self.dockWidgetArea(dock) != Qt.DockWidgetArea.NoDockWidgetArea:
                self.removeDockWidget(dock)          # forgets any old stacking or tab order
        first = None
        for key, _title, _factory in self.DOCK_SPECS:
            dock = self.docks[key]
            self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
            if first is None:
                first = dock
            else:
                self.tabifyDockWidget(first, dock)
            dock.hide()
        self._docks_added = True

    def _build_docks(self):
        # No GroupedDragging: with it Qt merges floating panels that are dropped on top of each other
        # into nested group windows, which shrank/minimised them and broke the drawer bookkeeping.
        # Without it each floating panel stays an independent window with normal OS stacking.
        self.setDockOptions(QMainWindow.DockOption.AllowTabbedDocks
                            | QMainWindow.DockOption.AnimatedDocks)
        self.setTabPosition(Qt.DockWidgetArea.RightDockWidgetArea, QTabWidget.TabPosition.North)
        self.docks = {key: self._make_dock(key, title, getattr(self.viewer, factory)())
                      for key, title, factory in self.DOCK_SPECS}
        valid = [k for k, _t, _f in self.DOCK_SPECS]
        saved = [k for k in str(self.settings.value("open_docks", "")).split(",") if k in valid]
        self._open_keys = set(saved) or set(valid)           # first run: all four tabs
        cur = str(self.settings.value("current_dock", valid[0]))
        self._current_key = cur if cur in valid else valid[0]
        self._drawer_pref = setting_bool(self.settings, "drawer_expanded", True)
        self._drawer_width = max(280, _setting_int(self.settings, "drawer_width", self.DRAWER_DEFAULT_WIDTH))
        self._drawer_open = None                              # unknown until the first _apply_drawer
        self._drawer_busy = False
        self._drawer_anim = None
        self._drawer_animate_ok = False
        self._docks_added = False
        self._presenting = False                              # F11 presentation mode: see toggle_presentation_mode
        self._group_docks()
        geo = self.settings.value("window_geometry")
        if geo:
            self.restoreGeometry(geo if isinstance(geo, QByteArray) else QByteArray(geo))
        state = self.settings.value("dock_state")
        if state:
            self.restoreState(state if isinstance(state, QByteArray) else QByteArray(state),
                              self.DOCK_STATE_VERSION)
        self._layout_timer = QTimer(self)
        self._layout_timer.setSingleShot(True)
        self._layout_timer.timeout.connect(self._save_layout)
        for dock in self.docks.values():
            dock.visibilityChanged.connect(self._layout_changed)
            dock.dockLocationChanged.connect(self._layout_changed)
            dock.topLevelChanged.connect(lambda floating, k=dock.key: self._on_float_changed(k, floating))
        self.tabifiedDockWidgetActivated.connect(self._on_tab_activated)
        self._tab_dragout = TabDragOut(self)
        QApplication.instance().installEventFilter(self._tab_dragout)

    # -- bookkeeping: which panels the user has open is kept here, not read back from Qt, so
    #    collapsing the drawer (which hides every dock) never forgets the arrangement.
    def _on_tab_activated(self, dock):
        if not self._drawer_busy and isinstance(dock, PanelDock):
            self._current_key = dock.key
            self._layout_changed()

    def _on_dock_closed(self, key: str):
        """The user pressed the dock's own close button."""
        if self._drawer_busy:
            return
        self._open_keys.discard(key)
        if key == self._current_key and self._open_keys:
            self._current_key = next(k for k, _t, _f in self.DOCK_SPECS if k in self._open_keys)
        if not self._open_keys:
            self._set_drawer_pref(False)             # nothing left open: collapse the drawer
        else:
            self._update_drawer_ui()
        self._layout_changed()

    def _on_float_changed(self, key: str, floating: bool):
        """A panel was dragged out into its own window, or dropped back onto the right edge."""
        if self._drawer_busy:
            return
        self._open_keys.add(key)
        # Qt is still in the middle of its own drag when this fires: change nothing about the layout
        # now, only after the event loop has settled.
        QTimer.singleShot(0, lambda k=key, f=floating: self._after_float_changed(k, f))

    def _after_float_changed(self, key: str, floating: bool):
        try:
            dock = self.docks.get(key)
            if dock is None or dock.isFloating() != floating:
                return                               # stale: the panel moved again meanwhile
            if floating:
                dock.raise_()                        # new window comes to the front
            else:
                self._current_key = key
                if not self._drawer_open:
                    self._set_drawer_pref(True)      # dropped onto an empty edge: bring the drawer back
            self._update_drawer_ui()
            self._layout_changed()
        except RuntimeError:
            pass

    def _sync_floating(self):
        """Floating panels follow the viewer: shown with an open model, put away in the gallery."""
        want = self._in_viewer()
        self._drawer_busy = True
        try:
            for key, dock in self.docks.items():
                if dock.isFloating():
                    dock.setVisible(want and key in self._open_keys)
        finally:
            self._drawer_busy = False

    def _in_viewer(self) -> bool:
        return self.stack.currentWidget() is self.viewer

    def _set_docks_visible(self, on: bool):
        """Show or hide the DOCKED panels. Floating panels are their own windows and are left alone."""
        self._drawer_busy = True
        try:
            for key, dock in self.docks.items():
                if dock.isFloating():
                    continue
                if on and key in self._open_keys:
                    dock.show()
                else:
                    dock.hide()
            cur = self.docks[self._current_key]
            if on and self._current_key in self._open_keys and not cur.isFloating():
                cur.raise_()                                     # selects its tab
        finally:
            self._drawer_busy = False

    def _apply_drawer(self, animate: bool = True):
        """Bring the drawer in line with what is wanted: open in the viewer if the user wants it,
        always closed in the gallery."""
        target = self._drawer_pref and self._in_viewer()
        if self._drawer_open is None:                # first call at start-up: no animation
            self._set_docks_visible(target)
            self._drawer_open = target
        elif target != self._drawer_open:
            (self._expand_drawer if target else self._collapse_drawer)(animate)
        self._sync_floating()
        self._update_drawer_ui()

    def _stop_drawer_anim(self):
        if self._drawer_anim is not None:
            try:
                self._drawer_anim.finished.disconnect()
            except (TypeError, RuntimeError):
                pass
            self._drawer_anim.stop()
            self._drawer_anim = None

    def _animate_drawer(self, dock, w0: int, w1: int, done=None):
        """Slide the right-hand column between two widths. The workspace resizes with it."""
        self._stop_drawer_anim()
        anim = QVariantAnimation(self)
        anim.setDuration(180)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.setStartValue(int(w0))
        anim.setEndValue(int(w1))
        anim.valueChanged.connect(lambda v: self.resizeDocks([dock], [int(v)], Qt.Orientation.Horizontal))
        if done is not None:
            anim.finished.connect(done)
        self._drawer_anim = anim
        anim.start()

    def _expand_drawer(self, animate: bool):
        self._stop_drawer_anim()
        if not self._open_keys:
            self._open_keys.add(self.DOCK_SPECS[0][0])
        docked = [k for k, _t, _f in self.DOCK_SPECS if k in self._open_keys and not self.docks[k].isFloating()]
        self._set_docks_visible(True)
        self._drawer_open = True
        if not docked:                               # every open panel is floating: nothing to slide
            return
        lead = self.docks[self._current_key if self._current_key in docked else docked[0]]
        start_w = lead.width() if not lead.isHidden() else 40
        if animate:
            self._animate_drawer(lead, start_w, self._drawer_width)
        else:
            self.resizeDocks([lead], [self._drawer_width], Qt.Orientation.Horizontal)

    def _collapse_drawer(self, animate: bool):
        self._stop_drawer_anim()
        shown = [d for d in self.docks.values() if not d.isHidden() and not d.isFloating()]
        if shown:
            self._drawer_width = max(280, max(d.width() for d in shown))   # remember for next time
        self._drawer_open = False
        if animate and shown:
            self._animate_drawer(shown[0], shown[0].width(), 0, lambda: self._set_docks_visible(False))
        else:
            self._set_docks_visible(False)

    def _update_drawer_ui(self):
        in_viewer = self._in_viewer()
        opened = bool(self._drawer_open)
        self.drawer_btn.setVisible(in_viewer)                 # no panel to bring back in the gallery
        self.drawer_btn.setArrowType(Qt.ArrowType.RightArrow if opened else Qt.ArrowType.LeftArrow)
        self.drawer_btn.setToolTip(("Hide side panel" if opened else "Show side panel") + "  (Ctrl+B)")
        for act, checked in [(self.act_drawer, opened)] + [(a, k in self._open_keys)
                                                           for k, a in self._panel_actions.items()]:
            act.blockSignals(True)
            act.setChecked(checked)
            act.blockSignals(False)
            act.setEnabled(in_viewer)
        self.act_present.setEnabled(in_viewer or self._presenting)

    def _set_drawer_pref(self, on: bool):
        self._drawer_pref = bool(on)
        self.settings.setValue("drawer_expanded", "true" if on else "false")
        self._apply_drawer(True)
        self._layout_changed()

    # ----- the folder tree: out of the way while a model is open, back in the gallery
    def _left_open_pref(self) -> bool:
        """Whether the folder tree stays visible in the viewer (default: it hides itself to give the model more room)."""
        return setting_bool(self.settings, "viewer_tree_open", False)

    def _apply_left(self):
        in_viewer = self._in_viewer()
        opened = (not in_viewer) or self._left_open_pref()
        self.left_panel.setVisible(opened)
        self.left_btn.setVisible(in_viewer)
        self.left_btn.setArrowType(Qt.ArrowType.LeftArrow if opened else Qt.ArrowType.RightArrow)
        self.left_btn.setToolTip(("Hide folder tree" if opened else "Show folder tree") + "  (Ctrl+Shift+B)")
        self.act_left.blockSignals(True)
        self.act_left.setChecked(opened)
        self.act_left.setEnabled(in_viewer)
        self.act_left.blockSignals(False)

    def _set_left_open(self, on: bool):
        if self._in_viewer():
            self.settings.setValue("viewer_tree_open", "true" if on else "false")
            self._apply_left()
            self._layout_changed()

    def _toggle_left(self):
        self._set_left_open(not self._left_open_pref())

    def _toggle_drawer(self):
        if self._in_viewer():
            self._set_drawer_pref(not bool(self._drawer_open))

    # ----- presentation mode (F11): just the model, full-screen, no menu/status bar/folder tree/panels --
    #       only the viewer's own key commands still work. None of this is saved as the user's normal
    #       window or panel layout -- see the _presenting guard in _save_layout.
    def toggle_presentation_mode(self):
        if not self._presenting and not self._in_viewer():
            return                                             # nothing to present in the gallery
        (self._enter_presentation if not self._presenting else self._exit_presentation)()

    def _enter_presentation(self):
        self._presenting = True
        self.menuBar().setVisible(False)
        self.statusBar().setVisible(False)
        self.left_panel.setVisible(False)
        self.left_btn.setVisible(False)
        self.drawer_btn.setVisible(False)
        if self._drawer_open:
            self._collapse_drawer(False)                       # keeps _drawer_pref; just hides the docks for now
        for dock in self.docks.values():
            if dock.isFloating():
                dock.hide()
        self.showFullScreen()

    def _exit_presentation(self):
        self._presenting = False
        self.showNormal()
        self.menuBar().setVisible(True)
        self.statusBar().setVisible(True)
        self._apply_left()                                     # back to whatever the user's own prefs say
        self._apply_drawer(False)
        self._layout_changed()                                 # one real save now that geometry is normal again

    def _set_panel_open(self, key: str, on: bool):
        dock = self.docks.get(key)
        if dock is None:
            return
        if on:
            self._open_keys.add(key)
            self._current_key = key
            if self._drawer_open:
                self._drawer_busy = True
                dock.show()
                dock.raise_()
                self._drawer_busy = False
            self._set_drawer_pref(True)
        else:
            self._open_keys.discard(key)
            self._drawer_busy = True
            dock.hide()
            self._drawer_busy = False
            if not self._open_keys:
                self._set_drawer_pref(False)
        self._update_drawer_ui()
        self._layout_changed()

    def _show_panel(self, key: str):
        """A panel's own key or button was used: make sure it is open and in front."""
        self._set_panel_open(key, True)

    def _layout_changed(self, *_):
        self._layout_timer.start(600)

    def _save_layout(self):
        if self._presenting:
            return                        # presentation mode hides/resizes everything; none of it is the real layout
        shown = [d for d in self.docks.values() if not d.isHidden() and not d.isFloating()]
        if shown and self._drawer_open:
            self._drawer_width = max(280, max(d.width() for d in shown))
        s = self.settings
        s.setValue("dock_state", self.saveState(self.DOCK_STATE_VERSION))
        s.setValue("window_geometry", self.saveGeometry())
        s.setValue("open_docks", ",".join(k for k, _t, _f in self.DOCK_SPECS if k in self._open_keys))
        s.setValue("current_dock", self._current_key)
        s.setValue("drawer_expanded", "true" if self._drawer_pref else "false")
        s.setValue("drawer_width", int(self._drawer_width))

    def _reset_layout(self):
        """Back to the default: Materials, MatCap, Environment, Scene as tabs on the right."""
        self._stop_drawer_anim()
        self._group_docks()
        self._open_keys = {k for k, _t, _f in self.DOCK_SPECS}
        self._current_key = self.DOCK_SPECS[0][0]
        self._drawer_width = self.DRAWER_DEFAULT_WIDTH
        self._drawer_pref = True
        self.settings.remove("dock_state")
        self.settings.setValue("drawer_expanded", "true")
        self._drawer_open = None                     # re-evaluate from scratch, without animation
        self._apply_drawer(False)
        self._layout_changed()
        self.statusBar().showMessage("Panel layout reset", 6000)
