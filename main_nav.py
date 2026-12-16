"""Navigation: the address bar, the folder tree, favourite and recent folders.

Methods of MainWindow, split out of main.py. The widget classes they use are in main_widgets.py."""
from __future__ import annotations

import os
from pathlib import Path
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QFileDialog, QMenu
from PySide6.QtWidgets import QListWidgetItem, QAbstractItemView
from library import push_recent
from gallery import reveal_label


class NavigationMixin:
    """Navigation: the address bar, the folder tree, favourite and recent folders."""

    def _choose_folder(self):
        start = str(self.settings.value("last_dir", str(Path.home())))
        d = QFileDialog.getExistingDirectory(self, "Open folder", start)
        if d:
            self.goto_folder(d)

    # ----- address bar
    def _address_error(self, bad: bool):
        self.address.setProperty("bad", bool(bad))
        self.address.style().unpolish(self.address)
        self.address.style().polish(self.address)

    def _current_folder(self) -> str:
        return str(self.settings.value("last_dir", str(Path.home())))

    def _address_entered(self):
        raw = self.address.text().strip().strip('"').strip("'")
        if not raw:
            self.address.setText(self._current_folder())
            self._address_error(False)
            return
        path = os.path.normpath(os.path.expandvars(os.path.expanduser(raw)))
        if os.path.isfile(path):
            self._address_error(False)
            self.goto_folder(os.path.dirname(path))
            self.open_asset(path)
        elif os.path.isdir(path):
            self._address_error(False)
            self.goto_folder(path)
            self.gallery.setFocus()
        else:
            self._address_error(True)
            self.statusBar().showMessage(f"Folder not found: {raw}", 6000)

    def _focus_address(self):
        if self.stack.currentWidget() is self.viewer:
            self.close_viewer()
        self.address.setFocus()
        self.address.selectAll()

    def _go_up(self):
        cur = self._current_folder()
        parent = os.path.dirname(os.path.normpath(cur))
        if parent and parent != cur and os.path.isdir(parent):
            self.goto_folder(parent)

    def goto_folder(self, folder: str):
        self.address.setText(os.path.normpath(folder))
        self._address_error(False)
        idx = self.fs.index(folder)
        if self.gallery.virtual:                       # leave a smart-folder view even if the tree row is unchanged
            self._leave_smart(folder)
        self.tree.setCurrentIndex(idx)   # triggers _tree_changed -> gallery
        self.tree.scrollTo(idx, QAbstractItemView.PositionAtCenter)
        self.tree.expand(idx)

    def _tree_changed(self, cur, _prev):
        if getattr(self, "_tree_sync", False):
            return
        path = self.fs.filePath(cur)
        if os.path.isdir(path):
            self.settings.setValue("last_dir", path)
            self._visit(path)
            self._note_recent(path)
            self.address.setText(os.path.normpath(path))
            self.address.setPlaceholderText("Type a folder path and press Enter…")
            self._address_error(False)
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
            self._request_thumbs(self.gallery.populate(path))
            self.statusBar().showMessage(path)
            if self.stack.currentWidget() is self.viewer:
                self.close_viewer()

    # ----- favourite and recent folders -----------------------------------------------------------
    def _recent_list(self) -> list:
        v = self.settings.value("recent_folders", [])
        if isinstance(v, str):
            v = [v] if v else []
        return [str(p) for p in (v or [])]

    def _note_recent(self, path: str):
        self.settings.setValue("recent_folders", push_recent(self._recent_list(), path))

    def _open_folder_entry(self, path: str):
        """Open a favourite or recent folder; one that is gone (an unplugged drive, say) gets a message."""
        if os.path.isdir(path):
            self.goto_folder(path)
        else:
            self.statusBar().showMessage(f"Folder not found: {path}  (is the drive connected?)", 8000)

    def _refresh_favourites(self):
        # Alphabetical by name, not add order, so a multi-column list of starred folders can be scanned at a
        # glance rather than hunting through the order they happened to be added in.
        favs = sorted(self.library.fav_paths(),
                       key=lambda p: (os.path.basename(p.rstrip("\\/")).lower(), p.lower()))
        self.fav_delegate.favs = {os.path.normcase(os.path.normpath(p)) for p in favs}
        for gl in self._galleries:
            gl.set_favourites(favs)                      # gold icon and star on the folder tiles and rows
        self.tree.viewport().update()
        self.fav_list.clear()
        for p in favs:
            it = QListWidgetItem("★ " + (os.path.basename(p.rstrip("\\/")) or p))
            it.setData(Qt.UserRole, p)
            it.setToolTip(p)
            if not os.path.isdir(p):
                it.setForeground(QColor("#6b7480"))
                it.setToolTip(p + "\n(not found right now)")
            self.fav_list.addItem(it)
        if favs:
            # Column width sized to the longest favourite currently shown (capped, so one long folder name
            # can't force everything down to a single column); long names still elide with a full-path tooltip.
            fm = self.fav_list.fontMetrics()
            widest = max((fm.horizontalAdvance("★ " + (os.path.basename(p.rstrip("\\/")) or p))
                          for p in favs), default=fm.horizontalAdvance("★ some favourite"))
            col_w = min(max(widest + 24, fm.horizontalAdvance("★ some favourite")), 260)
            row_h = self.fav_list.sizeHintForRow(0) if self.fav_list.count() else fm.height() + 10
            self.fav_list.setGridSize(QSize(col_w, row_h))
        self.fav_label.setVisible(bool(favs))
        self.fav_list.setVisible(bool(favs))             # no empty box when there are no favourites

    def _add_favourite(self, folder: str):
        if not folder or not os.path.isdir(folder):
            return
        r = self.library.add_fav(folder)
        if r == "full":
            self.statusBar().showMessage("Favourites are full (20). Remove one first.", 6000)
        elif r == "added":
            self.statusBar().showMessage(f"Added to favourites: {folder}", 5000)
        self._refresh_favourites()
        self._library_saved()

    def _remove_favourite(self, folder: str):
        if self.library.remove_fav(folder):
            self.statusBar().showMessage("Removed from favourites (the folder itself is untouched)", 5000)
        self._refresh_favourites()
        self._library_saved()

    def _tree_menu(self, pos):
        idx = self.tree.indexAt(pos)
        path = self.fs.filePath(idx) if idx.isValid() else ""
        if not path or not os.path.isdir(path):
            return
        menu = QMenu(self)
        if self.library.is_fav(path):
            menu.addAction("Remove from favourites", lambda: self._remove_favourite(path))
        else:
            menu.addAction("Add to favourites", lambda: self._add_favourite(path))
        menu.addSeparator()
        menu.addAction("New folder inside…", lambda: self._new_folder(path))
        menu.addAction(reveal_label(), lambda: self._reveal(path, False))
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _fav_list_menu(self, pos):
        it = self.fav_list.itemAt(pos)
        if it is None:
            return
        path = it.data(Qt.UserRole)
        menu = QMenu(self)
        menu.addAction("Remove from favourites", lambda: self._remove_favourite(path))
        menu.exec(self.fav_list.viewport().mapToGlobal(pos))

    def _build_fav_menu(self):
        m = self.fav_menu
        m.clear()
        here = self._current_folder()
        if self.library.is_fav(here):
            m.addAction("Remove this folder from favourites", lambda: self._remove_favourite(here))
        else:
            m.addAction("Add this folder to favourites", lambda: self._add_favourite(here))
        favs = self.library.fav_paths()
        if favs:
            m.addSeparator()
            for p in favs:
                label = (os.path.basename(p.rstrip("\\/")) or p) + ("" if os.path.isdir(p) else "  (not found)")
                a = m.addAction("★ " + label, lambda _=False, p=p: self._open_folder_entry(p))
                a.setToolTip(p)
                a.setEnabled(os.path.isdir(p))
            rm = m.addMenu("Remove a favourite")
            for p in favs:
                rm.addAction(p, lambda _=False, p=p: self._remove_favourite(p))

    def _build_recent_menu(self):
        m = self.recent_menu
        m.clear()
        items = self._recent_list()
        for p in items:
            a = m.addAction(p, lambda _=False, p=p: self._open_folder_entry(p))
            a.setEnabled(os.path.isdir(p))
        if not items:
            m.addAction("(none yet)").setEnabled(False)
        else:
            m.addSeparator()
            m.addAction("Clear this list", lambda: self.settings.setValue("recent_folders", []))

    # ----- recent files (models opened, as opposed to folders visited) ----------------------------
    def _recent_files_list(self) -> list:
        v = self.settings.value("recent_files", [])
        if isinstance(v, str):
            v = [v] if v else []
        return [str(p) for p in (v or [])]

    def _note_recent_file(self, path: str):
        self.settings.setValue("recent_files", push_recent(self._recent_files_list(), path))

    def _open_recent_file(self, path: str):
        """Open a recently-opened model; one that has moved or gone gets a message, like a missing recent folder."""
        if not os.path.isfile(path):
            self.statusBar().showMessage(f"File not found: {path}  (was it moved or deleted?)", 8000)
            return
        folder = os.path.dirname(path)
        if os.path.normcase(os.path.normpath(folder)) != os.path.normcase(os.path.normpath(self._current_folder())):
            self.goto_folder(folder)
        self.open_asset(path)
        self.gallery.select_path(path)

    def _build_recent_files_menu(self):
        m = self.recent_files_menu
        m.clear()
        items = self._recent_files_list()
        for p in items:
            a = m.addAction(os.path.basename(p) or p, lambda _=False, p=p: self._open_recent_file(p))
            a.setToolTip(p)
            a.setEnabled(os.path.isfile(p))
        if not items:
            m.addAction("(none yet)").setEnabled(False)
        else:
            m.addSeparator()
            m.addAction("Clear this list", lambda: self.settings.setValue("recent_files", []))

    def _tree_double(self, idx):
        path = self.fs.filePath(idx)
        if os.path.isfile(path):
            self.open_asset(path)
