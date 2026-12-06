"""Gleek3Deek Notes tab: review comments for the open model, kept in a small JSON file beside it (see notes.py)."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPlainTextEdit, QPushButton, QTextBrowser, QVBoxLayout, QWidget)

import notes as notes_mod

FILTERS = [("open", "Open"), ("resolved", "Resolved"), ("all", "All")]

# The input box has a visible frame in the app's accent blue (brighter while it has the keyboard) and a heading, and the
# thread above/below it is flat, so the one place that takes typing is the one that looks like a text field.
STYLE = """
#composeLabel { color: #6aa8e8; font-weight: bold; }
QPlainTextEdit#noteInput { background: #1b2028; color: #e6ebf1; border: 2px solid #3d6fa5; border-radius: 6px; padding: 5px; }
QPlainTextEdit#noteInput:focus { border-color: #6aa8e8; background: #1f2630; }
QPlainTextEdit#noteInput:disabled { border-color: #2a323d; color: #6b7684; }
QTextBrowser#noteThread { background: #10141a; border: 1px solid #232b36; border-radius: 6px; }
QPushButton#noteAdd { background: #3d6fa5; color: #ffffff; font-weight: bold; }
QPushButton#noteAdd:hover { background: #4a82c0; }
QPushButton#noteAdd:disabled { background: #252d38; color: #6b7684; }
"""


def pin_icon(number, resolved: bool):
    """A small round badge with the pin's number, in the pin's colour (orange open, green resolved); notes without a pin
    get an empty badge-sized space so the text lines up."""
    from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
    pm = QPixmap(20, 20)
    pm.fill(Qt.transparent)
    if number:
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setBrush(QColor("#5aa66b" if resolved else "#e8903a"))
        p.setPen(Qt.NoPen)
        p.drawEllipse(1, 1, 18, 18)
        f = QFont(p.font())
        f.setPixelSize(11 if number < 100 else 9)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#ffffff"))
        p.drawText(pm.rect(), Qt.AlignCenter, str(number))
        p.end()
    return QIcon(pm)


def when(stamp: str) -> str:
    return str(stamp or "").replace("T", " ")[:16]


def one_line(text: str, n: int = 70) -> str:
    t = " ".join(str(text).split())
    return t if len(t) <= n else t[: n - 1] + "\u2026"


def thread_html(n: dict) -> str:
    """The selected note and its replies as a small HTML block."""
    from html import escape
    def para(t):
        return escape(t).replace("\n", "<br>")
    status = "resolved" if n.get("status") == notes_mod.RESOLVED else "open"
    head = f"<b>{escape(n.get('author', ''))}</b> <small>{when(n.get('created'))} \u00b7 {status}</small>"
    part = n.get("part") or {}
    if part.get("name"):
        head += f"<br><small>Part: {escape(str(part['name']))}</small>"
    out = [f"<p>{head}<br>{para(n.get('text', ''))}</p>"]
    for r in n.get("replies", []):
        out.append(f"<p style='margin-left:14px'><b>{escape(r.get('author', ''))}</b> "
                   f"<small>{when(r.get('created'))}</small><br>{para(r.get('text', ''))}</p>")
    if n.get("status") == notes_mod.RESOLVED and n.get("resolved_by"):
        out.append(f"<p><small>Resolved by {escape(str(n['resolved_by']))} {when(n.get('resolved_at'))}</small></p>")
    return "".join(out)


class NotesTab(QWidget):
    """Add, reply to, resolve, edit and delete notes on the open model."""

    def __init__(self, viewer, fallback_dir=lambda: ""):
        super().__init__()
        self.viewer = viewer
        self._fallback_dir = fallback_dir
        self.store = None
        self._path = ""
        self.setStyleSheet(STYLE)
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        self.head = QLabel("Open a model to add notes.")
        self.head.setWordWrap(True)
        root.addWidget(self.head)
        row = QHBoxLayout()
        row.addWidget(QLabel("Show"))
        self.filter = QComboBox()
        for k, label in FILTERS:
            self.filter.addItem(label, k)
        self.filter.currentIndexChanged.connect(self._fill)
        row.addWidget(self.filter)
        self.pins_chk = QCheckBox("Show pins")
        self.pins_chk.setChecked(bool(getattr(viewer, "pins_visible", True)))
        self.pins_chk.setToolTip("Show or hide the numbered pins on the model (also in the View menu). The notes are kept.")
        self.pins_chk.toggled.connect(lambda on: getattr(viewer, "set_pins_visible", lambda _o: None)(on))
        row.addWidget(self.pins_chk)
        pv = getattr(viewer, "pins_visibility_changed", None)
        if pv is not None and hasattr(pv, "connect"):
            pv.connect(lambda on: self.pins_chk.setChecked(bool(on)) if self.pins_chk.isChecked() != bool(on) else None)
        row.addStretch(1)
        row.addWidget(QLabel("As"))
        self.author = QLineEdit(str(viewer.settings.value("notes_author", "") or notes_mod.default_author()))
        self.author.setMaximumWidth(110)
        self.author.setToolTip("The name shown on your notes and replies")
        self.author.editingFinished.connect(lambda: viewer.settings.setValue("notes_author", self.author.text().strip()))
        row.addWidget(self.author)
        root.addLayout(row)
        self.list = QListWidget()
        self.list.setMinimumHeight(80)
        self.list.setMaximumHeight(150)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.ElideRight)
        self.list.currentItemChanged.connect(self._selected)
        root.addWidget(self.list)
        # the place to type comes straight after the list, with a heading, so it cannot be mistaken for the thread below it
        self.compose_lbl = QLabel("")
        self.compose_lbl.setObjectName("composeLabel")
        root.addWidget(self.compose_lbl)
        self.box = QPlainTextEdit()
        self.box.setObjectName("noteInput")
        self.box.setPlaceholderText("Type your note here\u2026  (Ctrl+Enter adds it)")
        self.box.setMinimumHeight(64)
        self.box.setMaximumHeight(96)
        self.box.setTabChangesFocus(True)
        self.box.setAccessibleName("Note text")
        self.box.setToolTip("Type your note or reply here, then click Add note (or press Ctrl+Enter)")
        root.addWidget(self.box)
        r1 = QHBoxLayout()
        self.add_btn = QPushButton("Add note")
        self.add_btn.setObjectName("noteAdd")
        self.add_btn.clicked.connect(self.add_note)
        self.reply_btn = QPushButton("Reply")
        self.reply_btn.clicked.connect(self.add_reply)
        self.part_btn = QPushButton("About selected part")
        self.part_btn.setCheckable(True)
        self.part_btn.setToolTip("Attach the note to the part selected in the Parts list (clicking the note selects it again)")
        self.part_btn.toggled.connect(lambda on: self.part_btn.setText("\u2713 About selected part" if on else "About selected part"))
        for b in (self.add_btn, self.reply_btn, self.part_btn):
            r1.addWidget(b)
        root.addLayout(r1)
        self.thread_lbl = QLabel("Selected note and replies")
        self.thread_lbl.setStyleSheet("color: #8d99a8; font-size: 11px; margin-top: 4px;")
        root.addWidget(self.thread_lbl)
        self.detail = QTextBrowser()
        self.detail.setObjectName("noteThread")
        self.detail.setMinimumHeight(70)
        self.detail.setMaximumHeight(170)
        root.addWidget(self.detail)
        r2 = QHBoxLayout()
        self.resolve_btn = QPushButton("Resolve")
        self.resolve_btn.clicked.connect(self.toggle_resolved)
        self.edit_btn = QPushButton("Edit\u2026")
        self.edit_btn.clicked.connect(self.edit_note)
        self.del_btn = QPushButton("Delete")
        self.del_btn.clicked.connect(self.delete_note)
        for b in (self.resolve_btn, self.edit_btn, self.del_btn):
            r2.addWidget(b)
        root.addLayout(r2)
        r3 = QHBoxLayout()
        self.pin_btn = QPushButton("Pin on model")
        self.pin_btn.setCheckable(True)
        self.pin_btn.setToolTip("Write a note (or select one), then click this and click the model: the note gets a numbered pin there.\n"
                                "Pins follow their part when parts are exploded. Esc cancels.")
        self.pin_btn.clicked.connect(self._pin_clicked_button)
        self.show_btn = QPushButton("Show in view")
        self.show_btn.setToolTip("Go back to the camera view the pin was placed from")
        self.show_btn.clicked.connect(self.show_pin)
        self.unpin_btn = QPushButton("Remove pin")
        self.unpin_btn.clicked.connect(self.remove_pin)
        for b in (self.pin_btn, self.show_btn, self.unpin_btn):
            r3.addWidget(b)
        root.addLayout(r3)
        r4 = QHBoxLayout()
        self.export_btn = QPushButton("Export report\u2026")
        self.export_btn.setToolTip("Save the notes as an HTML page with a picture of each pin's view, as Markdown text, or as JSON")
        self.export_btn.clicked.connect(self.export_report)
        self.email_btn = QPushButton("E-mail\u2026")
        self.email_btn.setToolTip("Save the HTML report, then open a new e-mail to attach it to")
        self.email_btn.clicked.connect(self.email_report)
        r4.addWidget(self.export_btn)
        r4.addWidget(self.email_btn)
        root.addLayout(r4)
        for sig, fn in (("pin_placed", self._pin_placed), ("pin_clicked", self._pin_clicked_in_view),
                        ("pin_mode_changed", self._pin_mode_changed)):
            s = getattr(viewer, sig, None)
            if s is not None and hasattr(s, "connect"):
                s.connect(fn)
        self.part_lbl = QLabel("")
        self.part_lbl.setWordWrap(True)
        self.part_lbl.setStyleSheet("font-size: 11px;")
        root.addWidget(self.part_lbl)
        pk = getattr(viewer, "part_picked", None)
        if pk is not None and hasattr(pk, "connect"):
            pk.connect(lambda *_: QTimer.singleShot(0, self._part_label))      # after the Parts list has taken the click
        self.where = QLabel("")
        self.where.setWordWrap(True)
        self.where.setStyleSheet("color: gray; font-size: 11px;")
        root.addWidget(self.where)
        root.addStretch(1)                         # spare height stays empty below the buttons instead of stretching the lists
        self.box.installEventFilter(self)
        self.setTabOrder(self.list, self.box)
        self.setTabOrder(self.box, self.add_btn)
        self.setTabOrder(self.add_btn, self.reply_btn)
        self.setTabOrder(self.reply_btn, self.part_btn)
        self._buttons()

    # ----- keyboard: Ctrl+Enter adds
    def eventFilter(self, obj, ev):
        from PySide6.QtCore import QEvent
        if obj is self.box and ev.type() == QEvent.KeyPress and ev.key() in (Qt.Key_Return, Qt.Key_Enter) \
                and ev.modifiers() & Qt.ControlModifier:
            self.add_note() if self.list.currentItem() is None else self.add_reply()
            return True
        return super().eventFilter(obj, ev)

    def showEvent(self, ev):
        super().showEvent(ev)
        self.sync()                                # a model may have been opened while this tab was hidden
        if self.box.isEnabled():
            QTimer.singleShot(0, self.box.setFocus)    # the cursor is already in the box when the tab opens

    # ----- the store follows the open model
    def sync(self):
        """Called when the panel is refreshed (a model was opened, closed or changed)."""
        path = getattr(self.viewer, "path", "") or ""
        if not path or not getattr(self.viewer, "actors", None):
            self.store, self._path = None, ""
        elif path != self._path or self.store is None:
            self.store, self._path = notes_mod.NoteStore(path, self._fallback_dir()), path
        elif self.store is not None:
            self.store.load()                      # pick up changes made by another copy
        self._fill()

    def _current_id(self):
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it is not None else None

    def _fill(self, *_):
        keep = self._current_id()
        self.list.blockSignals(True)
        self.list.clear()
        s = self.store
        if s is None:
            self.head.setText("Open a model to add notes.")
            self.where.setText("")
        else:
            o, r = s.counts()
            self.head.setText(f"<b>{os.path.basename(s.model)}</b><br>{o} open \u00b7 {r} resolved")
            self.where.setText("Notes file: " + os.path.basename(s.path))
            numbers = {nt["id"]: num for num, nt in s.pins("all")}            # the same numbers the pins carry on the model
            for n in s.visible(self.filter.currentData()):
                tick = "\u2713 " if n.get("status") == notes_mod.RESOLVED else ""
                reps = f"  (+{len(n['replies'])})" if n.get("replies") else ""
                part = (n.get("part") or {}).get("name")
                it = QListWidgetItem(f"{tick}{one_line(n['text'])}{reps}")
                it.setData(Qt.UserRole, n["id"])
                num = numbers.get(n["id"])
                it.setIcon(pin_icon(num, n.get("status") == notes_mod.RESOLVED))
                it.setToolTip(f"{n.get('author', '')}  {when(n.get('created'))}" + (f"\nPart: {part}" if part else "")
                              + (f"\nPin {num}" if num else ""))
                self.list.addItem(it)
                if n["id"] == keep:
                    self.list.setCurrentItem(it)
        self.list.blockSignals(False)
        self._push_pins()
        self._selected()

    def _buttons(self):
        have = self.store is not None
        sel = have and self._current_id() is not None
        self.box.setEnabled(have)
        self.compose_lbl.setText("Write a note" if not sel else "Write a new note, or a reply to the selected one")
        self.add_btn.setEnabled(have)
        self.part_btn.setEnabled(have)
        for b in (self.reply_btn, self.resolve_btn, self.edit_btn, self.del_btn):
            b.setEnabled(bool(sel))
        n = self.store.get(self._current_id()) if sel else None
        self.pin_btn.setEnabled(have)
        has_notes = have and bool(self.store.notes)
        self.export_btn.setEnabled(has_notes)
        self.email_btn.setEnabled(has_notes)
        self.show_btn.setEnabled(bool(n and n.get("pin")))
        self.unpin_btn.setEnabled(bool(n and n.get("pin")))
        self.resolve_btn.setText("Reopen" if n and n.get("status") == notes_mod.RESOLVED else "Resolve")

    def _selected(self, *_):
        s, nid = self.store, self._current_id()
        n = s.get(nid) if s is not None and nid else None
        self._part_label()
        empty = ("<p style='color:gray'>No notes yet. Type your note in the box above, then click <b>Add note</b>.</p>"
                 if s is not None and not s.notes else
                 "<p style='color:gray'>Select a note in the list to read it and its replies.</p>")
        self.detail.setHtml(thread_html(n) if n else empty)
        self._buttons()
        part = (n or {}).get("part") if n else None
        if part:
            self._show_part(part)
        sel = getattr(self.viewer, "select_pin", None)
        if sel is not None:
            sel(nid if n and n.get("pin") else "")

    # ----- parts
    def _selected_part(self):
        v = self.viewer
        idx = [i for i in getattr(v, "sel_parts", []) if 0 <= i < len(v.actors)]
        if not idx:
            return None
        a = v.actors[idx[0]]
        return {"name": getattr(a, "_name", "") or f"Part {idx[0] + 1}", "index": idx[0]}

    def _part_label(self):
        p = self._selected_part()
        self.part_lbl.setText(f"Selected part: <b>{p['name']}</b>" if p else
                              "No part selected. Click a part in the 3D view to select it.")

    def _show_part(self, part: dict):
        v = self.viewer
        i = part.get("index")
        names = [getattr(a, "_name", "") or f"Part {k + 1}" for k, a in enumerate(v.actors)]
        if not (isinstance(i, int) and 0 <= i < len(names) and names[i] == part.get("name")):
            i = names.index(part["name"]) if part.get("name") in names else None      # the parts were re-ordered
        if i is not None:
            v.highlight_parts([i])

    # ----- pins
    def _push_pins(self):
        setter = getattr(self.viewer, "set_pins", None)
        if setter is None:
            return
        which = self.filter.currentData()
        items = []
        if self.store is not None:
            items = [(n["id"], num, n["pin"], n.get("status") == notes_mod.RESOLVED) for num, n in self.store.pins(which)]
        setter(items)

    def _pin_clicked_button(self, on):
        if not on:
            self.viewer.set_pin_mode(False)
            return
        if self.store is None or (not self.box.toPlainText().strip() and self._current_id() is None):
            self.pin_btn.setChecked(False)
            self.viewer.message.emit("Write a note first (or select one), then click Pin on model")
            return
        if getattr(self.viewer, "measure_on", False):
            self.pin_btn.setChecked(False)
            self.viewer.message.emit("Turn Measure off first")
            return
        self.viewer.set_pin_mode(True)
        if not getattr(self.viewer, "pin_mode", False):
            self.pin_btn.setChecked(False)

    def _pin_mode_changed(self, on):
        self.pin_btn.setChecked(bool(on))

    def _pin_placed(self, pin: dict):
        """The model was clicked in pin mode: a new note (if one is written) or the selected note gets the pin."""
        if self.store is None:
            return
        text = self.box.toPlainText()
        if text.strip():
            n = self.store.add(text, self._author(), {"name": pin["part"], "index": pin["index"]}, pin)
            self.box.clear()
            self.filter.setCurrentIndex(0)
            self._changed()
            self._select(n["id"])
        else:
            nid = self._current_id()
            if nid is None or not self.store.set_pin(nid, pin):
                return
            self._changed()
            self._select(nid)

    def _select(self, nid):
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.UserRole) == nid:
                self.list.setCurrentRow(i)
                return

    def _pin_clicked_in_view(self, nid: str):
        if self.store is None or self.store.get(nid) is None:
            return
        if self._current_id() != nid:
            n = self.store.get(nid)
            want = "resolved" if n.get("status") == notes_mod.RESOLVED else "open"
            if self.filter.currentData() not in (want, "all"):
                self.filter.setCurrentIndex(1 if want == "resolved" else 0)
            self._select(nid)

    def show_pin(self):
        n = self.store.get(self._current_id()) if self.store is not None and self._current_id() else None
        if n and n.get("pin") and n["pin"].get("camera"):
            self.viewer.go_camera_state(n["pin"]["camera"])

    def remove_pin(self):
        nid = self._current_id()
        if self.store is not None and nid and self.store.set_pin(nid, None):
            self._changed()

    # ----- actions
    def _changed(self):
        if self.store is not None and self.store.error:
            QMessageBox.warning(self, "Notes", self.store.error)
        self._fill()
        sig = getattr(self.viewer, "notes_changed", None)
        if sig is not None:
            sig.emit(self._path)

    def _author(self) -> str:
        return self.author.text().strip() or notes_mod.default_author()

    def add_note(self):
        if self.store is None:
            return
        part = self._selected_part() if self.part_btn.isChecked() else None
        if self.part_btn.isChecked() and part is None and self.box.toPlainText().strip():
            self.viewer.message.emit("No part is selected, so the note was added without one")     # never block adding a note
        if not self.box.toPlainText().strip():
            self.viewer.message.emit("Type your note in the box first")
            self.box.setFocus()
            return
        n = self.store.add(self.box.toPlainText(), self._author(), part)
        if n is None:
            return
        self.box.clear()
        self.box.setFocus()                          # ready for the next one
        self.filter.setCurrentIndex(0)
        self._changed()
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.UserRole) == n["id"]:
                self.list.setCurrentRow(i)

    def add_reply(self):
        nid = self._current_id()
        if self.store is None or nid is None:
            return
        if self.store.reply(nid, self.box.toPlainText(), self._author()) is not None:
            self.box.clear()
            self._changed()

    def toggle_resolved(self):
        nid = self._current_id()
        n = self.store.get(nid) if self.store is not None and nid else None
        if n is None:
            return
        self.store.set_resolved(nid, n.get("status") != notes_mod.RESOLVED, self._author())
        self._changed()

    def edit_note(self):
        nid = self._current_id()
        n = self.store.get(nid) if self.store is not None and nid else None
        if n is None:
            return
        text, ok = QInputDialog.getMultiLineText(self, "Edit note", "Note", n["text"])
        if ok and self.store.edit(nid, text):
            self._changed()

    def delete_note(self):
        nid = self._current_id()
        if self.store is None or nid is None:
            return
        if QMessageBox.question(self, "Delete note", "Delete this note and its replies?") == QMessageBox.Yes:
            self.store.delete(nid)
            self._changed()

    # ----- report and e-mail
    KINDS = [("html", "HTML report with a picture of each pin's view", ".html", "HTML page (*.html)"),
             ("html_text", "HTML report, text only", ".html", "HTML page (*.html)"),
             ("md", "Markdown text (for pasting into a ticket)", ".md", "Markdown (*.md)"),
             ("json", "Notes as JSON (to import into another copy)", ".json", "JSON (*.json)")]

    def build_report(self, kind: str, include_resolved: bool = True):
        """The report as bytes for a kind in KINDS, or None if there is nothing to write."""
        import json
        import notes_report as rep
        s = self.store
        if s is None or not s.notes:
            return None
        name, author = os.path.basename(s.model), self._author()
        if kind == "md":
            return rep.markdown_report(name, s.notes, author, include_resolved).encode("utf-8")
        if kind == "json":
            keep = rep.select_notes(s.notes, include_resolved)
            return json.dumps({"version": notes_mod.VERSION, "model": name, "notes": keep}, indent=1, ensure_ascii=False).encode("utf-8")
        shots, overview = ({}, None)
        if kind == "html":
            snap = getattr(self.viewer, "note_snapshots", None)
            if snap is not None:
                shots, overview = snap(rep.select_notes(s.notes, include_resolved))
        return rep.html_report(name, s.notes, shots, overview, author, include_resolved).encode("utf-8")

    def _ask_export(self, email: bool):
        """Options dialog, then the file dialog. Returns (kind, include_resolved, path) or None."""
        from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout
        dlg = QDialog(self)
        dlg.setWindowTitle("E-mail the notes" if email else "Export notes")
        lay = QFormLayout(dlg)
        kind = QComboBox()
        for k, label, _e, _f in self.KINDS[:1] if email else self.KINDS:
            kind.addItem(label, k)
        lay.addRow("Format", kind)
        chk = QCheckBox("Include resolved notes")
        chk.setChecked(True)
        lay.addRow(chk)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addRow(bb)
        if dlg.exec() != QDialog.Accepted:
            return None
        k = kind.currentData()
        _k, _l, ext, filt = next(x for x in self.KINDS if x[0] == k)
        stem = os.path.splitext(os.path.basename(self.store.model))[0]
        import notes_report as rep
        start = os.path.join(os.path.dirname(self.store.model), f"{rep.safe_stem(stem)}_notes{ext}")
        fn, _ = QFileDialog.getSaveFileName(self, "Save the notes report", start, filt)
        if not fn:
            return None
        if not fn.lower().endswith(ext):
            fn += ext
        return k, chk.isChecked(), fn

    def _write_report(self, kind: str, include_resolved: bool, path: str) -> bool:
        from PySide6.QtWidgets import QApplication
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            data = self.build_report(kind, include_resolved)
            if data is None:
                return False
            with open(path, "wb") as fh:
                fh.write(data)
            return True
        except OSError as e:
            QMessageBox.warning(self, "Notes report", f"Could not save the report.\n\n{e}")
            return False
        finally:
            QApplication.restoreOverrideCursor()

    def export_report(self):
        ask = self._ask_export(False)
        if ask and self._write_report(*ask):
            self.viewer.message.emit(f"Saved {ask[2]}")

    def email_report(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        import notes_report as rep
        ask = self._ask_export(True)
        if not ask or not self._write_report(*ask):
            return
        o, r = self.store.counts()
        name = os.path.basename(self.store.model)
        body = (f"Review notes for {name}: {o} open, {r} resolved.\n\n"
                f"The report is saved as {os.path.basename(ask[2])}. Please attach it to this message.\n")
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(ask[2])))        # the folder, so the file can be dragged in
        QDesktopServices.openUrl(QUrl(rep.mailto_url(f"Review notes: {name}", body)))
        self.viewer.message.emit(f"Saved {ask[2]}; attach it to the e-mail that opened")
