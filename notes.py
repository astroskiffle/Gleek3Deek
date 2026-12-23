"""Gleek3Deek notes: review comments kept in a small JSON file beside the model.

`robot.glb` keeps its notes in `robot.glb.g3dnotes.json`. Nothing is ever written into the model file. The file is plain
text (easy to back up, e-mail or edit), is saved safely (temporary file, then rename, one .bak copy), and moves with the
model when you zip a folder. If the model's folder cannot be written to, the notes go to a folder of your choice instead.

A note has an id, text, author, times, a status (open or resolved), a thread of replies and, optionally, the part it is
about. Two people can add notes to copies of the same file: saving merges by note id rather than overwriting.
No Qt here: this module is pure Python so it can be tested without a window."""
from __future__ import annotations

import getpass
import hashlib
import json
import os
import shutil
import tempfile
import time
import uuid

from library import file_signature

SUFFIX = ".g3dnotes.json"
VERSION = 1
MAX_TEXT = 20000
OPEN, RESOLVED = "open", "resolved"


def sidecar_path(model: str) -> str:
    return os.path.abspath(model) + SUFFIX


def fallback_path(model: str, fallback_dir: str) -> str:
    """Where the notes of a model in a read-only folder are kept: one file per model path."""
    h = hashlib.sha1(os.path.normcase(os.path.abspath(model)).encode("utf-8", "replace")).hexdigest()[:16]
    return os.path.join(fallback_dir, f"{os.path.basename(model)}.{h}{SUFFIX}")


def default_author() -> str:
    try:
        return getpass.getuser() or "me"
    except Exception:
        return "me"


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


def _clean(text) -> str:
    return str(text or "").replace("\r\n", "\n").strip()[:MAX_TEXT]


def read_file(path: str):
    """The notes list in a file, or None if there is no usable file."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    notes = data.get("notes") if isinstance(data, dict) else None
    if not isinstance(notes, list):
        return None
    return [n for n in notes if isinstance(n, dict) and n.get("id")]


def summary(model: str, fallback_dir: str = ""):
    """(open, resolved) counts for the gallery badge, or None when the model has no notes. Costs one stat when it has none."""
    for p in (sidecar_path(model), fallback_path(model, fallback_dir) if fallback_dir else ""):
        if p and os.path.isfile(p):
            notes = read_file(p)
            if notes:
                o = sum(1 for n in notes if n.get("status") != RESOLVED)
                return o, len(notes) - o
    return None


def summaries(models: list, fallback_dir: str = "") -> dict:
    """summary() of many models at once: {model: (open, resolved)} for the ones with notes. A folder with many of them is looked
    through once, instead of asking the disk about every model."""
    def note_files(folder: str):
        try:
            with os.scandir(folder) as scan:
                return {n for n in (os.path.normcase(e.name) for e in scan) if n.endswith(SUFFIX)}
        except OSError:
            return None                                          # cannot be listed: ask for each file

    spare = note_files(fallback_dir) if fallback_dir and os.path.isdir(fallback_dir) else set()
    groups: dict = {}
    for m in models:
        groups.setdefault(os.path.dirname(m), []).append(m)
    out = {}
    for folder, group in groups.items():
        beside = note_files(folder) if len(group) > 16 else None
        for m in group:
            if beside is not None and spare is not None and os.path.normcase(os.path.basename(m) + SUFFIX) not in beside \
                    and not (spare and os.path.normcase(os.path.basename(fallback_path(m, fallback_dir))) in spare):
                continue
            s = summary(m, fallback_dir)
            if s is not None:
                out[m] = s
    return out


def move_sidecar(old_model: str, new_model: str, fallback_dir: str = "") -> bool:
    """A model was renamed or moved inside the app: its notes file follows it. Never overwrites anything."""
    done = False
    pairs = [(sidecar_path(old_model), sidecar_path(new_model))]
    if fallback_dir:
        pairs.append((fallback_path(old_model, fallback_dir), fallback_path(new_model, fallback_dir)))
    for a, b in pairs:
        if os.path.normcase(a) == os.path.normcase(b) or not os.path.isfile(a) or os.path.exists(b):
            continue
        try:
            os.replace(a, b)
            done = True
        except OSError:
            pass
    return done


class NoteStore:
    """The notes of one model."""

    def __init__(self, model: str, fallback_dir: str = ""):
        self.model = os.path.abspath(model)
        self.fallback_dir = fallback_dir
        self.notes: list = []
        self.error = ""
        self._base_ids: set = set()                  # ids that were on disk when we last read it
        self._sig = None
        self.load()

    # ----- where the file is
    @property
    def path(self) -> str:
        """The file in use: the one beside the model, else the fallback copy if that is where the notes are."""
        side = sidecar_path(self.model)
        if self.fallback_dir and not os.path.exists(side):
            fb = fallback_path(self.model, self.fallback_dir)
            if os.path.exists(fb) or not self._folder_writable():
                return fb
        return side

    def _folder_writable(self) -> bool:
        return os.access(os.path.dirname(self.model) or ".", os.W_OK)

    # ----- reading and writing
    def load(self):
        p = self.path
        self._sig = file_signature(p)                # before reading: a save that lands in between is then seen as a change
        notes = read_file(p) if os.path.isfile(p) else None
        if notes is None:
            self._sig = None                         # locked just now, or damaged: save() looks again before it writes
        self.notes = notes or []
        self._base_ids = {n["id"] for n in self.notes}

    def _merge_disk(self):
        """Someone else (or another copy of the app) saved since we read: keep their new notes and newer edits. Raises OSError when
        the file is there but cannot be opened: writing then would lose what is in it."""
        p = self.path
        if file_signature(p) == self._sig:
            return
        disk = read_file(p)
        if disk is None:
            if os.path.isfile(p):
                with open(p, "rb"):                  # damaged files open (save() keeps a copy of them); locked ones do not
                    pass
            disk = []
        mine = {n["id"]: n for n in self.notes}
        for d in disk:
            m = mine.get(d["id"])
            if m is None:
                if d["id"] not in self._base_ids:            # added elsewhere (not deleted by us)
                    self.notes.append(d)
            else:
                replies = list(m.get("replies", []))
                if str(d.get("edited", "")) > str(m.get("edited", "")):
                    m.update(d)
                have = {r.get("id") for r in replies}
                for r in d.get("replies", []):
                    if r.get("id") not in have:
                        replies.append(r)
                m["replies"] = sorted(replies, key=lambda r: str(r.get("created", "")))

    def save(self) -> bool:
        """Write the notes (an empty list removes the file). True on success; the reason is in `.error` otherwise."""
        self.error = ""
        try:
            self._merge_disk()
        except OSError as e:
            self.error = f"Could not save the notes: {e}"
            return False
        p = self.path
        try:
            if not self.notes:
                if os.path.isfile(p):
                    os.remove(p)
                self._base_ids, self._sig = set(), None
                return True
            os.makedirs(os.path.dirname(p), exist_ok=True)
            data = {"version": VERSION, "model": os.path.basename(self.model), "notes": self.notes}
            fd, tmp = tempfile.mkstemp(prefix=".g3dnotes-", suffix=".tmp", dir=os.path.dirname(p))
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(data, fh, indent=1, ensure_ascii=False)
                if os.path.isfile(p):
                    keep = p + ".bak"
                    if read_file(p) is None:                # damaged: the ordinary .bak is replaced by the next save, this copy is not
                        keep = f"{p}.damaged-{time.strftime('%Y%m%d-%H%M%S')}"
                    for dst in {keep, p + ".bak"}:
                        try:
                            shutil.copyfile(p, dst)
                        except OSError:
                            pass
                os.replace(tmp, p)
            except BaseException:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                raise
        except OSError as e:
            if self.fallback_dir and p == sidecar_path(self.model):
                fb = fallback_path(self.model, self.fallback_dir)       # the folder is read-only: keep them elsewhere
                try:
                    os.makedirs(self.fallback_dir, exist_ok=True)
                    with open(fb, "w", encoding="utf-8") as fh:
                        json.dump({"version": VERSION, "model": os.path.basename(self.model), "notes": self.notes},
                                  fh, indent=1, ensure_ascii=False)
                    self._base_ids = {n["id"] for n in self.notes}
                    self._sig = file_signature(fb)
                    return True
                except OSError as e2:
                    e = e2
            self.error = f"Could not save the notes: {e}"
            return False
        self._base_ids = {n["id"] for n in self.notes}
        self._sig = file_signature(p)
        return True

    # ----- reading the data
    def get(self, nid: str):
        return next((n for n in self.notes if n["id"] == nid), None)

    def counts(self) -> tuple:
        o = sum(1 for n in self.notes if n.get("status") != RESOLVED)
        return o, len(self.notes) - o

    def visible(self, which: str = "open") -> list:
        """Notes to list: 'open', 'resolved' or 'all', oldest first."""
        out = [n for n in self.notes if which == "all" or (n.get("status") == RESOLVED) == (which == "resolved")]
        return sorted(out, key=lambda n: str(n.get("created", "")))

    # ----- changing the data (every change is saved at once)
    def add(self, text: str, author: str = "", part=None, pin=None):
        text = _clean(text)
        if not text:
            return None
        now = _now()
        n = {"id": _new_id(), "text": text, "author": author or default_author(), "created": now, "edited": now,
             "status": OPEN, "replies": [], "part": dict(part) if part else None}
        if pin:
            n["pin"] = dict(pin)
        self.notes.append(n)
        self.save()
        return n

    def reply(self, nid: str, text: str, author: str = ""):
        n, text = self.get(nid), _clean(text)
        if n is None or not text:
            return None
        r = {"id": _new_id(), "text": text, "author": author or default_author(), "created": _now()}
        n.setdefault("replies", []).append(r)
        n["edited"] = _now()
        self.save()
        return r

    def set_resolved(self, nid: str, resolved: bool, author: str = "") -> bool:
        n = self.get(nid)
        if n is None:
            return False
        n["status"] = RESOLVED if resolved else OPEN
        n["edited"] = _now()
        if resolved:
            n["resolved_by"], n["resolved_at"] = author or default_author(), _now()
        else:
            n.pop("resolved_by", None)
            n.pop("resolved_at", None)
        self.save()
        return True

    def set_pin(self, nid: str, pin) -> bool:
        """Attach a pin (see viewer_pins) to a note, replacing its old one; pin=None removes it."""
        n = self.get(nid)
        if n is None:
            return False
        if pin:
            n["pin"] = dict(pin)
        else:
            n.pop("pin", None)
        n["edited"] = _now()
        self.save()
        return True

    def pins(self, which: str = "all") -> list:
        """[(number, note)] for the notes that have a pin. The number is the pin's place among all pinned notes by
        creation time, so it does not change when the filter does."""
        pinned = sorted((n for n in self.notes if n.get("pin")), key=lambda n: str(n.get("created", "")))          # stable: same-second notes keep their order
        out = [(i + 1, n) for i, n in enumerate(pinned)]
        if which == "all":
            return out
        return [(i, n) for i, n in out if (n.get("status") == RESOLVED) == (which == "resolved")]

    def edit(self, nid: str, text: str) -> bool:
        n, text = self.get(nid), _clean(text)
        if n is None or not text:
            return False
        n["text"], n["edited"] = text, _now()
        self.save()
        return True

    def delete(self, nid: str) -> bool:
        n = self.get(nid)
        if n is None:
            return False
        self.notes.remove(n)
        self.save()
        return True
