"""The two panes, the toolbar's pane buttons, folder history and the thumbnail look.

Methods of MainWindow, split out of main.py. The widget classes they use are in main_widgets.py."""
from __future__ import annotations

from thumb_env import default_panorama
import os
from pathlib import Path
from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog
from PySide6.QtWidgets import QAbstractItemView
import fileops
from gallery import Gallery
from procedural_pano import is_procedural
from main_widgets import Pane, tool_icon


class PanesMixin:
    """The two panes, the toolbar's pane buttons, folder history and the thumbnail look."""

    # ----- toolbar slots
    # ----- panes: the gallery is one pane, or two side by side (dual pane). `self.gallery` is always the active one,
    #       so everything that works on "the gallery" works on the pane you last clicked.
    @property
    def gallery(self):
        return self._galleries[self._active]

    def _make_gallery(self):
        g = Gallery()
        g.related = self.settings.value("gallery_related", False, type=bool)
        g.recursive = self.settings.value("gallery_recursive", False, type=bool)
        g.set_view("details" if self.settings.value("view_details", False, type=bool) else "grid")
        g.sort_requested.connect(lambda i: self.sort_box.setCurrentIndex(i))
        g.open_related.connect(self._open_related)
        g.current_changed.connect(lambda p, g=g: self._preview_current(g, p))
        g.metadata_changed.connect(lambda g=g: self._preview_current(g, g._current_file()))
        g.hover_changed.connect(lambda p, g=g: self._preview_hover(g, p))
        g.quicklook_requested.connect(lambda g=g: self._quicklook(g))
        g.open_asset.connect(self.open_asset)
        g.open_folder.connect(self.goto_folder)
        g.favourite_requested.connect(lambda p, add: self._add_favourite(p) if add else self._remove_favourite(p))
        g.rename_requested.connect(self._rename_file)
        g.rename_folder_requested.connect(self._rename_folder)
        g.other_pane_folders_requested.connect(lambda f, mv, g=g: self._folders_to_other_pane(g, f, mv))
        g.files_dropped.connect(self._files_dropped)
        g.notice.connect(lambda t: self.statusBar().showMessage(t, 8000))
        g.batch_rename_requested.connect(self._batch_rename)
        g.copy_requested.connect(self._copy_files)
        g.cut_requested.connect(self._cut_files)
        g.paste_requested.connect(self._paste_files)
        g.transfer_requested.connect(self._transfer_files)
        g.transfer_items_requested.connect(self._transfer_items)
        g.delete_requested.connect(self._delete_files)
        g.delete_folders_requested.connect(self._delete_folders)
        g.folder_changed.connect(lambda g=g: self._folder_changed(g))
        g.refresh_thumb_requested.connect(self._refresh_thumbnail)
        g.refresh_all_requested.connect(self._refresh_all_thumbnails)
        g.reload_requested.connect(self._reload_folder)
        g.duplicate_requested.connect(self._duplicate_files)
        g.reveal_requested.connect(self._reveal)
        g.search_subfolders_requested.connect(self._search_subfolders)
        g.new_folder_requested.connect(self._new_folder)
        g.set_library(self.library)
        g.tags_requested.connect(self._edit_tags)
        g.metadata_changed.connect(self._metadata_changed)
        g.compare_requested.connect(self._compare_files)
        g.counts.connect(lambda s, t, g=g: self._pane_counts(g, s, t))
        g.activated.connect(lambda g=g: self._activate(g))
        g.itemSelectionChanged.connect(self._update_pane_buttons)
        g.other_pane_requested.connect(lambda f, mv, g=g: self._to_other_pane(g, f, mv))
        self._galleries.append(g)
        g.set_favourites(self.library.fav_paths())
        return g

    def _request_thumbs(self, paths: list, g=None):
        """Ask for the thumbnails a pane is missing. The thumbnail manager drops its queue whenever it is asked again, so
        with two panes the wishes of both are put together (the active pane first) instead of one cancelling the other."""
        g = g or self.gallery
        g._want = list(paths)
        wanted, seen = [], set()
        for pane in [self.gallery] + [x for x in self._galleries if x is not self.gallery]:
            for p in getattr(pane, "_want", []):
                if p not in seen and p not in pane._thumbs:
                    seen.add(p)
                    wanted.append(p)
        self.thumbs.request_batch(wanted)

    def _thumb_ready(self, path: str, pm):
        for g in self._galleries:
            g.set_thumb(path, pm)
        if path == self.preview.current():
            self._preview_current(self.gallery, path)

    # ----- related files and the preview pane
    def _related_toggled(self, on: bool):
        self.settings.setValue("gallery_related", bool(on))
        for g in self._galleries:
            need = g.set_related(on)
            if need:
                self._request_thumbs(need, g)

    def _sub_toggled(self, on: bool):
        self.settings.setValue("gallery_recursive", bool(on))
        for g in self._galleries:
            need = g.set_recursive(on)
            if need:
                self._request_thumbs(need, g)
        if on and self.gallery.truncated:
            self.statusBar().showMessage(f"Showing the first {len(self.gallery._entries):,} files; the folder has more than that.", 8000)

    def _details_toggled(self, on: bool):
        """The Details button works on the active pane only, so each pane can have its own view."""
        self.gallery.set_view("details" if on else "grid")
        self._sync_view_controls()
        self._save_view_modes()

    def _sync_view_controls(self):
        """The Details button and the size slider show the active pane's view."""
        on = bool(self.gallery.details)
        if self.details_btn.isChecked() != on:
            self.details_btn.blockSignals(True)
            self.details_btn.setChecked(on)
            self.details_btn.blockSignals(False)
        self.size_slider.setEnabled(not on)
        self.size_slider.setToolTip("Card size (thumbnail view only)" if on else "Card size")

    def _save_view_modes(self):
        """Remember each pane's view by its place on screen (left, right), so a swap keeps them with the panes."""
        if len(self._galleries) < 1:
            return
        order = sorted(self._galleries, key=lambda g: self.pane_split.indexOf(self._pane_of(g)) if self._pane_of(g) else 0)
        self.settings.setValue("view_details", bool(order[0].details))
        if len(order) > 1:
            self.settings.setValue("view_details2", bool(order[1].details))

    def _preview_toggled(self, on: bool):
        self.settings.setValue("preview_on", bool(on))
        self.preview.setVisible(bool(on))
        if on:
            total = max(self.body_split.width(), 900)
            self.body_split.setSizes([total - 320, 320])
            self._preview_current(self.gallery, self.gallery._current_file())

    def _preview_current(self, g, path: str):
        if g is not self.gallery or not self.preview_btn.isChecked():
            return
        self.preview.show_path(path, g._thumbs.get(path) if path else None, g._meta(path) if path else None)

    def _preview_hover(self, g, path: str):
        """The mouse moved over a different file (or left the gallery): show it in the preview panel without
        touching the selection. "" (nothing under the cursor, or the mouse left) reverts to the real selection."""
        if g is not self.gallery or not self.preview_btn.isChecked():
            return
        if path:
            self.preview.show_path(path, g._thumbs.get(path), g._meta(path))
        else:
            self._preview_current(g, g._current_file())

    def _quicklook(self, g):
        """Space: open the preview panel for the current file without having to click its toolbar button first."""
        if g is not self.gallery:
            return
        if not self.preview_btn.isChecked():
            self.preview_btn.setChecked(True)          # fires _preview_toggled, which shows the current file
        else:
            self._preview_current(g, g._current_file())

    def _open_related(self, path: str):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(path)):
            self.statusBar().showMessage(f"Could not open {os.path.basename(path)} with its default app", 6000)

    def _pane_of(self, g):
        return self._panes[self._galleries.index(g)] if g in self._galleries and len(self._panes) > self._galleries.index(g) else None

    def _dual_on(self) -> bool:
        btn = getattr(self, "dual_btn", None)
        return len(self._galleries) > 1 and btn is not None and btn.isChecked()

    def _pane_title_text(self, g) -> str:
        return f"Smart folder: {g.virtual}" if g.virtual else os.path.normpath(g.folder or "")

    def _pane_counts(self, g, shown: int, total: int):
        g._counts = (shown, total)
        if g is self.gallery and hasattr(self, "count_label"):
            self._counts_changed(shown, total)
        pane = self._pane_of(g)
        if pane is not None and self._dual_on():
            pane.show_title(True, self._pane_title_text(g))
        if len(self._galleries) > 1 and g is self._galleries[1] and g.folder and not g.virtual:
            self.settings.setValue("dual_folder2", g.folder)

    def _activate(self, g):
        """A pane got the focus: it becomes the one the tree, address bar, search box and keys work on."""
        if g is self.gallery or g not in self._galleries:
            return
        self._active = self._galleries.index(g)
        self._sync_chrome()
        self._preview_current(g, g._current_file())

    def _sync_chrome(self):
        """Make the tree, address bar, search box and count show the active pane."""
        g = self.gallery
        dual = self._dual_on()
        for i, p in enumerate(self._panes):
            p.set_active(dual and i == self._active)
        self.search.blockSignals(True)
        self.search.setText(g._filter)
        self.search.blockSignals(False)
        if g.virtual:
            self.address.setText("")
            self.address.setPlaceholderText(f"Smart folder: {g.virtual}   ({getattr(g, 'vquery', '')})")
        else:
            self.address.setPlaceholderText("Type a folder path and press Enter…")
            self.address.setText(os.path.normpath(g.folder) if g.folder else "")
            if g.folder and os.path.isdir(g.folder):
                idx = self.fs.index(g.folder)
                self._tree_sync = True                 # show the folder in the tree without loading it again
                try:
                    self.tree.setCurrentIndex(idx)
                finally:
                    self._tree_sync = False
                self.tree.scrollTo(idx, QAbstractItemView.PositionAtCenter)
                self.settings.setValue("last_dir", g.folder)
        self._address_error(False)
        shown, total = getattr(g, "_counts", (0, 0))
        self._counts_changed(shown, total)
        self._update_nav()
        self._update_pane_buttons()
        if hasattr(self, "details_btn"):
            self._sync_view_controls()

    def _set_dual(self, on: bool):
        if not on:
            self._keep_left_pane()            # first: the pane that stays visible must be the one on the left
        if on and len(self._galleries) < 2:
            g2 = self._make_gallery()
            g2.set_sort(self.sort_box.currentIndex())
            g2.set_card_size(self.size_slider.value())
            g2.set_view("details" if self.settings.value("view_details2", self.gallery.details, type=bool) else "grid")
            self._panes.append(Pane(g2))
            self.pane_split.addWidget(self._panes[1])
            start = str(self.settings.value("dual_folder2", "") or "")
            if not os.path.isdir(start):
                start = self.gallery.folder or str(self.settings.value("last_dir", str(Path.home())))
            self._request_thumbs(g2.populate(start), g2)
            g2._hist, g2._hpos = [start], 0
        for g in self._galleries:
            g.dual = bool(on) and len(self._galleries) > 1
        if len(self._panes) > 1:
            self._panes[1].setVisible(bool(on))
        if not on:
            self._active = 0
        self.settings.setValue("dual_on", bool(on))
        if self.dual_btn.isChecked() != bool(on):
            self.dual_btn.blockSignals(True)
            self.dual_btn.setChecked(bool(on))
            self.dual_btn.blockSignals(False)
        for g, p in zip(self._galleries, self._panes):
            p.show_title(bool(on), self._pane_title_text(g))
        if on:
            self.pane_split.setSizes([1000, 1000])
        self._sync_chrome()
        self._save_view_modes()

    def _update_pane_buttons(self):
        if not hasattr(self, "copy_btn"):
            return
        dual = self._dual_on()
        for b in (self.swap_btn, self.copy_btn, self.move_btn):
            b.setVisible(dual)
        if not dual:
            return
        on_left = self.pane_split.indexOf(self._panes[self._active]) == 0
        other = self._galleries[1 - self._active]
        usable = not other.virtual and bool(other.folder) and os.path.isdir(other.folder)
        n_files, n_dirs = len(self.gallery.selected_files()), len(self.gallery.selected_folders())
        picked = bool(n_files or n_dirs)
        what = "files" if n_files and not n_dirs else "folders" if n_dirs and not n_files else "items"
        side = "right" if on_left else "left"
        for b, kind, verb, key in ((self.copy_btn, "copy", "Copy", "Ctrl+Alt+Y"), (self.move_btn, "move", "Move", "Ctrl+Alt+M")):
            b.setIcon(tool_icon(kind, flip=not on_left))
            b.setEnabled(picked and usable)
            why = "" if picked else "\n(select one or more files or folders first)"
            if picked and not usable:
                why = "\n(the other pane is not showing a normal folder)"
            b.setToolTip(f"{verb} the selected {what} to the {side} pane  ({key}){why}")

    def _pane_button(self, move: bool):
        files, folders = self.gallery.selected_files(), self.gallery.selected_folders()
        if files:
            self._to_other_pane(self.gallery, files, move)
        if folders:
            self._folders_to_other_pane(self.gallery, folders, move)

    def _keep_left_pane(self):
        """Leaving two-pane mode: the single pane shows what the LEFT pane shows now. After a swap that is the second
        gallery, so the two are exchanged in the lists (index 0 is always the one that stays)."""
        if len(self._panes) < 2 or len(self._galleries) < 2:
            return
        if self.pane_split.indexOf(self._panes[0]) > self.pane_split.indexOf(self._panes[1]):
            self._panes[0], self._panes[1] = self._panes[1], self._panes[0]
            self._galleries[0], self._galleries[1] = self._galleries[1], self._galleries[0]

    def _swap_panes(self):
        if len(self._panes) < 2:
            return
        self.pane_split.insertWidget(0, self._panes[1] if self.pane_split.indexOf(self._panes[0]) == 0 else self._panes[0])
        self.pane_split.setSizes([1000, 1000])
        self._update_pane_buttons()
        self._save_view_modes()

    def _visit(self, path: str):
        """Remember a folder the active pane opened, for the back and forward buttons."""
        if self._hist_nav:
            return
        g = self.gallery
        if not hasattr(g, "_hist"):
            g._hist, g._hpos = [], -1
        if g._hpos >= 0 and os.path.normcase(g._hist[g._hpos]) == os.path.normcase(path):
            return
        del g._hist[g._hpos + 1:]
        g._hist.append(path)
        if len(g._hist) > 100:
            del g._hist[0]
        g._hpos = len(g._hist) - 1
        self._update_nav()

    def _update_nav(self):
        g = self.gallery
        hist, pos = getattr(g, "_hist", []), getattr(g, "_hpos", -1)
        self.back_btn.setEnabled(pos > 0)
        self.fwd_btn.setEnabled(0 <= pos < len(hist) - 1)

    def _history_go(self, delta: int):
        if self.stack.currentWidget() is not self.gallery_page:
            return
        g = self.gallery
        hist, pos = getattr(g, "_hist", []), getattr(g, "_hpos", -1)
        i = pos + delta
        while 0 <= i < len(hist) and not os.path.isdir(hist[i]):     # skip folders that have gone
            i += delta
        if not 0 <= i < len(hist):
            self.statusBar().showMessage("No more folders in that direction", 4000)
            return
        g._hpos = i
        self._hist_nav = True
        try:
            self.goto_folder(hist[i])
        finally:
            self._hist_nav = False
        self._update_nav()

    def _switch_pane(self):
        if self._dual_on() and self.stack.currentWidget() is self.gallery_page:
            other = self._galleries[1 - self._active]
            other.setFocus()                           # focus-in makes it the active pane

    def _to_other_pane(self, g, paths: list, move: bool):
        if len(self._galleries) < 2 or not self._dual_on():
            return
        other = self._galleries[1 - self._galleries.index(g)]
        if other.virtual or not other.folder or not os.path.isdir(other.folder):
            self.statusBar().showMessage("The other pane is not showing a normal folder, so there is nowhere to put the files", 6000)
            return
        files = fileops.droppable(paths, other.folder)
        if not files:
            self.statusBar().showMessage("Those files are already in the other pane's folder", 6000)
            return
        self._run_transfer(files, other.folder, move, self._companions_pref())

    def _metadata_changed(self):
        self._library_saved()
        for g in self._galleries:
            if g is not self.gallery:
                g._rebuild()                           # the other pane may show the same files

    def _sort_changed(self, idx: int):
        self.settings.setValue("sort_idx", idx)
        for g in self._galleries:
            g.set_sort(idx)

    def _size_changed(self, px: int):
        self.settings.setValue("card_px", px)
        for g in self._galleries:
            g.set_card_size(px)

    def _counts_changed(self, shown: int, total: int):
        self.count_label.setText(f"{total} models" if shown == total else f"{shown} of {total} models")

    def _folder_changed(self, g=None):
        """Files appeared, vanished or changed in the open folder (copied in with Explorer, say)."""
        g = g or self.gallery
        need = g.rescan()
        if need:
            self._request_thumbs(need, g)

    def _refresh_gallery(self, select: str = ""):
        for g in self._galleries:                      # the other pane may show the same folder
            if g is not self.gallery and not g.virtual and g.folder and g.isVisible():
                need = g.rescan()
                if need:
                    self._request_thumbs(need, g)
        if self.gallery.virtual:
            self._show_query(getattr(self.gallery, "vquery", self._virtual_query), self.gallery.virtual, select=select)
            return
        folder = self.gallery.folder
        if not folder:
            return
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self._request_thumbs(self.gallery.populate(folder))
        if select:
            self.gallery.select_path(select)

    def _search_subfolders(self):
        """Show the sub-folders' models too and put the cursor in the search box."""
        self.sub_btn.setChecked(True)
        self.search.setFocus()
        self.search.selectAll()
        self.statusBar().showMessage("Type part of a name: the search covers this folder and every folder inside it", 8000)

    def _reload_folder(self):
        """Look at the open folder again (and the other pane's), keeping search, selection and thumbnails."""
        for g in self._galleries:
            if not g.virtual and g.folder and g.isVisible():
                need = g.rescan()
                if need:
                    self._request_thumbs(need, g)
        self.statusBar().showMessage("Reloaded the folder", 3000)

    def _refresh_thumbnail(self, path: str):
        for g in self._galleries:
            g.clear_thumb(path)
        self.thumbs.refresh(path, force=True)
        self.statusBar().showMessage(f"Refreshing the thumbnail for {os.path.basename(path)}…", 6000)

    # ----- thumbnail look: studio lighting (the viewer's PBR shader with a panorama) -----
    def _thumb_studio_on(self) -> bool:
        return self.settings.value("thumb_studio", True, type=bool)

    def _thumb_transparent_on(self) -> bool:
        return self.settings.value("thumb_transparent", True, type=bool)

    def _set_thumb_transparent(self, on: bool):
        self.settings.setValue("thumb_transparent", bool(on))
        self._apply_thumb_look()
        self._refresh_gallery()

    def _thumb_pano_path(self) -> str:
        """The panorama the thumbnails reflect: the one chosen for them, else the built-in Photo Studio one."""
        p = str(self.settings.value("thumb_pano", "") or "")
        return p if p and (os.path.isfile(p) or is_procedural(p)) else default_panorama()

    def _apply_thumb_look(self):
        self.thumbs.configure(self._thumb_studio_on(), self._thumb_pano_path(), self._thumb_transparent_on())

    def _set_thumb_studio(self, on: bool):
        self.settings.setValue("thumb_studio", bool(on))
        self._apply_thumb_look()
        self._refresh_gallery()

    def _set_thumb_pano(self, path: str):
        self.settings.setValue("thumb_pano", path)
        self._apply_thumb_look()
        self._refresh_gallery()

    def _choose_thumb_pano(self):
        start = self._thumb_pano_path() or str(self.settings.value("last_dir", str(Path.home())))
        path, _f = QFileDialog.getOpenFileName(self, "Panorama for thumbnails", start,
                                               "Panoramas (*.hdr *.jpg *.jpeg *.png);;All files (*)")
        if path:
            self._set_thumb_pano(path)

    def _clear_cad_cache(self):
        """Delete the saved meshes of STEP / IGES / BREP files (they are rebuilt, slowly, the next time a file opens)."""
        from PySide6.QtWidgets import QMessageBox
        import formats
        used = formats.cad_cache_size()
        if used == 0:
            self.statusBar().showMessage("The CAD conversion cache is already empty.", 5000)
            return
        mb = f"{used / 1024 ** 2:,.0f} MB"
        if QMessageBox.question(self, "Clear the CAD conversion cache",
                                f"Delete the saved meshes of CAD files ({mb})?\n\nYour CAD files are not touched. "
                                "Each one is converted again, which can take minutes, the next time you open it."
                                ) != QMessageBox.Yes:
            return
        freed = formats.clear_cad_cache()
        self.statusBar().showMessage(f"Cleared the CAD conversion cache ({freed / 1024 ** 2:,.0f} MB freed).", 8000)

    def _refresh_all_thumbnails(self):
        paths = self.gallery.file_paths()
        for p in paths:
            self.thumbs.forget(p)
        self._refresh_gallery()
        self.statusBar().showMessage(f"Refreshing {len(paths)} thumbnails…", 6000)
