"""Opening, stepping through and comparing models in the viewer.

Methods of MainWindow, split out of main.py. The widget classes they use are in main_widgets.py."""
from __future__ import annotations

import os
from compare import CameraLink, neighbour
from gallery import LoadTask, scan_assets
from viewer import APP_NAME, Viewer


class ViewerOpsMixin:
    """Opening, stepping through and comparing models in the viewer."""

    # ----- open / close / step
    def open_asset(self, path: str):
        self.token += 1
        self.current_path = path
        name = os.path.basename(path)
        self.stack.setCurrentWidget(self.viewer)
        self._sync_shortcuts()
        self._apply_left()
        self.viewer.show_loading(name)
        self._set_title()
        task = LoadTask(self.token, path)
        task.signals.done.connect(self._on_loaded)
        task.signals.failed.connect(self._on_failed)
        self._tasks[self.token] = task   # keep signal QObject alive until delivered
        self.pool.start(task)

    def _step(self, delta: int):
        """Open the previous/next model in the folder (as sorted/filtered in the gallery)."""
        if self.stack.currentWidget() is not self.viewer:
            return
        paths = self.gallery.asset_paths()
        cur_dir = os.path.dirname(self.current_path)
        if self.current_path not in paths:
            paths = scan_assets(cur_dir) if cur_dir else []
        if not paths:
            return
        if self.current_path in paths:
            nxt = paths[(paths.index(self.current_path) + delta) % len(paths)]
        else:
            nxt = paths[0] if delta > 0 else paths[-1]
        if self._comparing():
            nxt = neighbour(paths, self.current_path, delta, avoid=self._cmp_path) or nxt   # not the one beside it
        self.open_asset(nxt)
        self.gallery.select_path(nxt)

    def _on_loaded(self, token: int, actors, path: str):
        self._tasks.pop(token, None)
        if token != self.token or self.stack.currentWidget() is not self.viewer:
            return
        if self._link is not None:
            self._link.paused = True                  # the new model's own front view should not drag the other pane
        try:
            self.viewer.show_model(actors, os.path.basename(path), path)
            self._note_recent_file(path)
            self._say_missing_textures(actors)
            self._watch_path(path if self._watch_on else None)
        except Exception as e:
            self.viewer.show_error(f"Render failed:\n{e}")
        finally:
            if self._link is not None:
                self._link.paused = False
                self._link.sync()

    # ----- watch the open file for external changes (opt-in; see the File menu's "Watch open file for changes") ----
    def _watch_path(self, path):
        """Watch exactly this one file (or none): called whenever the open file changes, and whenever the toggle
        itself is flipped. Never watches more than the single currently-open model."""
        old = self._watcher.files()
        if old:
            self._watcher.removePaths(old)
        if path and os.path.isfile(path):
            self._watcher.addPath(path)

    def _set_watch(self, on: bool):
        self._watch_on = bool(on)
        self.settings.setValue("watch_on", "true" if on else "false")
        in_viewer = self.stack.currentWidget() is self.viewer and bool(self.current_path)
        self._watch_path(self.current_path if (on and in_viewer) else None)

    def _on_watched_file_changed(self, path: str):
        """Many editors save by replacing the file (delete + rewrite, or write-to-temp-then-rename) rather than
        editing it in place, which drops it from QFileSystemWatcher's list the moment the old inode goes away -- so
        the path is re-added on every signal, not just the first. The reload itself is debounced (some editors emit
        several change events for one save) and re-checks everything before acting: the toggle could have been
        turned off, or a different model opened, in the time the timer was waiting."""
        if not (self._watch_on and path == self.current_path):
            return
        if os.path.isfile(path):
            self._watcher.addPath(path)                 # re-arm: the old watch for this path may already be gone
        self._watch_waits = 0                           # (not there: deleted, and probably about to be written again)
        self._watch_timer.start(400)

    WATCH_WAITS = 25                                    # looks, 0.4 s apart, for a watched file that was deleted to come back

    def _reload_watched_file(self):
        path = self.current_path
        if not (self._watch_on and path and self.stack.currentWidget() is self.viewer):
            return
        if not os.path.isfile(path):                    # the exporter deleted it and is still writing the new one
            self._watch_waits = getattr(self, "_watch_waits", 0) + 1
            if self._watch_waits <= ViewerOpsMixin.WATCH_WAITS:
                self._watch_timer.start(400)
            return
        if path not in self._watcher.files():
            self._watcher.addPath(path)
        self.token += 1
        task = LoadTask(self.token, path)
        task.signals.done.connect(self._on_reloaded)
        task.signals.failed.connect(lambda tok, msg: self._on_reload_failed(tok, path, msg))
        self._tasks[self.token] = task
        self.pool.start(task)

    def _on_reload_failed(self, token: int, path: str, msg: str):
        self._tasks.pop(token, None)
        if token != self.token:
            return                                      # another model was opened, or a newer save is being read already
        self.statusBar().showMessage(f"Could not reload {os.path.basename(path)} after it changed on disk: {msg}", 15000)
        self._watch_path(path)                          # often a half-written file: the rest of the save triggers another try

    def _on_reloaded(self, token: int, actors, path: str):
        self._tasks.pop(token, None)
        if token != self.token or path != self.current_path or self.stack.currentWidget() is not self.viewer:
            return                                      # stale: the user moved on before the re-read finished
        try:
            self.viewer.show_model(actors, os.path.basename(path), path, reload=True)
            self._say_missing_textures(actors)
            self.statusBar().showMessage(f"Reloaded {os.path.basename(path)} (changed on disk)", 5000)
        except Exception as e:
            self.viewer.show_error(f"Reload failed:\n{e}")
        self._watch_path(path)                          # re-arm regardless: see _on_watched_file_changed

    def _say_missing_textures(self, actors):
        names = list(getattr(actors[0], "missing_textures", []) if actors else [])
        if names:
            shown = ", ".join(os.path.basename(n.replace("\\", "/")) for n in names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
            self.statusBar().showMessage(f"{len(names)} texture file{'s' if len(names) != 1 else ''} could not be found ({shown}); "
                                         "the model is shown without them.", 15000)

    # ----- side-by-side compare: a second viewer beside the first that copies its look (see compare.py)
    def _comparing(self) -> bool:
        return bool(self._cmp_path) and self.viewer2 is not None

    def _set_title(self):
        name = os.path.basename(self.current_path)
        if self._comparing():
            name += "  ↔  " + os.path.basename(self._cmp_path)
        self.setWindowTitle(f"{name} — {APP_NAME}")

    def _toggle_compare(self):
        if self.stack.currentWidget() is not self.viewer or not self.current_path:
            return
        if self._comparing():
            self.stop_compare()
            return
        other = neighbour(self.gallery.asset_paths(), self.current_path, 1, avoid=self.current_path)
        if not other:
            self.statusBar().showMessage("There is no other model in this folder to compare with", 6000)
            return
        self.start_compare(other)

    def _compare_files(self, paths: list):
        """Ctrl+K in the gallery: two selected files, or (dual pane) one selected file in each pane, which may be in
        different folders or on different drives."""
        if len(paths) == 1 and self._dual_on():
            other = self._galleries[1 - self._active]
            picked = other.selected_files()
            if len(picked) == 1:
                pair = [paths[0], picked[0]]
                if self.pane_split.indexOf(self._panes[self._active]) > self.pane_split.indexOf(self._panes[1 - self._active]):
                    pair.reverse()                        # the file in the left pane is shown on the left
                paths = pair
        if len(paths) != 2:
            self.statusBar().showMessage("To compare, select two files, or (dual pane, F3) one file in each pane", 7000)
            return
        if os.path.normcase(paths[0]) == os.path.normcase(paths[1]):
            self.statusBar().showMessage("That is the same file on both sides", 5000)
            return
        self.open_asset(paths[0])
        self.start_compare(paths[1])

    def start_compare(self, path: str):
        if self.viewer2 is None:
            v2 = Viewer(lean=True)
            v2.closed.connect(self.stop_compare)
            v2.step.connect(self._step2)
            v2.message.connect(lambda m: self.statusBar().showMessage(m, 6000))
            self.viewer.view_split.insertWidget(1, v2)
            self.viewer.view_split.setStretchFactor(1, 3)
            self.viewer2 = v2
        self.viewer2.show()
        self.viewer.view_split.setSizes([1000, 1000, 0])
        if self._link is None and self.viewer.act_link.isChecked():
            self._link = CameraLink(self.viewer, self.viewer2)
        self._cmp_timer.start()
        self._load_compare(path)

    def _load_compare(self, path: str):
        self._cmp_path = path
        self._cmp_token += 1
        self.viewer2.show_loading(os.path.basename(path))
        self._set_title()
        task = LoadTask(self._cmp_token, path)
        task.signals.done.connect(self._on_cloaded)
        task.signals.failed.connect(self._on_cfailed)
        self._tasks[self._cmp_token] = task
        self.pool.start(task)

    def _on_cloaded(self, token: int, actors, path: str):
        self._tasks.pop(token, None)
        if token != self._cmp_token or not self._comparing():
            return
        if self._link is not None:
            self._link.paused = True
        try:
            self.viewer2.show_model(actors, os.path.basename(path), path)
            self.viewer2.follow(self.viewer, force=True)
        except Exception as e:
            self.viewer2.show_error(f"Render failed:\n{e}")
        finally:
            if self._link is not None:
                self._link.paused = False
                self._link.sync()

    def _on_cfailed(self, token: int, msg: str):
        self._tasks.pop(token, None)
        if token == self._cmp_token and self._comparing():
            self.viewer2.show_error(msg)

    def _step2(self, delta: int):
        if not self._comparing():
            return
        shown = next((g.asset_paths() for g in self._galleries if self._cmp_path in g.asset_paths()), None)
        if shown is None:
            shown = scan_assets(os.path.dirname(self._cmp_path))
        nxt = neighbour(shown, self._cmp_path, delta, avoid=self.current_path)       # step through the folder that model is in
        if nxt:
            self._load_compare(nxt)

    def _cmp_follow(self):
        if not self._comparing():
            return
        try:
            self.viewer2.follow(self.viewer)
        except Exception as e:                        # don't repeat an error four times a second
            self._cmp_timer.stop()
            self.statusBar().showMessage(f"The right-hand view could not follow the left one: {e}", 8000)

    def _set_link(self, on: bool):
        self.settings.setValue("compare_link", "true" if on else "false")
        if self._link is not None:
            self._link.detach()
            self._link = None
        if on and self._comparing():
            self._link = CameraLink(self.viewer, self.viewer2)
            self._link.sync()
        self.statusBar().showMessage("The two cameras move together" if on else "The two cameras move separately", 5000)

    def stop_compare(self):
        if self.viewer2 is None or not self._cmp_path:
            return
        self._cmp_timer.stop()
        if self._link is not None:
            self._link.detach()
            self._link = None
        self._cmp_path = ""
        self._cmp_token += 1                          # a load still running is ignored
        self.viewer2.clear_scene()
        self.viewer2.hide()
        if self.stack.currentWidget() is self.viewer and self.current_path:
            self._set_title()

    def _on_failed(self, token: int, msg: str):
        self._tasks.pop(token, None)
        if token == self.token and self.stack.currentWidget() is self.viewer:
            self.viewer.show_error(msg)

    def _escape(self):
        """Esc backs out one level: presentation mode first, then measure mode, then pin placement
        (modes you entered), then the part selection, then the viewer."""
        v = self.viewer
        if getattr(self, "_presenting", False):
            self.toggle_presentation_mode()
            return
        if self.stack.currentWidget() is v and getattr(v, "pt_on", False):
            v.set_pathtrace(False)
            return
        if self.stack.currentWidget() is v and getattr(v, "measure_on", False):
            v.set_measure_mode(False)
            self.statusBar().showMessage("Measure mode off  (Esc again returns to the gallery)", 5000)
            return
        if self.stack.currentWidget() is v and getattr(v, "pin_mode", False):
            v.set_pin_mode(False)
            self.statusBar().showMessage("Pin placement cancelled", 5000)
            return
        if self.stack.currentWidget() is v and v.clear_part_selection():
            self.statusBar().showMessage("Selection cleared  (Esc again returns to the gallery)", 5000)
            return
        self.close_viewer()

    def close_viewer(self):
        if getattr(self, "_presenting", False):
            self._exit_presentation()     # safety net: never leave the window fullscreen/stripped with no model shown
        self.token += 1                  # invalidate in-flight loads
        self.stop_compare()
        self.viewer.clear_scene()
        self._watch_path(None)           # nothing open in the viewer any more: stop watching it
        self.stack.setCurrentWidget(self.gallery_page)
        self._sync_shortcuts()
        self._apply_left()
        self.setWindowTitle(APP_NAME)
        self.gallery.setFocus()
        if self.current_path:
            self.gallery.select_path(self.current_path)
