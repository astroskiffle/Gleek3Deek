"""File actions from the gallery: rename, clipboard, copy to / move to, undo, delete (the work itself is in fileops.py).

Methods of MainWindow, split out of main.py. The widget classes they use are in main_widgets.py."""
from __future__ import annotations

import os
from PySide6.QtCore import QFile, QMimeData, QProcess, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QInputDialog, QLineEdit, QMessageBox
from PySide6.QtWidgets import QApplication
from formats import asset_ext
import fileops
import notes
import folderops
from panels import BatchRenameDialog, TransferDialog
from library import push_recent
from turn import IDENTITY
from gallery import ORIENT, orient_state, set_orient_state
from main_widgets import fileops_companion_count



def _notes_dir_of(win) -> str:
    lib = getattr(win, "library", None)
    return os.path.join(lib.root, "notes") if lib is not None else ""


def _measure_undoable(win) -> bool:
    """Ctrl+Z in the viewer, while measuring, takes the last measure point away instead of undoing a file change."""
    v = getattr(win, "viewer", None)
    stack = getattr(win, "stack", None)
    return bool(v is not None and stack is not None and stack.currentWidget() is v
                and getattr(v, "measure_on", False) and getattr(v, "_meas_pts", None))

class FileActionsMixin:
    """File actions from the gallery: rename, clipboard, copy to / move to, undo, delete (the work itself is in fileops.py)."""

    def _notes_changed(self, path: str):
        """A model's notes were added to, resolved or deleted: update the badge on its card in every pane."""
        for pane in [self.gallery] + [x for x in getattr(self, "_galleries", []) if x is not self.gallery]:
            pane.refresh_notes_badge(path)

    # ----- file operations from the gallery (rename / copy / paste / delete) --------
    @staticmethod
    def _split_name(name: str):
        ext = asset_ext(name)
        return (name[:-len(ext)] if ext else name), ext

    def _rename_file(self, path: str):
        folder, old = os.path.split(path)
        base, ext = self._split_name(old)
        label = f"New name (the {ext} ending is kept):" if ext else "New name:"
        new_base, ok = QInputDialog.getText(self, "Rename", label, QLineEdit.Normal, base)
        new_base = new_base.strip()
        if not ok or not new_base or new_base == base:
            return
        if new_base in (".", "..") or any(c in new_base for c in '\\/:*?"<>|'):
            QMessageBox.warning(self, "Rename", 'A file name can\'t contain any of:  \\ / : * ? " < > |')
            return
        dst = os.path.join(folder, new_base + ext)
        if os.path.exists(dst) and os.path.normcase(dst) != os.path.normcase(path):
            QMessageBox.warning(self, "Rename", f"A file called “{new_base + ext}” already exists here.")
            return
        old_cache = self.thumbs._cache_file(path)      # remember the thumbnail before the name changes
        try:
            os.rename(path, dst)
        except OSError as e:
            QMessageBox.warning(self, "Rename", f"Could not rename the file.\n\n{e}")
            return
        self._push_undo(f"rename of {old}", [(path, dst)], [(path, dst)])
        self.library.rename(path, dst)                 # keep its tags, colour and rating
        notes.move_sidecar(path, dst, _notes_dir_of(self))     # and its notes
        set_orient_state(dst, orient_state(path))              # keep its Y-up / Z-up choice
        set_orient_state(path, ("Y", IDENTITY))
        self.thumbs.adopt(old_cache, dst)              # the renamed file keeps its thumbnail
        if self.current_path == path:
            self.current_path = dst
        self._refresh_gallery(select=dst)
        self.statusBar().showMessage(f"Renamed to {new_base + ext}", 6000)

    def _batch_rename(self, paths: list):
        paths = [p for p in paths if os.path.isfile(p)]
        if len(paths) < 2:
            return
        dlg = BatchRenameDialog(self, paths, str(self.settings.value("fileops/rename_pattern", "[name]_###") or "[name]_###"))
        if dlg.exec() != QDialog.Accepted:
            return
        self.settings.setValue("fileops/rename_pattern", dlg.pattern_text())
        pairs = dlg.pairs()
        caches = {s: self.thumbs._cache_file(s) for s, _d in pairs}        # before the names change
        done, err = fileops.rename_many(pairs)
        if err:
            QMessageBox.warning(self, "Batch rename", f"Nothing was renamed.\n\n{err}")
            return
        for src, dst in done:
            self.library.rename(src, dst)
            notes.move_sidecar(src, dst, _notes_dir_of(self))
            set_orient_state(dst, orient_state(src))
            set_orient_state(src, ("Y", IDENTITY))
            self.thumbs.adopt(caches.get(src), dst)
            if self.current_path == src:
                self.current_path = dst
        self._push_undo(f"rename of {len(done)} files", done, done, batch=True)
        self._refresh_gallery(select=done[0][1] if done else "")
        self.statusBar().showMessage(f"Renamed {len(done)} files", 6000)

    def _put_on_clipboard(self, paths: list, cut: bool):
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(p) for p in paths])         # lets Explorer/Finder paste them too
        md.setText("\n".join(paths))
        if cut:
            md.setData(self.CUT_MIME, b"1")
            md.setData("Preferred DropEffect", (2).to_bytes(4, "little"))   # what Explorer's own Cut sets
        QApplication.clipboard().setMimeData(md)

    @staticmethod
    def _what(paths: list) -> str:
        return os.path.basename(paths[0]) if len(paths) == 1 else f"{len(paths)} files"

    def _copy_files(self, paths: list):
        self._put_on_clipboard(paths, cut=False)
        self.statusBar().showMessage(f"Copied {self._what(paths)}", 6000)

    def _cut_files(self, paths: list):
        self._put_on_clipboard(paths, cut=True)
        self.statusBar().showMessage(f"Cut {self._what(paths)}: paste into a folder to move it", 6000)

    def _clipboard_files(self):
        """(files on the clipboard, True if they were cut rather than copied)."""
        md = QApplication.clipboard().mimeData()
        if md is None or not md.hasUrls():
            return [], False
        files = [u.toLocalFile() for u in md.urls() if u.isLocalFile() and os.path.isfile(u.toLocalFile())]
        cut = md.hasFormat(self.CUT_MIME)
        if not cut and md.hasFormat("Preferred DropEffect"):
            data = bytes(md.data("Preferred DropEffect"))
            cut = bool(data) and data[0] == 2
        return files, cut

    def _companions_pref(self) -> bool:
        return self.settings.value("fileops/companions", True, type=bool)

    def _paste_files(self):
        folder = self.gallery.folder
        files, cut = self._clipboard_files()
        if not folder or self.gallery.virtual or not files:
            self.statusBar().showMessage("Nothing to paste here: copy files first, and open a normal folder", 6000)
            return
        done = self._run_transfer(files, folder, move=cut, companions=self._companions_pref())
        if done and cut:
            QApplication.clipboard().clear()                    # a cut can only be pasted once

    def _transfer_files(self, paths: list, move: bool):
        recent = [p for p in self._fileops_recent() if os.path.isdir(p)]
        start = recent[0] if recent else (self.gallery.folder or "")
        dlg = TransferDialog(self, move, len(paths), recent, start, self._companions_pref())
        if dlg.exec() != QDialog.Accepted:
            return
        dest = dlg.folder()
        self.settings.setValue("fileops/recent", push_recent(self._fileops_recent(), dest, 8))
        self.settings.setValue("fileops/companions", dlg.include_companions())
        self._run_transfer(paths, dest, move, dlg.include_companions())

    def _files_dropped(self, paths: list, dest: str, move: bool):
        """Model files were dropped on a folder (in the tree, as a tile in the gallery, or the open folder)."""
        self.settings.setValue("fileops/recent", push_recent(self._fileops_recent(), dest, 8))
        self._run_transfer(paths, dest, move, self._companions_pref())

    def _duplicate_files(self, paths: list):
        """Ctrl+D: a copy of each model beside the original, named "name - Copy", with its companion files shared."""
        by_folder = {}
        for p in paths:
            if os.path.isfile(p):
                by_folder.setdefault(os.path.dirname(p), []).append(p)
        for folder, files in by_folder.items():
            self._run_transfer(files, folder, False, self._companions_pref(), quiet=True)

    def _reveal(self, path: str, inside: bool = False):
        """Show a file or folder in Explorer / Finder / the file manager."""
        cmd = fileops.reveal_command(path, inside)
        if cmd is None or not os.path.exists(path):
            self.statusBar().showMessage("That is no longer there", 5000)
            return
        prog, args, native = cmd
        proc = QProcess(self)
        proc.setProgram(prog)
        if native is not None and hasattr(proc, "setNativeArguments"):
            proc.setNativeArguments(native)
        else:
            proc.setArguments(args)
        started = proc.startDetached()
        if isinstance(started, tuple):
            started = started[0]
        if not started:                                   # no such program: let the system open the folder
            QDesktopServices.openUrl(QUrl.fromLocalFile(path if inside else os.path.dirname(path)))

    def _fileops_recent(self) -> list:
        v = self.settings.value("fileops/recent", [])
        return [str(p) for p in ([v] if isinstance(v, str) else (v or []))]

    def _run_transfer(self, paths: list, dest: str, move: bool, companions: bool, quiet: bool = False) -> bool:
        """Plan, do and report one copy or move. True if at least one model was transferred. `quiet` leaves out the
        information box that only lists notes (a duplicate is always saved under a new name, which is no news)."""
        title = "Move" if move else "Copy"
        try:
            plan = fileops.plan_transfer(paths, dest, move, companions)
        except fileops.FileOpsError as e:
            QMessageBox.warning(self, title, str(e))
            return False
        caches = {b.model.src: self.thumbs._cache_file(b.model.src) for b in plan.bundles}
        res = fileops.Result()
        if plan.bundles:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                res = fileops.execute(plan)
            finally:
                QApplication.restoreOverrideCursor()
        if res.moves:
            n_models = sum(1 for _s, _d, mv in res.models if mv)
            self._push_undo(f"move of {self._what([m[0] for m in res.models if m[2]]) if n_models else 'files'}",
                            res.moves, [(s, d) for s, d, mv in res.models if mv])
        last = ""
        for src, dst, moved in res.models:
            if moved:
                self.library.rename(src, dst)                   # tags, colour and rating follow the file
                notes.move_sidecar(src, dst, _notes_dir_of(self))
                set_orient_state(dst, orient_state(src))
                set_orient_state(src, ("Y", IDENTITY))
                if self.current_path == src:
                    self.current_path = dst
            if not moved:
                set_orient_state(dst, orient_state(src))                # a copy is oriented like the original
            self.thumbs.adopt(caches.get(src), dst)             # the new file starts with the same thumbnail
            last = dst
        in_view = last if os.path.normcase(os.path.dirname(last)) == os.path.normcase(self.gallery.folder or "?") else ""
        self._refresh_gallery(select=in_view)
        n = len(res.models)
        extra = fileops_companion_count(res)
        msg = f"{'Moved' if move else 'Copied'} {n} model{'s' if n != 1 else ''}" if n else f"Nothing was {title.lower()}d"
        if extra:
            msg += f" and {extra} companion file{'s' if extra != 1 else ''}"
        self.statusBar().showMessage(msg + f" to {os.path.basename(dest) or dest}", 8000)
        problems = [f"{os.path.basename(p)}: {why}" for p, why in plan.skipped] + res.errors
        if problems or (plan.notes and not quiet):
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Warning if problems else QMessageBox.Information)
            box.setWindowTitle(title)
            box.setText("Some files were left alone:" if problems else msg)
            lines = problems[:10] + ([f"… and {len(problems) - 10} more"] if len(problems) > 10 else []) + plan.notes[:6]
            box.setInformativeText("\n".join(lines))
            box.exec()
        return bool(n)

    def _push_undo(self, label: str, moves: list, models: list, batch: bool = False):
        self._undo.append({"label": label, "moves": list(moves), "models": list(models), "batch": batch})
        del self._undo[:-self.MAX_UNDO]
        self._update_undo_action()

    def _update_undo_action(self):
        if _measure_undoable(self):
            self.act_undo.setText("Undo measure point\tCtrl+Z")
            self.act_undo.setEnabled(True)
        elif self._undo:
            self.act_undo.setText(f"Undo {self._undo[-1]['label']}\tCtrl+Z")
            self.act_undo.setEnabled(True)
        else:
            self.act_undo.setText("Undo\tCtrl+Z")
            self.act_undo.setEnabled(False)

    def _update_edit_actions(self):
        """Cut/Copy need a selection; Paste needs something file-shaped on the clipboard -- same gates as the
        gallery's own right-click menu (gallery.py's _context_menu), kept in sync here for the Edit menu."""
        has_selection = bool(self.gallery.selected_files())
        self.act_cut.setEnabled(has_selection)
        self.act_copy.setEnabled(has_selection)
        mime = QApplication.clipboard().mimeData()
        self.act_paste.setEnabled(bool(mime is not None and mime.hasUrls()))

    def _undo_last(self):
        if _measure_undoable(self):
            self.viewer.measure_undo_point()
            self._update_undo_action()
            return
        if not self._undo:
            return
        entry = self._undo.pop()
        self._update_undo_action()
        if entry.get("made_folder"):                         # a new folder: take it away again, but only while it is empty
            made = entry["made_folder"]
            try:
                os.rmdir(made)
            except OSError:
                QMessageBox.warning(self, "Undo", "The new folder was not removed because it is no longer empty (or is in use).")
                return
            self._refresh_gallery()
            self.statusBar().showMessage(f"Undid the {entry['label']}", 8000)
            return
        if entry.get("folder"):                              # a folder rename: put the old name back
            src, dst = entry["folder"]
            if not os.path.isdir(dst) or os.path.exists(src):
                QMessageBox.warning(self, "Undo", "The folder could not be put back (it was changed or removed since, or the old name is taken).")
                return
            err = self._apply_folder_rename(dst, src, folderops.move_folder if entry.get("moved") else os.rename)
            if err:
                QMessageBox.warning(self, "Undo", f"Could not put the folder back.\n\n{err}")
                return
            self._refresh_gallery(select=src)
            self.statusBar().showMessage(f"Undid the {entry['label']}", 8000)
            return
        caches = {d: self.thumbs._cache_file(d) for _s, d in entry["models"]}
        if entry.get("batch"):
            back, err = fileops.rename_many([(d, s) for s, d in entry["moves"]])
            restored, skipped = len(back), ([] if not err else [d for _s, d in entry["moves"]])
            if err:
                QMessageBox.warning(self, "Undo", f"Nothing was changed.\n\n{err}")
        else:
            restored, skipped = fileops.undo_moves(entry["moves"])
        last = ""
        for src, dst in entry["models"]:
            if os.path.isfile(src) and not os.path.exists(dst):   # this model is back where it was
                self.library.rename(dst, src)
                notes.move_sidecar(dst, src, _notes_dir_of(self))
                set_orient_state(src, orient_state(dst))
                set_orient_state(dst, ("Y", IDENTITY))
                self.thumbs.adopt(caches.get(dst), src)
                if self.current_path == dst:
                    self.current_path = src
                last = src
        in_view = last if last and os.path.normcase(os.path.dirname(last)) == os.path.normcase(self.gallery.folder or "?") else ""
        self._refresh_gallery(select=in_view)
        self.statusBar().showMessage(
            f"Undid the {entry['label']}" + (f" ({restored} file{'s' if restored != 1 else ''} put back)" if restored else ""), 8000)
        if skipped:
            QMessageBox.warning(
                self, "Undo", "These could not be put back (they were changed or removed since, or the old name is "
                              "taken):\n\n" + "\n".join(os.path.basename(p) for p in skipped[:10])
                + (f"\n… and {len(skipped) - 10} more" if len(skipped) > 10 else ""))

    def _delete_files(self, paths: list):
        n = len(paths)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Delete")
        box.setText(f"Move “{os.path.basename(paths[0])}” to the Recycle Bin / Trash?" if n == 1
                    else f"Move {n} files to the Recycle Bin / Trash?")
        notes = {".obj": "an OBJ's .mtl material file and textures", ".gltf": "a glTF's .bin and texture files"}
        extra = sorted({notes[asset_ext(p)] for p in paths if asset_ext(p) in notes})
        if extra:
            box.setInformativeText("Not deleted: " + " and ".join(extra) + ".")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.Cancel)
        box.setDefaultButton(QMessageBox.Cancel)
        if box.exec() != QMessageBox.Yes:
            return
        deleted, errors, ask_permanent = 0, [], None
        for path in paths:
            res = QFile.moveToTrash(path)
            if not (res[0] if isinstance(res, tuple) else bool(res)):
                if ask_permanent is None:
                    ask_permanent = QMessageBox.question(
                        self, "Delete", "Some files could not be moved to the Recycle Bin / Trash.\n\n"
                                        "Delete them permanently instead?",
                        QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes
                if not ask_permanent:
                    errors.append(os.path.basename(path))
                    continue
                try:
                    os.remove(path)
                except OSError as e:
                    errors.append(f"{os.path.basename(path)}: {e}")
                    continue
            deleted += 1
            if self.current_path == path:
                self.current_path = ""
            self.library.remove(path)
        self._refresh_gallery()
        self.statusBar().showMessage(f"Deleted {deleted} file{'s' if deleted != 1 else ''}", 6000)
        if errors:
            QMessageBox.warning(self, "Delete", "Could not delete:\n\n" + "\n".join(errors[:8]))
