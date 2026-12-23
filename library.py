"""Gleek3Deek library: tags, colour labels and star ratings kept in one small JSON file next to the program.

Nothing is ever written into a model file. The file is plain text (easy to back up or edit), is saved safely
(temporary file, then rename, with one .bak copy) and records, for every tagged file, its path (relative to the
library file where possible) and a cheap fingerprint so a file renamed outside the app can be found again.
No Qt here: this module is pure Python so it can be tested without a window."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
import uuid

LIB_NAME = "gleek3deek-library.json"
RATING_MAX = 5
MAX_TAGS = 32
MAX_TAG_LEN = 40
MAX_FAVOURITES = 20
MAX_RECENT = 10
RELINK_LIMIT = 300                                   # most files fingerprinted in one folder view

# (key, label, colour)
COLORS = [("red", "Red", "#e5534b"), ("orange", "Orange", "#e8903a"), ("yellow", "Yellow", "#d9b93a"),
          ("green", "Green", "#4caf6a"), ("blue", "Blue", "#4a8fe0"), ("purple", "Purple", "#9a6ad8"),
          ("gray", "Gray", "#8a929c")]
COLOR_KEYS = [c[0] for c in COLORS]


def _nk(key: str) -> str:
    """Comparison form of a key: case-insensitive where the file system is."""
    return key.lower() if os.name == "nt" else key


def clean_tag(t) -> str:
    t = re.sub(r"\s+", " ", str(t).replace(",", " ")).strip().lstrip("#").strip()
    return t[:MAX_TAG_LEN]


def clean_tags(tags) -> list:
    out, seen = [], set()
    for t in tags or []:
        t = clean_tag(t)
        if t and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out[:MAX_TAGS]


def split_tags(text: str) -> list:
    return clean_tags(text.split(","))


def normalise_color(c) -> str:
    c = str(c or "").strip().lower()
    c = "gray" if c == "grey" else c
    return c if c in COLOR_KEYS else ""


def fingerprint(path: str) -> str:
    """Size plus a hash of the first and last 64 KB: cheap, and survives renames and moves."""
    try:
        size = os.path.getsize(path)
        h = hashlib.sha1()
        with open(path, "rb") as f:
            h.update(f.read(65536))
            if size > 131072:
                f.seek(size - 65536)
                h.update(f.read(65536))
        return f"{size}:{h.hexdigest()[:16]}"
    except OSError:
        return ""


def file_signature(path: str):
    """What tells one saved version of a file from the next: modified time, size and file id; None when there is no file. The time
    alone is not enough: two saves within one tick of the file system's clock share it, and the second would go unnoticed. (Every
    store that uses this saves by replacing the file, so each version has an id of its own.)"""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size, st.st_ino


def resolve_library_path(base_dir: str, fallback_dir: str, override: str = "") -> str:
    """Where the library lives: the override if one is set, else next to the program when that folder is
    writable (or already holds a library), else the user's application-data folder."""
    if override:
        return override
    here = os.path.join(base_dir, LIB_NAME)
    if os.path.isfile(here) or os.access(base_dir, os.W_OK):
        return here
    return os.path.join(fallback_dir, LIB_NAME)


def push_recent(items, path: str, limit: int = MAX_RECENT) -> list:
    """A recent-items list (folders, or model files) after opening `path`: newest first, no duplicates, at most
    `limit` entries."""
    path = os.path.normpath(path)
    same = os.path.normcase(path)
    out = [path] + [p for p in items if os.path.normcase(os.path.normpath(p)) != same]
    return out[:limit]


# ----- searching -----------------------------------------------------------------------------
_TERM = re.compile(r'(-?)(tag|color|colour|rating):("[^"]*"|\S+)|(#)("[^"]*"|\S+)|"([^"]*)"|(\S+)', re.I)
_RATING = re.compile(r"^(>=|<=|>|<|=)?\s*(\d)(\+)?$")


def meta_matches(meta: dict | None, kind: str, value=None) -> bool:
    """Does a file's metadata (tags, colour, rating) fit a 'select all with ...' choice?
    kind: 'color' (value = a colour key, or '' for no colour), 'rating_min' (value = stars), 'unrated', 'tag'
    (value = tag), 'untagged' (no value)."""
    m = meta or {"tags": [], "color": "", "rating": 0}
    if kind == "color":
        return (m.get("color") or "") == (value or "")
    if kind == "rating_min":
        return int(m.get("rating") or 0) >= int(value or 0) and int(m.get("rating") or 0) > 0
    if kind == "unrated":
        return int(m.get("rating") or 0) == 0
    if kind == "untagged":
        return len(m.get("tags") or []) == 0
    if kind == "tag":
        want = clean_tag(value).lower()
        return any(str(t).lower() == want for t in m.get("tags") or [])
    return False


def parse_query(text: str) -> dict:
    """'rock tag:"hard surface" -tag:old color:red rating:>=3 tag:none' -> a dict of terms. Unknown pieces are words
    (matched against the file name). 'tag:none'/'tag:no' (not negated) means "no tags at all", the same way
    'color:none'/'color:no' already means "no colour" - it is a special value, not a literal tag named "none"."""
    q = {"words": [], "tags": [], "not_tags": [], "colors": [], "rating": None, "untagged": False}
    for m in _TERM.finditer(text or ""):
        neg, kind, val, hash_, hval, quoted, word = m.groups()
        if kind:
            kind, val = kind.lower(), val.strip('"').strip()
            if kind == "tag":
                if not neg and val.lower() in ("none", "no"):
                    q["untagged"] = True
                else:
                    (q["not_tags"] if neg else q["tags"]).append(val.lower())
            elif kind in ("color", "colour"):
                c = normalise_color(val)
                if c or val.lower() in ("none", "no"):
                    q["colors"].append(c)
            else:
                r = _RATING.match(val)
                if r:
                    op = r.group(1) or (">=" if r.group(3) else "=")
                    q["rating"] = (op, int(r.group(2)))
        elif hash_:
            q["tags"].append(hval.strip('"').strip().lower())
        elif quoted is not None:
            if quoted.strip():
                q["words"].append(quoted.strip().lower())
        elif word:
            q["words"].append(word.lower())
    return q


def query_is_empty(q: dict) -> bool:
    return not (q["words"] or q["tags"] or q["not_tags"] or q["colors"] or q["rating"] or q["untagged"])


def query_uses_metadata(q: dict) -> bool:
    return bool(q["tags"] or q["not_tags"] or q["colors"] or q["rating"] or q["untagged"])


def _cmp(op: str, a: int, b: int) -> bool:
    return {">=": a >= b, "<=": a <= b, ">": a > b, "<": a < b, "=": a == b}[op]


def matches(q: dict, name: str, meta: dict | None) -> bool:
    """Does a file called `name` with metadata `meta` (None = none) satisfy the parsed query?"""
    meta = meta or {}
    low = name.lower()
    tags = [t.lower() for t in meta.get("tags", [])]
    for w in q["words"]:
        if w not in low and not any(w in t for t in tags):
            return False
    for t in q["tags"]:
        if t not in tags:
            return False
    for t in q["not_tags"]:
        if t in tags:
            return False
    if q["untagged"] and tags:
        return False
    if q["colors"] and (meta.get("color", "") or "") not in q["colors"]:
        return False
    if q["rating"] is not None and not _cmp(q["rating"][0], int(meta.get("rating", 0) or 0), q["rating"][1]):
        return False
    return True


# ----- the store ------------------------------------------------------------------------------
class Library:
    damaged: str = ""                                # where a damaged library file was put when it was opened: see best_backup
    _known: tuple = ("", {})                         # (root, path -> comparison key): see _lookup

    def __init__(self, path: str):
        self.path = path
        self.root = os.path.dirname(os.path.abspath(path))
        self.files: dict = {}                        # comparison key -> {"p": key, "tags", "color", "rating", "fp"}
        self.smart: dict = {}                        # name -> query text
        self.favourites: list = []                   # folder keys, in the order they were added
        self._fav_dirty = False
        self.error = ""                              # last problem, for the status bar ("" = none)
        self.notice = ""                             # one-time message (e.g. a damaged file was set aside)
        self._mtime = None
        self._dirty: set = set()
        self._dirty_smart: set = set()
        self.load()

    # ----- paths
    def _lookup(self, path: str) -> str:
        """The comparison key of a file, remembered: the gallery asks for every file it shows, at every letter typed in the search box."""
        if self._known[0] != self.root or len(self._known[1]) > 50000:
            self._known = (self.root, {})
        known = self._known[1]
        k = known.get(path)
        if k is None:
            k = _nk(self.key(path))
            if os.path.isabs(path):
                known[path] = k
        return k

    def key(self, path: str) -> str:
        p = os.path.abspath(path)
        try:
            k = os.path.relpath(p, self.root)
        except ValueError:                           # another drive: keep the full path
            k = p
        return k.replace("\\", "/")

    def abspath(self, key: str) -> str:
        return os.path.normpath(key if os.path.isabs(key) else os.path.join(self.root, key))

    # ----- reading and writing the file
    @staticmethod
    def _read(path: str):
        with open(path, "r", encoding="utf-8") as f:
            d = json.load(f)
        if not isinstance(d, dict) or d.get("gleek3deek_library") != 1:
            raise ValueError("not a Gleek3Deek library")
        files, smart, favs = {}, {}, []
        for name, kind in (("files", dict), ("smart_folders", dict), ("favourite_folders", list)):
            if d.get(name) and not isinstance(d[name], kind):
                raise ValueError(f"'{name}' is not in the expected form")
        for p in (d.get("favourite_folders") or []):
            if isinstance(p, str) and p.strip() and p not in favs:
                favs.append(p)
        for p, e in (d.get("files") or {}).items():
            if not isinstance(e, dict):
                continue
            try:                                     # one odd value in a hand-edited file must not cost the whole library
                rating = max(0, min(RATING_MAX, int(e.get("rating", 0) or 0)))
            except (TypeError, ValueError, OverflowError):
                rating = 0
            tags = e.get("tags")
            ent = {"p": str(p), "tags": clean_tags(tags if isinstance(tags, (list, tuple)) else [tags] if isinstance(tags, str) else []),
                   "color": normalise_color(e.get("color")), "rating": rating, "fp": str(e.get("fp") or "")}
            if ent["tags"] or ent["color"] or ent["rating"]:
                files[_nk(ent["p"])] = ent
        for n, qtext in (d.get("smart_folders") or {}).items():
            if isinstance(qtext, str) and str(n).strip():
                smart[str(n).strip()[:60]] = qtext
        return files, smart, favs[:MAX_FAVOURITES]

    @classmethod
    def open_existing(cls, path: str):
        """The library at `path` for a program that is not the app (the MCP server): an existing, readable file only. Unlike the
        constructor it never sets a damaged file aside and never creates one. Returns None when the file cannot be read."""
        self = cls.__new__(cls)
        self.path = path
        self.root = os.path.dirname(os.path.abspath(path))
        self._fav_dirty = False
        self.error = ""
        self.notice = ""
        self._dirty, self._dirty_smart = set(), set()
        try:
            self._mtime = file_signature(path)
            self.files, self.smart, self.favourites = cls._read(path)
        except (OSError, ValueError, TypeError):
            return None
        return self

    def load(self):
        self.files, self.smart, self.favourites, self.error, self.damaged = {}, {}, [], "", ""
        self._dirty, self._dirty_smart, self._fav_dirty = set(), set(), False
        if not os.path.isfile(self.path):
            self._mtime = None
            return
        try:
            self._mtime = file_signature(self.path)      # before reading: a save that lands in between is then seen as a change
            self.files, self.smart, self.favourites = self._read(self.path)
        except OSError as e:                         # locked or unreachable just now, not damaged: leave it alone, save() reads it again
            self.error = f"The library file could not be read: {e}"
            self._mtime = None
        except (ValueError, TypeError) as e:
            self.damaged = self._set_aside(e)
            self._mtime = None
            if self.damaged and os.path.isfile(self.path + ".bak"):      # a few saves from now the .bak is a copy of the new, empty library
                try:
                    shutil.copy2(self.path + ".bak", self.damaged + ".bak")
                except OSError:
                    pass

    def best_backup(self):
        """The newest readable copy of this library that has something in it: {"path", "saved" (a time), "files", "favourites"}, or None.
        Looks at the .bak beside it and at the copies made before a clean-up."""
        folder = os.path.join(self.root, "library-backups")
        try:
            older = [os.path.join(folder, n) for n in os.listdir(folder) if n.lower().endswith(".json")]
        except OSError:
            older = []
        best = None
        for p in [self.path + ".bak", *older]:
            try:
                saved = os.stat(p).st_mtime
                files, smart, favs = self._read(p)
            except (OSError, ValueError, TypeError):
                continue
            if (files or smart or favs) and (best is None or saved > best["saved"]):
                best = {"path": p, "saved": saved, "files": len(files), "favourites": len(favs)}
        return best

    def restore(self, backup: str) -> bool:
        """Take over what is in a copy of the library and save it. Anything labelled since wins over the copy; the copy stays as it is."""
        try:
            files, smart, favs = self._read(backup)
        except (OSError, ValueError, TypeError) as e:
            self.error = f"That copy could not be read: {e}"
            return False
        self.files, self.smart = {**files, **self.files}, {**smart, **self.smart}
        self.favourites = (self.favourites + [f for f in favs if f not in self.favourites])[:MAX_FAVOURITES]
        self._dirty, self._dirty_smart, self._fav_dirty = set(self.files), set(self.smart), True
        return self.save()

    def _set_aside(self, why) -> str:
        """Keep a damaged library file under another name: never overwrite a file we could not read."""
        bad = f"{self.path}.damaged-{time.strftime('%Y%m%d-%H%M%S')}"
        try:
            os.replace(self.path, bad)
            self.notice = f"The library file could not be read ({why}); it was kept as {os.path.basename(bad)}."
            return bad
        except OSError:
            self.error = f"The library file could not be read: {why}"
            return ""

    def _merge_disk(self):
        """Another copy of the app saved since we loaded: take its changes, then lay ours over them. Raises OSError when the file is
        there but cannot be read just now: writing then would throw the other copy's changes away."""
        try:
            files, smart, favs = self._read(self.path)
        except (ValueError, TypeError) as e:         # damaged since we read it: keep it, and save what we have
            self._set_aside(e)
            return
        for nk in self._dirty:
            if nk in self.files:
                files[nk] = self.files[nk]
            else:
                files.pop(nk, None)
        for n in self._dirty_smart:
            if n in self.smart:
                smart[n] = self.smart[n]
            else:
                smart.pop(n, None)
        self.files, self.smart = files, smart
        if not self._fav_dirty:
            self.favourites = favs

    def save(self) -> bool:
        tmp = ""
        try:
            if os.path.isfile(self.path) and file_signature(self.path) != self._mtime:
                self._merge_disk()
            d = {"gleek3deek_library": 1,
                 "files": {e["p"]: {k: v for k, v in (("tags", e["tags"]), ("color", e["color"]),
                                                     ("rating", e["rating"]), ("fp", e["fp"])) if v}
                           for e in sorted(self.files.values(), key=lambda e: e["p"].lower())},
                 "smart_folders": dict(sorted(self.smart.items(), key=lambda kv: kv[0].lower())),
                 "favourite_folders": list(self.favourites)}
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            tmp = f"{self.path}.{uuid.uuid4().hex[:8]}.tmp"      # a name of its own: the app and the MCP server may save at the same moment
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(d, f, indent=1, ensure_ascii=False)
            if os.path.isfile(self.path):
                try:
                    shutil.copy2(self.path, self.path + ".bak")
                except OSError:
                    pass
            os.replace(tmp, self.path)
            tmp = ""
            self._mtime = file_signature(self.path)
            self._dirty, self._dirty_smart, self._fav_dirty = set(), set(), False
            self.error = ""
            return True
        except OSError as e:
            self.error = f"The library could not be saved: {e}"
            return False
        finally:
            if tmp:
                try:
                    os.remove(tmp)
                except OSError:
                    pass

    def move_to(self, new_path: str) -> bool:
        """Use another library file: an existing one is opened, otherwise the current data is copied there."""
        old = (self.path, self.root, self.files, self.smart)
        self.path = new_path
        self.root = os.path.dirname(os.path.abspath(new_path))
        if os.path.isfile(new_path):
            self.load()
            return not self.error
        # relative keys must follow the new root
        absolute = {self.abspath_from(old[1], e["p"]): e for e in old[2].values()}
        favs = [self.abspath_from(old[1], k) for k in self.favourites]
        self.files, self.smart = {}, dict(old[3])
        self.favourites = [self.key(p) for p in favs]
        for ap, e in absolute.items():
            k = self.key(ap)
            self.files[_nk(k)] = {**e, "p": k}
        self._mtime = None
        return self.save()

    @staticmethod
    def abspath_from(root: str, key: str) -> str:
        return os.path.normpath(key if os.path.isabs(key) else os.path.join(root, key))

    # ----- reading metadata
    def get(self, path: str) -> dict:
        e = self.files.get(self._lookup(path))
        return {"tags": list(e["tags"]), "color": e["color"], "rating": e["rating"]} if e else \
            {"tags": [], "color": "", "rating": 0}

    def has_any(self) -> bool:
        return bool(self.files)

    def all_tags(self) -> list:
        """[(tag, number of files)] most used first."""
        n: dict = {}
        for e in self.files.values():
            for t in e["tags"]:
                n.setdefault(t.lower(), [t, 0])[1] += 1
        return sorted(((v[0], v[1]) for v in n.values()), key=lambda x: (-x[1], x[0].lower()))

    # ----- changing metadata (every change is saved at once)
    def _edit(self, paths, fn, save: bool = True) -> bool:
        changed = False
        for path in paths:
            nk = _nk(self.key(path))
            e = self.files.get(nk) or {"p": self.key(path), "tags": [], "color": "", "rating": 0, "fp": ""}
            before = (list(e["tags"]), e["color"], e["rating"])
            fn(e)
            e["tags"] = clean_tags(e["tags"])
            e["color"] = normalise_color(e["color"])
            e["rating"] = max(0, min(RATING_MAX, int(e["rating"])))
            if (e["tags"], e["color"], e["rating"]) == before:
                continue
            changed = True
            self._dirty.add(nk)
            if e["tags"] or e["color"] or e["rating"]:
                e["fp"] = e["fp"] or fingerprint(path)
                self.files[nk] = e
            else:
                self.files.pop(nk, None)
        if changed and save:
            self.save()
        return changed

    def set_labels(self, path: str, rating=None, color=None, tags=None) -> bool:
        """Set any of rating, colour and tags (None = leave) on one file. Not saved: call save() once after a batch."""
        def fn(e):
            if rating is not None:
                e["rating"] = rating
            if color is not None:
                e["color"] = color
            if tags is not None:
                e["tags"] = list(tags)
        return self._edit([path], fn, save=False)

    def reattach(self, old: str, new: str) -> bool:
        """The labels of the file that used to be at `old` now belong to the file at `new` (it was moved or renamed outside the
        app). Not saved: call save() once after a batch. False when there is nothing at `old` or `new` already has an entry."""
        ok, nk = _nk(self.key(old)), _nk(self.key(new))
        if ok not in self.files or nk in self.files:
            return False
        e = self.files.pop(ok)
        e["p"] = self.key(new)
        self.files[nk] = e
        self._dirty.update((ok, nk))
        return True

    def set_rating(self, paths, rating: int):
        return self._edit(paths, lambda e: e.__setitem__("rating", rating))

    def set_color(self, paths, color: str):
        return self._edit(paths, lambda e: e.__setitem__("color", color))

    def set_tags(self, path: str, tags):
        return self._edit([path], lambda e: e.__setitem__("tags", list(tags)))

    def change_tags(self, paths, removed, added):
        """Remove the tags in `removed` and add those in `added` for every file (others are kept)."""
        rm = {t.lower() for t in removed}
        return self._edit(paths, lambda e: e.__setitem__(
            "tags", [t for t in e["tags"] if t.lower() not in rm] + list(added)))

    def remove(self, path: str):
        nk = _nk(self.key(path))
        if nk in self.files:
            del self.files[nk]
            self._dirty.add(nk)
            self.save()

    def drop(self, path: str) -> bool:
        """Forget the labels of one file without saving (call save() once after a batch). False when there were none."""
        nk = _nk(self.key(path))
        if nk not in self.files:
            return False
        del self.files[nk]
        self._dirty.add(nk)
        return True

    def rename(self, old: str, new: str):
        """A file was renamed or moved inside the app: its data follows it."""
        ok = _nk(self.key(old))
        e = self.files.pop(ok, None)
        if e is None:
            return
        e["p"] = self.key(new)
        self.files[_nk(e["p"])] = e
        self._dirty.update((ok, _nk(e["p"])))
        self.save()

    def rename_folder(self, old: str, new: str) -> int:
        """A folder was renamed inside the app: the data of the files in it, and its favourites, follow it.
        Returns how many file entries were moved."""
        old = os.path.normpath(old)
        base = os.path.normcase(old)

        def moved(ap: str):
            n = os.path.normcase(ap)
            if n == base:
                return os.path.normpath(new)
            if n.startswith(base + os.sep):
                return os.path.join(new, ap[len(old):].lstrip("\\/"))
            return None
        count = 0
        for nk, e in list(self.files.items()):
            target = moved(self.abspath(e["p"]))
            if target is None:
                continue
            del self.files[nk]
            e["p"] = self.key(target)
            self.files[_nk(e["p"])] = e
            self._dirty.update((nk, _nk(e["p"])))
            count += 1
        favs = []
        for k in self.favourites:
            target = moved(self.abspath(k))
            favs.append(self.key(target) if target is not None else k)
            if target is not None:
                self._fav_dirty = True
        self.favourites = favs
        if count or self._fav_dirty:
            self.save()
        return count

    def relink(self, folder: str, files) -> int:
        """Files of `folder` that were renamed outside the app: match them by fingerprint to entries whose file is
        gone. Cheap when nothing is missing (the usual case). Returns how many entries were re-attached."""
        fkey = os.path.normcase(os.path.abspath(folder))
        orphans = {}
        for nk, e in self.files.items():
            ap = self.abspath(e["p"])
            if e["fp"] and os.path.normcase(os.path.dirname(ap)) == fkey and not os.path.exists(ap):
                orphans.setdefault(e["fp"], []).append(nk)
        if not orphans:
            return 0
        done = 0
        for path in list(files)[:RELINK_LIMIT * 4]:
            if _nk(self.key(path)) in self.files:
                continue
            fp = fingerprint(path)
            cand = orphans.get(fp)
            if cand:
                old = cand.pop()
                e = self.files.pop(old)
                e["p"] = self.key(path)
                self.files[_nk(e["p"])] = e
                self._dirty.update((old, _nk(e["p"])))
                done += 1
        if done:
            self.save()
        return done

    # ----- favourite folders (shortcuts only: the folders themselves are never touched)
    def fav_paths(self) -> list:
        return [self.abspath(k) for k in self.favourites]

    def is_fav(self, folder: str) -> bool:
        k = _nk(self.key(folder))
        return any(_nk(f) == k for f in self.favourites)

    def add_fav(self, folder: str) -> str:
        """'added', 'exists' or 'full'."""
        if self.is_fav(folder):
            return "exists"
        if len(self.favourites) >= MAX_FAVOURITES:
            return "full"
        self.favourites.append(self.key(folder))
        self._fav_dirty = True
        self.save()
        return "added"

    def remove_fav(self, folder: str) -> bool:
        k = _nk(self.key(folder))
        keep = [f for f in self.favourites if _nk(f) != k]
        if len(keep) == len(self.favourites):
            return False
        self.favourites = keep
        self._fav_dirty = True
        self.save()
        return True

    # ----- smart folders (saved searches over the whole library)
    def save_smart(self, name: str, query: str):
        name = re.sub(r"\s+", " ", name).strip()[:60]
        if not name:
            return False
        self.smart[name] = query.strip()
        self._dirty_smart.add(name)
        return self.save()

    def delete_smart(self, name: str):
        if name in self.smart:
            del self.smart[name]
            self._dirty_smart.add(name)
            self.save()

    def find(self, query: str, exists=os.path.isfile) -> list:
        """Absolute paths of every library file that matches the query (files that no longer exist are skipped)."""
        q = parse_query(query)
        out = []
        for e in self.files.values():
            ap = self.abspath(e["p"])
            if matches(q, os.path.basename(ap), e) and exists(ap):
                out.append(ap)
        return sorted(out, key=lambda p: (os.path.basename(p).lower(), p.lower()))
