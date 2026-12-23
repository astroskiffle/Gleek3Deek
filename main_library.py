"""The library: tags, colour labels, ratings, smart folders, its location, the contact sheet.

Methods of MainWindow, split out of main.py. The widget classes they use are in main_widgets.py."""
from __future__ import annotations

import os
import time
from pathlib import Path
from PySide6.QtWidgets import QDialog, QFileDialog, QInputDialog, QLineEdit, QMessageBox, QWidgetAction
from panels import LibraryCleanupDialog, TagsDialog
from gallery import TagColumnList, close_popup_menus, color_dot_icon
from library import COLORS, parse_query, query_is_empty, split_tags


class LibraryMixin:
    """The library: tags, colour labels, ratings, smart folders, its location, the contact sheet."""

    # ----- library: tags, colour labels, ratings, smart folders ----------------------------------
    def _library_saved(self):
        if self.library.error:
            self.statusBar().showMessage(self.library.error, 10000)

    def _library_opened_badly(self):
        self.statusBar().showMessage(self.library.notice or self.library.error, 15000)
        self._offer_library_restore()

    def _offer_library_restore(self):
        """After a damaged library file was set aside: offer the newest good copy, else the library stays empty."""
        lib = self.library
        damaged, lib.damaged = lib.damaged, ""
        best = lib.best_backup() if damaged else None
        if best is None:
            return
        saved = time.strftime("%d %b %Y, %H:%M", time.localtime(best["saved"]))
        n, f = best["files"], best["favourites"]
        if QMessageBox.question(
                self, "Library file damaged",
                "The file with your tags, colour labels, ratings and favourites is damaged and could not be read.\n\n"
                f"There is a good copy from {saved}, with {n} labelled file{'s' if n != 1 else ''} and {f} favourite folder{'s' if f != 1 else ''}. "
                "Changes made after that are not in it.\n\nUse this copy? If not, the library starts empty. The damaged file is kept either way, "
                f"as {os.path.basename(damaged)}.", QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes) != QMessageBox.Yes:
            return
        if lib.restore(best["path"]):
            self._refresh_favourites()
            for g in self._galleries:
                g._rebuild()
            self.statusBar().showMessage(f"Library restored: {n} labelled file{'s' if n != 1 else ''}, as of {saved}", 15000)
        else:
            QMessageBox.warning(self, "Library file", lib.error or "The copy could not be used.")

    def _edit_tags(self, paths: list):
        lib = self.library
        sets = [{t.lower() for t in lib.get(p)["tags"]} for p in paths]
        common = set.intersection(*sets) if sets else set()
        shared = [t for t in lib.get(paths[0])["tags"] if t.lower() in common]
        dlg = TagsDialog(self, len(paths), shared, lib.all_tags())
        if dlg.exec() != QDialog.Accepted:
            return
        typed = split_tags(",".join(dlg.tags()))
        typed_l = {t.lower() for t in typed}
        removed = [t for t in shared if t.lower() not in typed_l]
        added = [t for t in typed if t.lower() not in common]
        if lib.change_tags(paths, removed, added):
            for g in self._galleries:
                g._rebuild()
            self.statusBar().showMessage(f"Tags updated for {len(paths)} file{'s' if len(paths) != 1 else ''}", 6000)
        self._library_saved()

    def _tag_chosen_from_menu(self, t: str):
        close_popup_menus()
        self._show_query(f'tag:"{t}"', f"Tag: {t}")

    def _show_query(self, query: str, title: str, select: str = ""):
        """A smart-folder view: every library file that matches the saved search, from any folder."""
        self._virtual_query = query
        self.gallery.vquery = query
        paths = self.library.find(query)
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self._request_thumbs(self.gallery.populate_paths(paths, title))
        self.address.setText("")
        self.address.setPlaceholderText(f"Smart folder: {title}   ({query})")
        self._address_error(False)
        if select:
            self.gallery.select_path(select)
        if self.stack.currentWidget() is self.viewer:
            self.close_viewer()
        self.statusBar().showMessage(f"{title}: {len(paths)} file{'s' if len(paths) != 1 else ''}", 8000)

    def _leave_smart(self, folder: str = ""):
        folder = folder or str(self.settings.value("last_dir", str(Path.home())))
        self.address.setPlaceholderText("Type a folder path and press Enter…")
        self.address.setText(os.path.normpath(folder))
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self._request_thumbs(self.gallery.populate(folder))

    def _build_library_menu(self):
        m, lib = self.library_menu, self.library
        m.clear()
        if self.gallery.virtual:
            m.addAction("← Back to the folder view", lambda: self._leave_smart(self._current_folder()))
            m.addSeparator()
        text = self.search.text().strip()
        save = m.addAction("Save this search as a smart folder…", self._save_smart)
        save.setEnabled(not query_is_empty(parse_query(text)))
        if lib.smart:
            m.addSeparator()
            for name, query in lib.smart.items():
                m.addAction(f"★ {name}", lambda _=False, n=name, q=query: self._show_query(q, n))
            dm = m.addMenu("Delete a smart folder")
            for name in lib.smart:
                dm.addAction(name, lambda _=False, n=name: self._delete_smart(n))
        m.addSeparator()
        tm = m.addMenu("Browse by tag")
        tags = lib.all_tags()
        # Most-used first picks which 60 make the cut (so a heavily-used tag is never dropped just because its name
        # comes late in the alphabet), but alphabetical is far easier to scan for a tag you already know by name and
        # doesn't reshuffle every time usage counts change -- the same reasoning TagsDialog already uses. That list
        # (up to 60 entries) is shown in newspaper-style columns rather than one long scrolling menu, for the same
        # reason TagsDialog's own "Existing tags" picker does.
        shortlist = sorted(tags[:60], key=lambda tn: tn[0].lower())
        if shortlist:
            lst = TagColumnList(shortlist)
            lst.chosen.connect(self._tag_chosen_from_menu)
            wa = QWidgetAction(tm)
            wa.setDefaultWidget(lst)
            tm.addAction(wa)
        tm.setEnabled(bool(tags))
        cm = m.addMenu("Browse by colour")
        for k, label, hexv in COLORS:
            cm.addAction(color_dot_icon(hexv), label,
                         lambda _=False, k=k, lb=label: self._show_query(f"color:{k}", f"{lb} label"))
        rm = m.addMenu("Browse by rating")
        for n in (5, 4, 3, 2, 1):
            rm.addAction("★" * n + ("  and up" if n < 5 else ""),
                         lambda _=False, n=n: self._show_query(f"rating:>={n}", f"{n}★" + (" and up" if n < 5 else "")))
        m.addSeparator()
        m.addAction("Library file…", self._library_location)
        m.addAction("Clean up library…", self._clean_up_library)

    def _save_smart(self):
        query = self.search.text().strip()
        if query_is_empty(parse_query(query)):
            return
        name, ok = QInputDialog.getText(self, "Smart folder", f"Name for the search “{query}”:",
                                        QLineEdit.Normal, query[:40])
        if ok and name.strip():
            if self.library.save_smart(name, query):
                self.statusBar().showMessage(f"Saved smart folder “{name.strip()}”", 6000)
            self._library_saved()

    def _delete_smart(self, name: str):
        self.library.delete_smart(name)
        self._library_saved()
        self.statusBar().showMessage(f"Deleted smart folder “{name}”", 6000)

    def _library_location(self):
        box = QMessageBox(self)
        box.setWindowTitle("Library file")
        box.setText("Tags, colour labels, ratings and smart folders are stored in this file:")
        box.setInformativeText(f"{self.library.path}\n\nNothing is ever written into your model files. "
                               "A backup copy (.bak) is kept next to it. Back up or move this file to keep your data.")
        choose = box.addButton("Choose another location…", QMessageBox.ActionRole)
        box.addButton(QMessageBox.Close)
        box.exec()
        if box.clickedButton() is not choose:
            return
        new, _ = QFileDialog.getSaveFileName(self, "Library file", self.library.path, "Library (*.json)",
                                             options=QFileDialog.DontConfirmOverwrite)
        if not new:
            return
        if not new.lower().endswith(".json"):
            new += ".json"
        old = self.library.path
        if self.library.move_to(new):
            self.settings.setValue("library_path", new)
            self._refresh_favourites()
            for g in self._galleries:
                g._rebuild()
            self.statusBar().showMessage(f"Library file: {new}", 8000)
            self._offer_library_restore()
        else:
            self.library.move_to(old)
            QMessageBox.warning(self, "Library file", self.library.error or "That location could not be used.")

    def _clean_up_library(self):
        """Look for library entries (tags, colour, rating) whose file is gone, offer to re-attach ones found
        elsewhere by content, and to forget the rest. Same functions (and the same backup-before-write discipline)
        the MCP server's gleek_relink_library/gleek_prune_library tools use."""
        lib_dir = os.path.dirname(os.path.abspath(self.library.path))
        roots = [lib_dir] + self.library.fav_paths()
        seen, deduped = set(), []
        for r in roots:
            if os.path.isdir(r) and os.path.normcase(r) not in seen:
                seen.add(os.path.normcase(r))
                deduped.append(r)
        dlg = LibraryCleanupDialog(self, self.library.path, deduped)
        dlg.exec()
        if dlg.applied():
            self.library.load()
            self._refresh_favourites()
            for g in self._galleries:
                g._rebuild()
            self._library_saved()

    # ----- contact sheet
    def _contact_sheet(self):
        """One picture with the thumbnails of the selected models, or of every model shown when none is selected."""
        from gallery import THUMB_PX
        from media_export import run_contact_sheet_dialog
        g = self.gallery
        paths = g.selected_files() or g.asset_paths()
        entries = []
        for p in paths:
            pm = g._thumbs.get(p)
            entries.append((p, pm.toImage() if pm is not None else None))
        title = Path(self._current_folder()).name or "Models"
        run_contact_sheet_dialog(self, entries, title, THUMB_PX, lambda m: self.statusBar().showMessage(m, 6000))
