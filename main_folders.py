"""Folder actions from the gallery: rename, delete, copy and move (the disk work is in folderops.py).

Methods of MainWindow, split out of main.py. The widget classes they use are in main_widgets.py."""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from PySide6.QtCore import QFile, Qt
from PySide6.QtWidgets import QDialog, QFileDialog, QInputDialog, QLineEdit, QMessageBox
from PySide6.QtWidgets import QApplication
from formats import ALL_EXTS, asset_ext
import folderops
from panels import TransferDialog
from library import push_recent
from turn import IDENTITY
from gallery import ORIENT, orient_state, set_orient_state


def folder_name_problem(name: str) -> str:
    """Why `name` cannot be a folder name ("" when it can)."""
    if not name or name in (".", "..") or any(c in name for c in '\\/:*?"<>|') or name.endswith("."):
        return 'A folder name can\'t be empty, contain any of:  \\ / : * ? " < > |  or end with a dot.'
    return ""


class FolderActionsMixin:
    """Folder actions from the gallery: rename, delete, copy and move (the disk work is in folderops.py)."""

    def _folders_to_other_pane(self, g, folders: list, move: bool):
        """Copy or move folders (with everything in them) into the folder the other pane shows."""
        if len(self._galleries) < 2 or not self._dual_on():
            return
        other = self._galleries[1 - self._galleries.index(g)]
        if other.virtual or not other.folder or not os.path.isdir(other.folder):
            self.statusBar().showMessage("The other pane is not showing a normal folder, so there is nowhere to put the folders", 6000)
            return
        self._transfer_folders_to(folders, other.folder, move)

    def _transfer_folders_to(self, folders: list, dest: str, move: bool):
        """Plan, do and report the copy or move of folders into `dest`."""
        title = "Move" if move else "Copy"
        plan = folderops.plan_folder_transfer(folders, dest, move, self._folder_protected)
        done, errors = [], []
        if plan.items:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                for src, dst in plan.items:
                    name = os.path.basename(src.rstrip("\\/"))
                    if move:
                        err = self._apply_folder_rename(src, dst, folderops.move_folder)
                        if err:
                            errors.append(f"{name}: {err}")
                            continue
                    else:
                        snap = self._model_snapshot(src)
                        try:
                            folderops.copy_folder(src, dst)
                        except (OSError, shutil.Error) as e:
                            errors.append(f"{name}: {e}")
                            continue
                        for p, cache, up in snap:                  # a copy is oriented and drawn like the original
                            new = self._swap_prefix(p, src, dst)
                            if up != ("Y", IDENTITY):
                                set_orient_state(new, up)
                            self.thumbs.adopt(cache, new)
                    done.append((src, dst))
            finally:
                QApplication.restoreOverrideCursor()
        if move:
            for src, dst in done:
                self._undo.append({"label": f"move of folder {os.path.basename(src.rstrip(chr(92) + '/'))}", "moves": [], "models": [],
                                   "batch": False, "folder": (src, dst), "moved": True})
            del self._undo[:-self.MAX_UNDO]
            self._update_undo_action()
        self._refresh_gallery()
        n = len(done)
        if n:
            self.statusBar().showMessage(
                f"{'Moved' if move else 'Copied'} {n} folder{'s' if n != 1 else ''} to {os.path.basename(dest.rstrip(chr(92) + '/')) or dest}", 8000)
        else:
            self.statusBar().showMessage(f"Nothing was {title.lower()}d", 6000)
        problems = [f"{os.path.basename(p.rstrip(chr(92) + '/'))}: {why}" for p, why in plan.skipped] + errors
        if problems:
            QMessageBox.warning(self, title, "Some folders were left alone:\n\n" + "\n".join(problems[:10])
                                + (f"\n… and {len(problems) - 10} more" if len(problems) > 10 else ""))

    def _transfer_items(self, files: list, folders: list, move: bool):
        """Copy to… / Move to… when folders are involved: one destination for the files and the folders."""
        recent = [p for p in self._fileops_recent() if os.path.isdir(p)]
        start = recent[0] if recent else (self.gallery.folder or "")
        if files:
            dlg = TransferDialog(self, move, len(files), recent, start, self._companions_pref())
            if dlg.exec() != QDialog.Accepted:
                return
            dest = dlg.folder()
            self.settings.setValue("fileops/companions", dlg.include_companions())
            companions = dlg.include_companions()
        else:
            dest = QFileDialog.getExistingDirectory(self, ("Move" if move else "Copy") + " the folder" + ("s" if len(folders) != 1 else "") + " to…", start)
            companions = False
            if not dest:
                return
            dest = os.path.normpath(dest)
        self.settings.setValue("fileops/recent", push_recent(self._fileops_recent(), dest, 8))
        if files:
            self._run_transfer(files, dest, move, companions)
        if folders:
            self._transfer_folders_to(folders, dest, move)

    @staticmethod
    def _under(path: str, base: str) -> bool:
        """`path` is `base` or inside it."""
        p, b = os.path.normcase(os.path.normpath(path)), os.path.normcase(os.path.normpath(base))
        return p == b or p.startswith(b + os.sep)

    @staticmethod
    def _swap_prefix(path: str, old: str, new: str) -> str:
        """`path` (at or under `old`) as it reads under `new`."""
        old = os.path.normpath(old)
        rest = os.path.normpath(path)[len(old):].lstrip("\\/")
        return os.path.join(new, rest) if rest else os.path.normpath(new)

    def _model_snapshot(self, folder: str, cap: int = 4000) -> list:
        """(path, thumbnail file, Z-up) of the models inside a folder, taken before the folder changes."""
        out = []
        for root, _dirs, files in os.walk(folder):
            for f in files:
                if asset_ext(f) in ALL_EXTS:
                    p = os.path.join(root, f)
                    out.append((p, self.thumbs._cache_file(p), orient_state(p)))
            if len(out) >= cap:
                break
        return out

    def _apply_folder_rename(self, src: str, dst: str, mover=os.rename):
        """Rename (or move) a folder on disk and make everything that remembers its path follow: tags, colours and ratings
        of the files in it, favourites, Z-up choices, thumbnails, recent lists, the panes. `mover` does the disk work
        (a rename by default). Returns an error text ('' = done)."""
        if self.library.path and self._under(self.library.path, src):
            return "The library file is inside this folder, so the folder cannot be renamed or moved from here."
        moved = self._model_snapshot(src)                  # before the name changes
        try:
            mover(src, dst)
        except OSError as e:
            return str(e)
        self.library.rename_folder(src, dst)
        for p, cache, up in moved:
            new = self._swap_prefix(p, src, dst)
            if up != ("Y", IDENTITY):
                set_orient_state(new, up)
                set_orient_state(p, ("Y", IDENTITY))
            self.thumbs.adopt(cache, new)
        for key in ("recent_folders", "fileops/recent"):
            v = self.settings.value(key, [])
            v = [v] if isinstance(v, str) and v else (v or [])
            self.settings.setValue(key, [self._swap_prefix(str(p), src, dst) if self._under(str(p), src) else str(p) for p in v])
        if self.current_path and self._under(self.current_path, src):
            self.current_path = self._swap_prefix(self.current_path, src, dst)
        for g in self._galleries:                          # a pane that was showing the folder or one inside it follows
            if g.folder and not g.virtual and self._under(g.folder, src):
                where = self._swap_prefix(g.folder, src, dst)
                if g is self.gallery:
                    self.goto_folder(where)
                else:
                    self._request_thumbs(g.populate(where), g)
        self._refresh_favourites()
        self._library_saved()
        return ""

    def _new_folder(self, parent: str):
        """Make a new, empty folder inside `parent` and select it. Ctrl+Z removes it again while it is still empty."""
        if not os.path.isdir(parent):
            return
        name, ok = QInputDialog.getText(self, "New folder", f"Name of the new folder in “{os.path.basename(parent.rstrip(chr(92) + '/')) or parent}”:",
                                        QLineEdit.Normal, "New folder")
        name = name.strip()
        if not ok or not name:
            return
        bad = folder_name_problem(name)
        if bad:
            QMessageBox.warning(self, "New folder", bad)
            return
        dst = os.path.join(parent, name)
        if os.path.exists(dst):
            QMessageBox.warning(self, "New folder", f"“{name}” already exists here.")
            return
        try:
            os.mkdir(dst)
        except OSError as e:
            QMessageBox.warning(self, "New folder", f"Could not make the folder.\n\n{e}")
            return
        self._undo.append({"label": f"new folder {name}", "moves": [], "models": [], "batch": False, "made_folder": dst})
        del self._undo[:-self.MAX_UNDO]
        self._update_undo_action()
        self._refresh_gallery(select=dst if os.path.normcase(parent) == os.path.normcase(self.gallery.folder or "?") else "")
        self.statusBar().showMessage(f"Made the folder {name}", 6000)

    def _rename_folder(self, path: str):
        if not os.path.isdir(path):
            return
        parent, old = os.path.split(os.path.normpath(path))
        new, ok = QInputDialog.getText(self, "Rename folder", "New folder name:", QLineEdit.Normal, old)
        new = new.strip()
        if not ok or not new or new == old:
            return
        bad = folder_name_problem(new)
        if bad:
            QMessageBox.warning(self, "Rename folder", bad)
            return
        dst = os.path.join(parent, new)
        if os.path.exists(dst) and os.path.normcase(dst) != os.path.normcase(path):
            QMessageBox.warning(self, "Rename folder", f"“{new}” already exists here.")
            return
        err = self._apply_folder_rename(path, dst)
        if err:
            hint = ("\n\nWindows may have the folder open (it can be expanded in the folder tree, or shown in the other pane, "
                    "or open in another program). Close or leave it and try again.") if "denied" in err.lower() or "being used" in err.lower() else ""
            QMessageBox.warning(self, "Rename folder", f"Could not rename the folder.\n\n{err}{hint}")
            return
        self._undo.append({"label": f"rename of folder {old}", "moves": [], "models": [], "batch": False, "folder": (path, dst)})
        del self._undo[:-self.MAX_UNDO]
        self._update_undo_action()
        self._refresh_gallery(select=dst)
        self.statusBar().showMessage(f"Renamed the folder to {new}", 6000)

    @staticmethod
    def _folder_contents(folder: str, cap: int = 5000):
        """(files, folders, more) inside a folder, counting at most `cap` entries."""
        files = dirs = 0
        for _root, ds, fs_ in os.walk(folder):
            dirs += len(ds)
            files += len(fs_)
            if files + dirs >= cap:
                return files, dirs, True
        return files, dirs, False

    @staticmethod
    def _folder_protected(path: str) -> bool:
        """Drive roots and the user's home folder are never offered for deletion."""
        p = os.path.normcase(os.path.normpath(path))
        if os.path.dirname(p) == p:
            return True
        return p == os.path.normcase(os.path.normpath(str(Path.home())))

    def _delete_folders(self, folders: list):
        """Move folders (and everything in them) to the Recycle Bin / Trash, after asking. Never deletes permanently."""
        folders = [f for f in folders if os.path.isdir(f)]
        if not folders:
            return
        blocked = [f for f in folders if self._folder_protected(f)]
        if blocked:
            QMessageBox.information(self, "Delete folder", "This folder cannot be deleted from here:\n\n" + "\n".join(blocked[:5]))
            return
        n = len(folders)
        files = dirs = 0
        more = False
        for f in folders:
            a, b, m_ = self._folder_contents(f)
            files, dirs, more = files + a, dirs + b, more or m_
        what = (f"{files}{'+' if more else ''} file{'s' if files != 1 else ''} and {dirs}{'+' if more else ''} "
                f"folder{'s' if dirs != 1 else ''} inside")
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Delete folder" if n == 1 else "Delete folders")
        box.setText(f"Move the folder “{os.path.basename(folders[0].rstrip(chr(92) + '/'))}” and everything in it to the Recycle Bin / Trash?"
                    if n == 1 else f"Move {n} folders and everything in them to the Recycle Bin / Trash?")
        box.setInformativeText(f"It contains {what}." if n == 1 else f"They contain {what}.")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
        box.setDefaultButton(QMessageBox.Cancel)
        if box.exec() != QMessageBox.Yes:
            return
        done, errors = [], []
        for path in folders:
            res = QFile.moveToTrash(path)
            if res[0] if isinstance(res, tuple) else bool(res):
                done.append(path)
            else:
                errors.append(os.path.basename(path.rstrip("\\/")) or path)
        for path in done:
            base = os.path.normcase(os.path.normpath(path))
            for fav in list(self.library.fav_paths()):
                fp = os.path.normcase(os.path.normpath(fav))
                if fp == base or fp.startswith(base + os.sep):
                    self.library.remove_fav(fav)
            if self.current_path and os.path.normcase(os.path.normpath(self.current_path)).startswith(base + os.sep):
                self.current_path = ""
            for g in self._galleries:                       # a pane showing the deleted folder (or one inside it) goes up to its parent
                gf = os.path.normcase(os.path.normpath(g.folder)) if g.folder else ""
                if g is not self.gallery and gf and (gf == base or gf.startswith(base + os.sep)):
                    self._request_thumbs(g.populate(os.path.dirname(os.path.normpath(path))), g)
        self._refresh_favourites()
        self._library_saved()
        self._refresh_gallery()
        if done:
            self.statusBar().showMessage(f"Moved {len(done)} folder{'s' if len(done) != 1 else ''} to the Recycle Bin / Trash", 6000)
        if errors:
            QMessageBox.warning(self, "Delete folder", "Could not move to the Recycle Bin / Trash (nothing was deleted permanently):\n\n"
                                + "\n".join(errors[:8]))
