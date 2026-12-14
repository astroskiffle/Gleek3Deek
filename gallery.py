"""Gleek3Deek gallery: background loading tasks, file icons, thumbnails (rendered offscreen), orientation memory and the thumbnail grid."""
from __future__ import annotations

import hashlib
import notes
import os
import sys
import shutil
import tempfile
import traceback
from collections import deque
from datetime import datetime
from pathlib import Path
import numpy as np
from PySide6.QtCore import (
    QEvent, QItemSelectionModel, QMimeData, QObject, QRunnable, QSettings, QSize, QStandardPaths, Qt, QThreadPool, QTimer, QUrl,
    Signal)
from settings_isolation import app_settings
from PySide6.QtGui import (
    QBrush, QColor, QDrag, QFont, QIcon, QImage, QKeySequence, QPainter, QPen, QPixmap, QPolygonF, QShortcut)
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QMenu, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QWidget, QWidgetAction
from PySide6.QtWidgets import QApplication, QFrame, QListWidget, QListWidgetItem, QListView, QAbstractItemView
from vtkmodules.util import numpy_support
from vtkmodules.vtkRenderingCore import (
    vtkPolyDataMapper, vtkRenderer, vtkRenderWindow, vtkWindowToImageFilter)
import fileops
import filetypes
import gallery_details
import gallery_visual
import visual_index as vi
from turn import IDENTITY, TurnStore, apply_to_actors, encode as turn_encode
from library import COLORS, RATING_MAX, fingerprint, matches, meta_matches, parse_query, query_uses_metadata
from formats import (ALL_EXTS, ASSIMP, CAD, USD, VRML, EXT_COLORS, LoadError, NATIVE, _log_size, _shader_error_since, asset_ext,
                     cutout_attach, human_size, load_scene)
from thumb_env import ThumbEnv, look_signature


# ---------------------------------------------------------------------------
# Async plumbing
# ---------------------------------------------------------------------------
class _Signals(QObject):
    done = Signal(int, object, str)
    failed = Signal(int, str)


class LoadTask(QRunnable):
    def __init__(self, token: int, path: str):
        super().__init__()
        self.token, self.path = token, path
        self.signals = _Signals()

    def run(self):
        try:
            actors = load_scene(self.path)
            self.signals.done.emit(self.token, actors, self.path)
        except LoadError as e:
            self.signals.failed.emit(self.token, str(e))
        except MemoryError:
            self.signals.failed.emit(self.token, "Out of memory while loading this asset.")
        except Exception as e:  # never let a worker kill the app
            tb = traceback.format_exc(limit=3)
            self.signals.failed.emit(self.token, f"Failed to parse file:\n{e}\n\n{tb}")


# ---------------------------------------------------------------------------
# Icons
# ---------------------------------------------------------------------------
_icon_cache: dict[str, QIcon] = {}


def fav_key(path: str) -> str:
    """How a folder path is compared with the favourites."""
    return os.path.normcase(os.path.normpath(path))


def draw_fav_star(painter, box, px: int = 15):
    """A yellow star with a dark edge, centred in `box` (a QRectF)."""
    painter.save()
    painter.setRenderHint(QPainter.TextAntialiasing, True)
    f = QFont(painter.font())
    f.setPixelSize(px)
    f.setBold(True)
    painter.setFont(f)
    painter.setPen(QColor(0, 0, 0, 210))
    painter.drawText(box.translated(0.8, 0.8), Qt.AlignCenter, "★")
    painter.setPen(QColor("#ffd23f"))
    painter.drawText(box, Qt.AlignCenter, "★")
    painter.restore()


def asset_icon(ext: str) -> QIcon:
    if ext in _icon_cache:
        return _icon_cache[ext]
    S = 256                   # drawn on a 96 x 96 plan and scaled up: an icon smaller than the card's icon size would be
    pm = QPixmap(S, S)        # left small, and its label would sit higher than the labels of thumbnails that fill the card
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(S / 96.0, S / 96.0)
    kind = filetypes.related_kind(ext) if ext else ""
    base = QColor(filetypes.RELATED_COLORS[kind] if kind else EXT_COLORS.get(ext, "#90A4AE"))
    if ext == "favfolder":
        base = QColor("#E8A81C")                 # a favourite folder: the same folder in gold

    def poly(pts, color):
        p.setBrush(QBrush(color))
        p.setPen(QPen(color.darker(160), 1.5))
        p.drawPolygon(QPolygonF([QPointF(*q) for q in pts]))

    if ext in ("folder", "favfolder"):
        poly([(10, 28), (38, 28), (46, 36), (86, 36), (86, 76), (10, 76)], base)
    elif kind:                                   # a related file: a flat page with a folded corner, not a cube
        poly([(22, 10), (60, 10), (76, 26), (76, 86), (22, 86)], base.lighter(115))
        poly([(60, 10), (76, 26), (60, 26)], base.darker(130))
        p.setPen(QColor("#10141a"))
        p.setFont(QFont("Sans", 9, QFont.Bold))
        p.drawText(QRectF(0, 0, 96, 82), Qt.AlignHCenter | Qt.AlignBottom, ext.lstrip(".").upper())
    else:
        poly([(48, 10), (84, 28), (48, 46), (12, 28)], base.lighter(130))   # top
        poly([(12, 28), (48, 46), (48, 86), (12, 66)], base)                # left
        poly([(84, 28), (48, 46), (48, 86), (84, 66)], base.darker(130))    # right
        p.setPen(QColor("#10141a"))
        p.setFont(QFont("Sans", 9, QFont.Bold))
        p.drawText(QRectF(0, 0, 96, 94), Qt.AlignHCenter | Qt.AlignBottom,
                   ext.lstrip(".").split(".")[0].upper())
    p.end()
    ic = QIcon(pm)
    _icon_cache[ext] = ic
    return ic


def scan_assets(folder: str) -> list[str]:
    try:
        names = sorted(os.listdir(folder), key=str.lower)
    except OSError:
        return []
    out = []
    for n in names:
        p = os.path.join(folder, n)
        if asset_ext(n) in ALL_EXTS and os.path.isfile(p):
            out.append(p)
    return out


class OrientStore:
    """Remembers whether a file is Y-up (default) or Z-up, keyed by path."""

    def __init__(self):
        self._s = None

    def _settings(self):
        if self._s is None:
            self._s = app_settings()
        return self._s

    @staticmethod
    def _key(path: str) -> str:
        return "up/" + hashlib.sha1(os.path.normcase(path).encode("utf-8", "replace")).hexdigest()[:20]

    def get(self, path: str) -> str:
        return "Z" if str(self._settings().value(self._key(path), "Y")) == "Z" else "Y"

    def set(self, path: str, up: str):
        if up == "Z":
            self._settings().setValue(self._key(path), "Z")
        else:
            self._settings().remove(self._key(path))


ORIENT = OrientStore()
TURN = TurnStore(app_settings)


def orient_state(path: str) -> tuple:
    return ORIENT.get(path), TURN.get(path)


def set_orient_state(path: str, state: tuple):
    ORIENT.set(path, state[0])
    TURN.set(path, state[1])


def iso_camera(ren, up: str = "Y"):
    """Three-quarter view from front-right-above, for a Y-up or Z-up model."""
    ren.ResetCamera()
    cam = ren.GetActiveCamera()
    fp = np.array(cam.GetFocalPoint())
    dist = cam.GetDistance()
    if up == "Z":
        d, vup = np.array((0.8, -1.0, 0.6)), (0, 0, 1)
    else:
        d, vup = np.array((0.8, 0.6, 1.0)), (0, 1, 0)
    d = d / np.linalg.norm(d)
    cam.SetPosition(*(fp + d * dist))
    cam.SetViewUp(*vup)
    ren.ResetCamera()


# ---------------------------------------------------------------------------
# Thumbnails: parse on worker threads, render on ONE shared offscreen window
# (main thread, one model per tick), cache PNGs on disk keyed by path+mtime+size.
# ---------------------------------------------------------------------------
THUMB_PX = 192


THUMB_EXTS = NATIVE | CAD | ASSIMP            # no Blender spawns for thumbnails


MAX_THUMB_BYTES = int(os.environ.get("GLEEK_THUMB_MAX_MB", "200")) * 1024 * 1024
# STEP files are read by cadquery/OpenCascade, which does not release Python's global lock: a big one stalls the
# whole window while it loads. Their thumbnails are skipped above this size (the file still opens normally).
MAX_THUMB_BYTES_CAD = int(os.environ.get("GLEEK_THUMB_CAD_MAX_MB", "20")) * 1024 * 1024


class _ThumbSignals(QObject):
    done = Signal(int, str, object)
    failed = Signal(int, str)


class ThumbTask(QRunnable):
    def __init__(self, gen: int, path: str):
        super().__init__()
        self.gen, self.path = gen, path
        self.signals = _ThumbSignals()

    def run(self):
        try:
            self.signals.done.emit(self.gen, self.path, load_scene(self.path))
        except BaseException:
            self.signals.failed.emit(self.gen, self.path)


class ThumbnailManager(QObject):
    ready = Signal(str, QPixmap)

    def __init__(self):
        super().__init__()
        base = QStandardPaths.writableLocation(QStandardPaths.CacheLocation) \
            or tempfile.gettempdir()
        self.cache_dir = Path(base) / "thumbs"
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            self.cache_dir = Path(tempfile.gettempdir()) / "gleek3deek_thumbs"
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(2)       # keep the global pool free for the viewer
        self.gen = 0
        self.pending: deque = deque()        # (path, cache_file)
        self.render_q: deque = deque()       # (path, polydata)
        self.inflight = 0
        self._tasks: dict = {}
        self._disabled = False
        self._rw = None
        self.studio, self.pano_path = True, ""        # studio lighting in the thumbnails (see configure)
        self.transparent = True                  # thumbnails show the material's own transparency
        self._env = None                         # the shared ThumbEnv, built on the first thumbnail
        self._studio_broken = False              # the GPU rejected the shader: plain thumbnails from now on
        self._post_broken = False                # the GPU rejected the cut-out or emissive step: thumbnails without them
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._render_one)

    # ---- public
    def configure(self, studio: bool, pano_path: str = "", transparent: bool = True):
        """Studio lighting on or off, and the panorama it reflects. A changed look makes new cache keys, so the old
        pictures stay on disk but are not used. Call refresh-all afterwards to redraw what is on screen."""
        studio, pano_path, transparent = bool(studio), str(pano_path or ""), bool(transparent)
        if (studio, pano_path, transparent) != (self.studio, self.pano_path, self.transparent):
            self.studio, self.pano_path, self.transparent, self._studio_broken = studio, pano_path, transparent, False
            self._release_env()

    def _release_env(self):
        if self._env is not None and self._rw is not None:
            self._env.release(self._ren)
        self._env = None

    def _look(self) -> str:
        return (look_signature(self.studio and not self._studio_broken, self.pano_path) + ("|transp" if self.transparent else "")
                + ("|plainfx" if self._post_broken else "|fx"))

    def request_batch(self, paths: list[str]):
        self.gen += 1                         # invalidates everything in flight
        self.pending.clear()
        self.render_q.clear()
        if self._disabled:
            return
        for p in paths:
            cf = self._cache_file(p)
            if cf is not None:
                self.pending.append((p, cf))
        self._pump()

    def refresh(self, path: str, force: bool = False):
        """Re-render one thumbnail now. force=True discards the cached picture first."""
        cf = self._cache_file(path)
        if cf is None or self._disabled:
            return
        if force:
            self._unlink(cf)
        self.pending.appendleft((path, cf))
        self._pump()

    @staticmethod
    def _unlink(cf):
        try:
            cf.unlink()
        except OSError:
            pass

    def forget(self, path: str):
        """Drop the cached picture for a file so the next request re-renders it."""
        cf = self._cache_file(path)
        if cf is not None:
            self._unlink(cf)

    def adopt(self, old_cache, new_path: str):
        """After a rename or copy, reuse the old thumbnail for the new file name."""
        new_cache = self._cache_file(new_path)
        if old_cache is None or new_cache is None or not old_cache.exists() or new_cache.exists():
            return
        try:
            shutil.copy2(old_cache, new_cache)
        except OSError:
            pass

    def shutdown(self):
        self.gen += 1
        self.pending.clear()
        self.render_q.clear()
        self._env = None
        self._rw = None

    # ---- internals
    @staticmethod
    def _turn_tag(path: str) -> str:
        t = TURN.get(path)
        return "" if t == IDENTITY else "|turn" + turn_encode(t)       # an unturned model keeps its old cache name

    def _cache_file(self, path: str) -> Path | None:
        if asset_ext(path) not in THUMB_EXTS:
            return None
        try:
            st = os.stat(path)
        except OSError:
            return None
        if st.st_size > MAX_THUMB_BYTES:
            return None
        if asset_ext(path) in CAD and st.st_size > MAX_THUMB_BYTES_CAD:
            return None
        vtag = "|vrml3" if asset_ext(path) in VRML else "|usd2" if asset_ext(path) in USD else "|fbx2" if asset_ext(path) == ".fbx" else ""   # a new tag when a loader changes, so old thumbnails are not reused
        key = hashlib.sha1(f"{path}|{st.st_mtime_ns}|{st.st_size}|{ORIENT.get(path)}|v3|{self._look()}{self._turn_tag(path)}{vtag}".encode()).hexdigest()[:24]
        return self.cache_dir / f"{key}.png"

    def _pump(self):
        n = 0
        while self.pending and n < 24:
            path, cf = self.pending[0]
            if cf.exists():                   # cache hit: cheap
                self.pending.popleft()
                n += 1
                pm = QPixmap(str(cf))
                if not pm.isNull():
                    self.ready.emit(path, pm)
                continue
            if self.inflight >= 2 or len(self.render_q) >= 2:
                return                        # resumed by done / render callbacks
            self.pending.popleft()
            n += 1
            task = ThumbTask(self.gen, path)
            task.signals.done.connect(self._on_done)
            task.signals.failed.connect(self._on_failed)
            self._tasks[(self.gen, path)] = task
            self.inflight += 1
            self.pool.start(task)
        if self.pending:
            QTimer.singleShot(0, self._pump)

    def _on_done(self, gen: int, path: str, pd):
        self._tasks.pop((gen, path), None)
        self.inflight -= 1
        if gen == self.gen:
            self.render_q.append((path, pd))
            self._timer.start(0)
        self._pump()

    def _on_failed(self, gen: int, path: str):
        self._tasks.pop((gen, path), None)
        self.inflight -= 1
        self._pump()                          # keep the generic icon

    def _render_one(self):
        if not self.render_q:
            return
        path, pd = self.render_q.popleft()
        try:
            if not getattr(pd[0] if pd else None, "_turned", False):
                apply_to_actors(pd, TURN.get(path))
                for a in pd:
                    a._turned = True
            img = self._render(pd, ORIENT.get(path))
            cf = self._cache_file(path)
            if cf is not None:
                img.save(str(cf), "PNG")
            self.ready.emit(path, QPixmap.fromImage(img))
        except Exception:
            if self._rw is None:              # couldn't even create offscreen GL
                self._disabled = True
                self.pending.clear()
                self.render_q.clear()
        if self.render_q:
            self._timer.start(0)
        self._pump()

    def _ensure_window(self):
        if self._rw is not None:
            return
        rw = vtkRenderWindow()
        rw.SetOffScreenRendering(1)
        rw.SetSize(THUMB_PX, THUMB_PX)
        rw.SetMultiSamples(4)
        ren = vtkRenderer()
        ren.GradientBackgroundOn()
        ren.SetBackground(0.10, 0.11, 0.14)
        ren.SetBackground2(0.20, 0.22, 0.27)
        rw.AddRenderer(ren)
        self._ren, self._mapper = ren, vtkPolyDataMapper()
        self._rw = rw

    def _studio_look(self, ren, actors, up: str) -> bool:
        """Light the scene with the studio environment. False means the plain look is used."""
        if not self.studio or self._studio_broken:
            return False
        try:
            if self._env is None:
                self._env = ThumbEnv(self.pano_path)
            self._env.apply(ren, actors, up)
            return True
        except Exception:
            self._studio_broken = True
            self._release_env()
            return False

    def _post_flags(self, actors):
        """Hard edges for cut-out textures and the emissive glow, in every thumbnail, unless the GPU rejected them."""
        for a in actors:
            if self._post_broken:
                a._cutout, a._emis_k = False, 0.0
            else:
                a._emis_k = 1.0
            a._emis_only = False
            cutout_attach(a)

    def _render(self, actors, up: str = "Y") -> QImage:
        self._ensure_window()
        ren, rw = self._ren, self._rw
        for a in actors:
            ren.AddActor(a)
            tr = getattr(a, "_tr", None)
            if tr is not None:                    # loaded solid; show the material's own transparency when asked
                try:
                    tr.apply(a, solid=not self.transparent)
                except Exception:
                    pass
        try:
            iso_camera(ren, up)
            ren.GetActiveCamera().Zoom(1.1)
            studio = self._studio_look(ren, actors, up)
            self._post_flags(actors)
            for _attempt in range(3):             # a rejected shader is dropped, the studio look first, then the extras
                pos = _log_size()
                rw.Render()
                if not _shader_error_since(pos):
                    break
                if studio:                        # the GPU rejected the studio shader: plain from now on
                    self._studio_broken = True
                    self._env.release(ren, actors)
                    self._env = None
                    studio = False
                elif not self._post_broken and any(getattr(a, "_cutout", False) or getattr(a, "_emis_k", 0) for a in actors):
                    self._post_broken = True      # the cut-out or emissive step was rejected: leave them out
                else:
                    break
                self._post_flags(actors)
            w2i = vtkWindowToImageFilter()
            w2i.SetInput(rw)
            w2i.SetInputBufferTypeToRGB()
            w2i.ReadFrontBufferOff()
            w2i.Update()
            vimg = w2i.GetOutput()
            w, h, _ = vimg.GetDimensions()
            arr = numpy_support.vtk_to_numpy(vimg.GetPointData().GetScalars())
            arr = np.ascontiguousarray(arr.reshape(h, w, 3)[::-1])   # VTK origin is bottom-left
            return QImage(arr.data, w, h, 3 * w, QImage.Format_RGB888).copy()
        finally:
            for a in actors:
                ren.RemoveActor(a)


# ---------------------------------------------------------------------------
# Gallery
# ---------------------------------------------------------------------------
SORTS = [
    ("Name A–Z", lambda e: e["name"].lower(), False),
    ("Name Z–A", lambda e: e["name"].lower(), True),
    ("Newest first", lambda e: e["mtime"], True),
    ("Oldest first", lambda e: e["mtime"], False),
    ("Largest first", lambda e: e["size"], True),
    ("Smallest first", lambda e: e["size"], False),
    ("Type", lambda e: (e["ext"], e["name"].lower()), False),
]


def _setting_int(settings, key: str, default: int) -> int:
    try:
        return int(settings.value(key, default))
    except (TypeError, ValueError):
        return default


class StarRow(QWidget):
    """Five yellow stars in a menu: hover to preview, click to choose (menu text cannot be coloured)."""
    chosen = Signal(int)

    CELL = 28

    def __init__(self, current: int = 0):
        super().__init__()
        self._cur, self._hover = int(current or 0), 0
        self.setMouseTracking(True)
        self.setFixedSize(self.CELL * RATING_MAX + 16, self.CELL)
        self.setToolTip("Click a star to rate (Ctrl+1 … Ctrl+5)")

    def _at(self, x: int) -> int:
        n = (x - 8) // self.CELL + 1
        return n if 1 <= n <= RATING_MAX else 0

    def mouseMoveEvent(self, e):
        n = self._at(int(e.position().x()))
        if n != self._hover:
            self._hover = n
            self.update()

    def leaveEvent(self, e):
        self._hover = 0
        self.update()

    def mouseReleaseEvent(self, e):
        n = self._at(int(e.position().x()))
        if n:
            self.chosen.emit(n)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.TextAntialiasing, True)
        f = QFont(p.font())
        f.setPixelSize(20)
        p.setFont(f)
        shown = self._hover or self._cur
        for i in range(1, RATING_MAX + 1):
            p.setPen(QColor("#ffd23f") if i <= shown else QColor(120, 125, 135))
            p.drawText(QRectF(8 + (i - 1) * self.CELL, 0, self.CELL, self.CELL), Qt.AlignCenter, "★")
        p.end()


ROLE_RATING = Qt.UserRole + 1
ROLE_COLOR = Qt.UserRole + 2
ROLE_RELATED = Qt.UserRole + 3
ROLE_NOTES = Qt.UserRole + 5              # (open, resolved) note counts of a model, or None


class CardDelegate(QStyledItemDelegate):
    """Draws a card as usual, plus the colour label (a coloured border around the whole card) and the star rating
    (yellow stars over the thumbnail's corner). It reads both from the item, so it never depends on the icon."""

    def sizeHint(self, option, index):
        """Every card has exactly the same size, whatever its icon or text, so the tint never changes shape
        when a thumbnail is replaced."""
        view = self.parent()
        g = view.gridSize() if view is not None else QSize(0, 0)
        if g.isValid() and g.width() > 8:
            return QSize(g.width() - 4, g.height() - 4)
        return super().sizeHint(option, index)

    def paint(self, painter, option, index):
        col = index.data(ROLE_COLOR)
        stars = index.data(ROLE_RATING) or 0
        painter.save()
        if col:
            painter.setRenderHint(QPainter.Antialiasing, True)
            painter.setPen(QPen(QColor(col), 3))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(QRectF(option.rect).adjusted(2, 2, -2, -2), 6, 6)
        painter.restore()
        super().paint(painter, option, index)
        ud = index.data(Qt.UserRole)
        view = self.parent()
        is_fav = bool(ud and ud[1] and getattr(view, "favs", None) and fav_key(ud[0]) in view.favs)
        if is_fav:
            opt0 = QStyleOptionViewItem(option)
            self.initStyleOption(opt0, index)
            st = option.widget.style() if option.widget else QApplication.style()
            ir = st.subElementRect(QStyle.SE_ItemViewItemDecoration, opt0, option.widget)
            draw_fav_star(painter, QRectF(ir.right() - 22, ir.top() + 2, 20, 20), 17)
        nsum = index.data(ROLE_NOTES)
        if nsum:
            opt1 = QStyleOptionViewItem(option)
            self.initStyleOption(opt1, index)
            st1 = option.widget.style() if option.widget else QApplication.style()
            ir1 = st1.subElementRect(QStyle.SE_ItemViewItemDecoration, opt1, option.widget)
            painter.save()
            painter.setRenderHint(QPainter.Antialiasing, True)
            f1 = QFont(painter.font())
            f1.setPixelSize(11)
            f1.setBold(True)
            painter.setFont(f1)
            label = str(nsum[0]) if nsum[0] else "\u2713"
            box1 = QRectF(ir1.right() - 26, ir1.bottom() - 19, 24, 17)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#e8903a") if nsum[0] else QColor(90, 150, 100, 220))
            painter.drawRoundedRect(box1, 7, 7)
            painter.setPen(QColor("#ffffff"))
            painter.drawText(box1, Qt.AlignCenter, label)
            painter.restore()
        if not stars:
            return
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        style = option.widget.style() if option.widget else QApplication.style()
        icon = style.subElementRect(QStyle.SE_ItemViewItemDecoration, opt, option.widget)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        if stars:
            f = QFont(painter.font())
            f.setPixelSize(13)
            f.setBold(True)
            painter.setFont(f)
            text = "★" * int(stars)
            w = QFontMetrics(f).horizontalAdvance(text)
            box = QRectF(icon.left() + 2, icon.bottom() - 19, w + 8, 17)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(0, 0, 0, 150))
            painter.drawRoundedRect(box, 4, 4)
            painter.setPen(QColor("#ffd23f"))
            painter.drawText(box, Qt.AlignCenter, text)
        painter.restore()


def dropped_models(md) -> list:
    """The model files in dragged data (from this app's gallery or from Explorer/Finder); folders and other files are left out."""
    if md is None or not md.hasUrls():
        return []
    out = []
    for u in md.urls():
        p = u.toLocalFile() if u.isLocalFile() else ""
        if p and os.path.isfile(p) and (asset_ext(p) in ALL_EXTS or filetypes.is_related(p)) and p not in out:
            out.append(os.path.normpath(p))
    return out


def drop_plan(md, dest: str, mods, internal: bool):
    """(files, move) for a drop of `md` onto the folder `dest`, or ([], False) if nothing can be dropped there."""
    if not dest or not os.path.isdir(dest):
        return [], False
    files = fileops.droppable(dropped_models(md), dest)
    if not files:
        return [], False
    return files, fileops.drop_is_move(files, dest, ctrl=bool(mods & Qt.ControlModifier),
                                       shift=bool(mods & Qt.ShiftModifier), internal=internal)


def scan_folder(folder: str, related: bool = False) -> list:
    """The entries of one folder: sub-folders, the models and, with `related`, the pictures / .mtl / .json / .bin."""
    entries = []
    try:
        with os.scandir(folder) as scan:
            for e in scan:
                if e.name.startswith("."):
                    continue
                try:
                    if e.is_dir():
                        entries.append({"path": e.path, "name": e.name, "ext": "",
                                        "dir": True, "size": 0, "mtime": 0.0})
                        continue
                    ext = asset_ext(e.name)
                    kind = filetypes.related_kind(e.name) if related else ""
                    if ext in ALL_EXTS or kind:
                        st = e.stat()
                        entries.append({"path": e.path, "name": e.name, "ext": ext or filetypes.ext_of(e.name),
                                        "dir": False, "size": st.st_size, "mtime": st.st_mtime,
                                        "related": bool(kind and ext not in ALL_EXTS), "kind": kind})
                except OSError:
                    continue
    except OSError:
        entries = []
    return entries


def reveal_label(inside: bool = False) -> str:
    """The menu wording for showing something in the system's file manager."""
    app = "Explorer" if sys.platform.startswith("win") else "Finder" if sys.platform == "darwin" else "the file manager"
    return f"Open this folder in {app}" if inside else f"Show in {app}"


TREE_CAP = 20000            # most files read when a folder is shown together with its sub-folders


def scan_tree(folder: str, related: bool = False, cap: int = TREE_CAP) -> list:
    """Every model (and, with `related`, the pictures / .mtl / .json / .bin) in a folder and all folders below it, as
    one flat list with no folder entries. Stops at `cap` files; hidden folders (starting with a dot) are skipped."""
    entries = []
    for root, dirs, _files in os.walk(folder):
        dirs[:] = sorted((d for d in dirs if not d.startswith(".")), key=str.lower)
        entries.extend(e for e in scan_folder(root, related) if not e["dir"])
        if len(entries) >= cap:
            return entries[:cap]
    return entries


def polaroid(img: QImage, label: str = "") -> QImage:
    """A picture in a photo-print frame: paper border, a thicker strip underneath and the file's extension in that
    strip. Model thumbnails have no frame, so a picture can never be mistaken for a model."""
    if img.isNull():
        return img
    w, h = img.width(), img.height()
    b = max(5, round(max(w, h) * 0.05))
    low = b * 3
    out = QImage(w + 2 * b, h + b + low, QImage.Format_ARGB32_Premultiplied)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setPen(QPen(QColor("#8d8a82"), 1))
    p.setBrush(QColor("#f5f2ea"))
    p.drawRoundedRect(QRectF(0.5, 0.5, out.width() - 1, out.height() - 1), 2, 2)
    p.drawImage(b, b, img)
    p.setPen(QPen(QColor(0, 0, 0, 60), 1))
    p.setBrush(Qt.NoBrush)
    p.drawRect(QRectF(b - 0.5, b - 0.5, w + 1, h + 1))
    if label:
        f = QFont("Sans")
        f.setBold(True)
        f.setPixelSize(max(7, int(low * 0.62)))
        p.setFont(f)
        p.setPen(QColor("#4a4740"))
        p.drawText(QRectF(b, b + h, w, low), Qt.AlignRight | Qt.AlignVCenter, label.lstrip(".").upper())
    p.end()
    return out


IMAGE_SCALE = 0.75       # a picture's card is this fraction of a model's: smaller, so the two kinds differ in size too


def small_in_square(img: QImage, scale: float = IMAGE_SCALE) -> QImage:
    """The picture centred on a transparent square, so that it is drawn `scale` times the size of a model thumbnail."""
    if img.isNull():
        return img
    side = max(1, round(max(img.width(), img.height()) / scale))
    out = QImage(side, side, QImage.Format_ARGB32_Premultiplied)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.drawImage((side - img.width()) // 2, (side - img.height()) // 2, img)
    p.end()
    return out


class _ImgSignals(QObject):
    done = Signal(str, object)


class _ImageThumbTask(QRunnable):
    """Reads a picture at thumbnail size on a worker thread (never the whole picture into memory twice)."""
    def __init__(self, sig, path: str, px: int):
        super().__init__()
        self.sig, self.path, self.px = sig, path, max(64, int(px))

    def run(self):
        try:
            from PySide6.QtGui import QImageReader
            r = QImageReader(self.path)
            r.setAutoTransform(True)
            sz = r.size()
            if sz.isValid() and max(sz.width(), sz.height()) > self.px * 0.6:
                sz.scale(int(self.px * 0.6), int(self.px * 0.6), Qt.KeepAspectRatio)
                r.setScaledSize(sz)
            img = r.read()
            if not img.isNull():
                img = small_in_square(polaroid(img, filetypes.ext_of(self.path)))
        except Exception:
            img = None
        self.sig.done.emit(self.path, img)


class Gallery(QListWidget):
    details = False                    # Details view (rows with columns) instead of cards
    _card_px = 88
    DRAG_MIME = "application/x-gleek3deek-drag"      # marks a drag that started in this gallery
    files_dropped = Signal(list, str, bool)          # files, folder they were dropped on, move (True) or copy (False)
    open_asset = Signal(str)
    open_folder = Signal(str)
    favourite_requested = Signal(str, bool)       # a folder tile's menu: folder, add (True) or remove (False)
    sort_requested = Signal(int)       # a column heading was clicked in the Details view (an index into SORTS)
    open_related = Signal(str)         # a picture / text / data file was opened (double-click)
    current_changed = Signal(str)      # the file under the cursor changed ("" = none or a folder)
    counts = Signal(int, int)          # models shown, models total
    rename_requested = Signal(str)
    transfer_items_requested = Signal(list, list, bool)   # files, folders, move: Copy to… / Move to… when folders are involved
    other_pane_folders_requested = Signal(list, bool)   # folders, move (True) or copy (False) to the other pane's folder
    rename_folder_requested = Signal(str)         # a folder tile / row: rename it (the main window asks for the name)
    batch_rename_requested = Signal(list)
    compare_requested = Signal(list)
    copy_requested = Signal(list)      # the selected files
    cut_requested = Signal(list)
    paste_requested = Signal()
    delete_requested = Signal(list)
    delete_folders_requested = Signal(list)       # folder tiles / rows to move to the Recycle Bin (the main window asks first)
    transfer_requested = Signal(list, bool)   # files, move (True) or copy (False) to a folder to be chosen
    refresh_thumb_requested = Signal(str)
    refresh_all_requested = Signal()
    duplicate_requested = Signal(list)             # files: make a copy of each beside the original
    reveal_requested = Signal(str, bool)           # path, open it (a folder) instead of selecting it in its folder
    search_subfolders_requested = Signal()         # turn the sub-folder view on and go to the search box
    reload_requested = Signal()                    # look at the folder again (new files, a flat sub-folder view)
    new_folder_requested = Signal(str)             # make a folder inside this one (the main window asks for the name)
    tags_requested = Signal(list)      # files whose tags should be edited
    metadata_changed = Signal()
    activated = Signal()               # this pane got the keyboard focus (dual pane: it becomes the active one)
    other_pane_requested = Signal(list, bool)   # files, move (True) or copy (False) to the other pane's folder
    notice = Signal(str)               # a short message for the status bar
    folder_changed = Signal()          # files were added, removed or changed in the open folder (outside the app too)

    def __init__(self):
        super().__init__()
        self.setViewMode(QListView.IconMode)
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)
        self.set_card_size(88)
        self.setUniformItemSizes(True)
        self._card_delegate = CardDelegate(self)
        self.setItemDelegate(self._card_delegate)
        self._header = gallery_details.DetailsHeader(self)
        self._header.hide()
        self._header.sectionResized.connect(self._columns_resized)
        self._header.sort_wanted.connect(self.sort_requested)
        self._details_delegate = gallery_details.DetailsDelegate(self, self._header)
        self.setWordWrap(True)
        self.setTextElideMode(Qt.ElideMiddle)
        self.setSpacing(4)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)   # tags/colours/ratings apply to all selected
        self.setDragEnabled(True)                                    # drag files to a folder in the tree, a folder tile or Explorer
        self.setAcceptDrops(True)                                    # ... or drop files in from Explorer
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.viewport().setAcceptDrops(True)                         # say so on the viewport itself, where drops arrive
        self.viewport().installEventFilter(self)                     # and take the drag events from there directly
        self.dual = False                                            # a second pane is showing (set by the main window)
        self._drop_item = None                                       # the folder tile a drag is hovering over
        self.setFrameShape(QFrame.NoFrame)
        self.itemDoubleClicked.connect(self._activated)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context_menu)
        for key, fn in (("F2", self._rename_key),
                        ("Ctrl+F2", self._batch_key),
                        ("Ctrl+Alt+Y", lambda: self._other_key(False)),
                        ("Ctrl+Alt+M", lambda: self._other_key(True)),
                        ("Ctrl+K", self._compare_key),
                        ("Delete", self._delete_key),
                        ("Ctrl+C", lambda: self._emit_files(self.copy_requested)),
                        ("Ctrl+X", lambda: self._emit_files(self.cut_requested)),
                        ("Ctrl+V", lambda: self.paste_requested.emit()),
                        ("Ctrl+Shift+Y", lambda: self._transfer_key(False)),
                        ("Ctrl+Shift+M", lambda: self._transfer_key(True)),
                        ("Ctrl+I", self.invert_selection),
                        ("F5", self._refresh_key),
                        ("Ctrl+R", lambda: self.reload_requested.emit()),
                        ("Ctrl+D", self._duplicate_key),
                        ("Ctrl+Shift+N", self._new_folder_key),
                        ("Ctrl+T", lambda: self._tags_key()),
                        *[(f"Ctrl+{n}", (lambda n=n: self.set_rating_selected(n))) for n in range(RATING_MAX + 1)]):
            QShortcut(QKeySequence(key), self, activated=fn, context=Qt.WidgetShortcut)
        # Files copied in with Explorer and the like are noticed by looking at the folder every second or two.
        # (A file-system watcher would hold the folder open, which on Windows can stop you renaming or deleting it.)
        self._sig = None                           # what the folder looked like when it was last read
        self._seen = None                          # what it looked like at the previous check, if that was different
        self._poll = QTimer(self)
        self._poll.setInterval(1500)
        self._poll.timeout.connect(self._poll_folder)
        self._poll.start()
        self.recursive = False                     # show the files of all sub-folders too, as one flat list
        self.related = False                       # show the pictures, .mtl, .json, .bin that sit beside the models
        self._img_pool = QThreadPool(self)
        self._img_pool.setMaxThreadCount(2)
        self._img_sig = _ImgSignals()
        self._img_sig.done.connect(self._image_thumb_done)
        self._img_asked: set = set()
        self.currentItemChanged.connect(lambda cur, _prev: self.current_changed.emit(self._current_file()))
        self.folder = ""
        self.virtual = ""                          # title of a smart-folder view ("" = a normal folder)
        self.library = None
        self.notes_dir = ""                          # where notes of models in read-only folders are kept
        self.favs: set = set()                       # favourite folders (fav_key form): gold icon and a star
        self._entries: list[dict] = []
        self._filter = ""
        self._sort = 0
        self._thumbs: dict[str, QPixmap] = {}
        self._items: dict[str, QListWidgetItem] = {}
        self._order: list[str] = []
        # Visual search ("like:" in the search box): self._visual_results, when not None, is the ranked list of
        # paths from the last completed search - _rebuild() shows exactly those, in that order, instead of running
        # the ordinary word/tag/colour/rating filter. One Embedder is shared for the gallery's whole session (held
        # in self._embedder_holder, a plain dict so gallery_visual's worker classes can share it without importing
        # anything from here) since constructing it loads the CLIP model, a few seconds, and should happen once.
        self._visual_results: list[str] | None = None
        self._visual_debounce = QTimer(self)
        self._visual_debounce.setSingleShot(True)
        self._visual_debounce.setInterval(500)             # wait for typing to settle before spending CPU on it
        self._visual_debounce.timeout.connect(self._run_visual_search)
        self._visual_worker = None
        self._visual_pending_phrase: str | None = None
        self._embedder_holder: dict = {}
        self._index_worker = None

    # ----- view options
    def set_card_size(self, px: int):
        self._card_px = px
        if not self.details:
            self.setIconSize(QSize(px, px))
            self.setGridSize(QSize(px + 44, px + 50))
            self._scroll_steps()

    def _scroll_steps(self):
        """The wheel moves the thumbnails by about 81/256 of a row per notch. (Qt's own step follows the layout and can end up tiny.)"""
        if self.details:
            self.setVerticalScrollMode(QAbstractItemView.ScrollPerItem)
            return
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(max(6, self.gridSize().height() * 27 // 256))

    # ----- Details view: rows with columns instead of cards (the same items, selection, menus and drag and drop)
    def set_view(self, mode: str):
        details = mode == "details"
        if details == self.details:
            return
        self.details = details
        hdr = self._header
        if details:
            hdr.set_widths(gallery_details.parse_widths(self._col_settings().value("details_cols", "")))
            self.setViewMode(QListView.ListMode)
            self.setFlow(QListView.TopToBottom)
            self.setWrapping(False)
            self.setSpacing(0)
            self.setGridSize(QSize())
            self.setIconSize(QSize(gallery_details.ICON_PX, gallery_details.ICON_PX))
            self.setItemDelegate(self._details_delegate)
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self._scroll_steps()
            hdr.setFixedHeight(max(24, hdr.sizeHint().height()))
            self.setViewportMargins(0, hdr.height(), 0, 0)
            hdr.show_sort(self._sort)
            hdr.show()
            self._place_header()
        else:
            hdr.hide()
            self.setViewportMargins(0, 0, 0, 0)
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
            self.setViewMode(QListView.IconMode)
            self.setFlow(QListView.LeftToRight)
            self.setWrapping(True)
            self.setSpacing(4)
            self.setItemDelegate(self._card_delegate)
            self.setIconSize(QSize(self._card_px, self._card_px))
            self.setGridSize(QSize(self._card_px + 44, self._card_px + 50))
        self._scroll_steps()
        self._rebuild()

    @staticmethod
    def _col_settings():
        return app_settings()

    def _place_header(self):
        if self.details:
            fw = self.frameWidth()
            self._header.setGeometry(fw, fw, self.viewport().width(), self._header.height())

    def _columns_resized(self, *_a):
        self.viewport().update()
        if self.details:
            try:
                self._col_settings().setValue("details_cols", ",".join(str(w) for w in self._header.widths()))
            except Exception:
                pass

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_header()

    def set_filter(self, text: str):
        self._filter = text
        phrase = gallery_visual.parse_like_query(text)
        if phrase is None:
            self._visual_debounce.stop()
            self._visual_pending_phrase = None       # a worker already running finishes harmlessly: see its done/
            if self._visual_results is not None:      # failed handlers, which both check the box still says "like:"
                self._visual_results = None
            self._rebuild()
            return
        # A "like:" query does not rebuild straight away: it needs a CLIP model and an index search, both too slow
        # to run on every keystroke. Wait for typing to settle (debounced below) rather than searching on each one;
        # the view keeps showing whatever it showed before until a search actually completes.
        self._visual_debounce.start()

    def _run_visual_search(self):
        phrase = gallery_visual.parse_like_query(self._filter)
        if phrase is None or self.virtual or not self.library:
            return
        if self._visual_worker is not None:
            # A search is already running (a QThread must never be dropped while isRunning(), so it is never
            # replaced here): remember the latest phrase and let the running one's finished handler start it once
            # the thread has actually stopped, rather than overlapping two searches against the same shared Embedder.
            self._visual_pending_phrase = phrase
            return
        self._visual_pending_phrase = None
        if not vi.available():
            self.notice.emit("Visual search needs the optional packages installed first "
                             "(install_visual_search.bat, or install_visual_search_exe.bat for the packaged app).")
            return
        index = vi.VisualIndex.load(vi.visual_index_path(self.library.path))
        if not len(index):
            self.notice.emit("Nothing is indexed for visual search yet in this library. "
                             "Use “Index for visual search” first.")
            return
        ids = gallery_visual.candidate_ids(self._entries, fingerprint)
        if not ids:
            self.notice.emit("No models here to search visually.")
            return
        self.notice.emit(f"Searching visually for “{phrase}”…")
        worker = gallery_visual.VisualSearchWorker(self._embedder_holder, index, phrase, ids)
        worker.done.connect(self._visual_search_done)
        worker.failed.connect(self._visual_search_failed)
        worker.finished.connect(self._visual_search_finished)
        self._visual_worker = worker
        worker.start()

    def _visual_search_finished(self):
        worker, self._visual_worker = self._visual_worker, None
        if worker is not None:
            worker.deleteLater()
        if self._visual_pending_phrase is not None:
            self._run_visual_search()      # another "like:" settled while this one ran: catch up to it now

    def _visual_search_done(self, hits: list, not_indexed: int):
        # The search may have finished after the text changed again (a fast typist, or switching back to an
        # ordinary search while it was still running) - only apply it if "like:" is still what's in the box.
        if gallery_visual.parse_like_query(self._filter) is None:
            return
        self._visual_results = [path for path, _score in hits]
        self._rebuild()
        if hits:
            msg = f"{len(hits)} visual match{'es' if len(hits) != 1 else ''}"
        else:
            msg = "No close visual matches"
        if not_indexed:
            msg += f"  ({not_indexed} not indexed yet)"
        self.notice.emit(msg)

    def _visual_search_failed(self, message: str):
        self.notice.emit(message)

    # ----- visual search: building the index from what's already on screen
    def start_visual_index_build(self):
        """Starts a background job that adds every model currently shown (this folder, or the whole sub-tree if
        "Sub-folders" is on) to the visual-search index, using thumbnails the gallery already rendered - nothing is
        rendered fresh here. Returns (worker, message): worker is None, and message explains why, when there is
        nothing to do right now; otherwise the caller (the main window) owns showing progress - connect worker's
        progress/done/failed/cancelled signals and call worker.start()."""
        if self.virtual or not self.library:
            return None, "Open a folder first."
        if not vi.available():
            return None, ("Visual search needs the optional packages installed first "
                          "(install_visual_search.bat, or install_visual_search_exe.bat for the packaged app).")
        if self._index_worker is not None:
            return None, "Already indexing - wait for it to finish."
        models, skipped = gallery_visual.gather_indexable(self._entries, self._thumbs, fingerprint)
        if not models:
            return None, ("Nothing here has a thumbnail yet to index - scroll through it first." if skipped
                          else "No models here to index.")
        index = vi.VisualIndex.load(vi.visual_index_path(self.library.path))
        thumb_files, tmp_dir = self._save_thumb_files(models)
        worker = gallery_visual.VisualIndexWorker(self._embedder_holder, index, models, thumb_files)
        worker.finished.connect(lambda: self._visual_index_build_finished(tmp_dir))
        self._index_worker = worker
        msg = f"Indexing {len(models)} model{'s' if len(models) != 1 else ''}"
        if skipped:
            msg += f" ({skipped} skipped - no thumbnail yet)"
        return worker, msg

    def _save_thumb_files(self, models: list):
        """The QPixmap thumbnail of every (path, content_id) in `models` saved to its own temp PNG file - QPixmap
        can only be touched on this (the GUI) thread, which is why this happens before the background worker
        starts rather than inside it. Returns (path -> temp file, the temp directory to clean up once it's done)."""
        tmp_dir = tempfile.mkdtemp(prefix="gleek3deek_visual_")
        files = {}
        for path, _cid in models:
            pm = self._thumbs.get(path)
            if pm is None:
                continue
            out = os.path.join(tmp_dir, f"{len(files)}.png")
            if pm.save(out, "PNG"):
                files[path] = out
        return files, tmp_dir

    def _visual_index_build_finished(self, tmp_dir: str):
        worker, self._index_worker = self._index_worker, None
        if worker is not None:
            worker.deleteLater()
        shutil.rmtree(tmp_dir, ignore_errors=True)
        if gallery_visual.parse_like_query(self._filter) is not None:
            self._visual_debounce.start()      # the index just changed: a "like:" search still in the box should
                                                # see the newly-added vectors rather than the ones from before

    def set_sort(self, idx: int):
        self._sort = max(0, min(idx, len(SORTS) - 1))
        self._header.show_sort(self._sort)
        self._rebuild()

    def set_related(self, on: bool) -> list[str]:
        """Show (or hide) the related files. Returns the models that still need a thumbnail."""
        on = bool(on)
        if on == self.related:
            return []
        self.related = on
        if self.virtual or not self.folder:
            return []
        return self.rescan()

    def set_recursive(self, on: bool) -> list[str]:
        """Show (or stop showing) the files of all sub-folders together. Returns the models that still need a thumbnail."""
        on = bool(on)
        if on == self.recursive:
            return []
        self.recursive = on
        if self.virtual or not self.folder:
            return []
        return self.rescan()

    @property
    def truncated(self) -> bool:
        """True when the flat sub-folder view stopped at the file limit."""
        return bool(self.recursive and not self.virtual and len(self._entries) >= TREE_CAP)

    def _want_image_thumbs(self):
        for e in self._entries:
            p = e.get("path", "")
            if e.get("related") and e.get("kind") == "image" and p not in self._thumbs and p not in self._img_asked:
                self._img_asked.add(p)
                self._img_pool.start(_ImageThumbTask(self._img_sig, p, self.iconSize().width() * 2))

    def _image_thumb_done(self, path: str, img):
        if img is None or img.isNull():
            return
        self.set_thumb(path, QPixmap.fromImage(img))

    def asset_paths(self) -> list[str]:
        """Models currently shown, in display order."""
        return list(self._order)

    def select_path(self, path: str):
        it = self._items.get(path)
        if it is not None:
            self.setCurrentItem(it)
            self.scrollToItem(it)

    def set_thumb(self, path: str, pm: QPixmap):
        self._thumbs[path] = pm
        it = self._items.get(path)
        if it is not None:
            it.setIcon(QIcon(pm))
            self.viewport().update()          # repaint whole cards: the colour tint is wider than the icon

    # ----- content
    def set_favourites(self, paths):
        """Mark the folders in `paths` as favourites (a gold icon here, a star painted by the delegates)."""
        favs = {fav_key(p) for p in (paths or ())}
        if favs == self.favs:
            return
        self.favs = favs
        for i in range(self.count()):
            it = self.item(i)
            ud = it.data(Qt.UserRole)
            if ud and ud[1]:
                it.setIcon(asset_icon("favfolder" if fav_key(ud[0]) in favs else "folder"))
        self.viewport().update()

    def set_library(self, library):
        self.library = library
        self.notes_dir = os.path.join(library.root, "notes") if library is not None else ""

    def populate_paths(self, paths: list, title: str) -> list[str]:
        """A smart-folder view: files from anywhere, shown as one list."""
        self._sig = None
        self.folder = ""
        self.virtual = title
        self._filter = ""
        self._visual_debounce.stop()
        self._visual_pending_phrase = None
        self._visual_results = None            # a stale ranked list from a different folder must never carry over
        self._thumbs = {}
        entries = []
        for p in paths:
            try:
                st = os.stat(p)
            except OSError:
                continue
            name = os.path.basename(p)
            entries.append({"path": p, "name": name, "ext": asset_ext(name), "dir": False,
                            "size": st.st_size, "mtime": st.st_mtime})
        self._entries = entries
        self._rebuild(keep=False)
        return [e["path"] for e in entries]

    @staticmethod
    def _signature(entries: list):
        return tuple(sorted((e["path"], e["size"], e["mtime"]) for e in entries))

    def _poll_folder(self):
        """Emit folder_changed once the open folder differs from what is shown AND has stopped changing for a
        moment (so a big copy that is still being written is not picked up half-finished)."""
        if self.virtual or self.recursive or not self.folder or not self.isVisible() or self._sig is None:
            return                                 # (a flat sub-folder view is refreshed by hand: walking a tree every second is too much)
        now = self._signature(self._scan(self.folder))
        if now == self._sig:
            self._seen = None
        elif now == self._seen:
            self._seen = None
            self.folder_changed.emit()
        else:
            self._seen = now

    def _scan(self, folder: str, related=None) -> list:
        rel = self.related if related is None else related
        return scan_tree(folder, rel) if self.recursive and not self.virtual else scan_folder(folder, rel)

    def _relink(self, folder: str, entries: list):
        if self.library is not None:
            try:                                   # files renamed outside the app keep their tags and ratings
                self.library.relink(folder, [e["path"] for e in entries if not e["dir"]])
            except Exception:
                pass

    def populate(self, folder: str) -> list[str]:
        self.folder = folder
        self.virtual = ""
        self._filter = ""
        self._visual_debounce.stop()
        self._visual_pending_phrase = None
        self._visual_results = None            # a stale ranked list from a different folder must never carry over
        self._thumbs = {}
        self._img_asked = set()
        entries = self._scan(folder)
        self._entries = entries
        self._relink(folder, entries)
        self._rebuild(keep=False)
        self._sig, self._seen = self._signature(entries), None
        return [e["path"] for e in entries if not e["dir"] and not e.get("related")]

    def rescan(self) -> list[str]:
        """Re-read the open folder after it changed on disk, keeping the search, sort, selection, scroll position
        and the thumbnails already made. Returns the files that still need a thumbnail (new, changed, or not
        finished yet)."""
        if self.virtual or not self.folder or not os.path.isdir(self.folder):
            return []
        old = {e["path"]: (e["size"], e["mtime"]) for e in self._entries if not e["dir"]}
        entries = self._scan(self.folder)
        self._entries = entries
        self._sig, self._seen = self._signature(entries), None
        self._relink(self.folder, entries)
        need = []
        for e in entries:
            if e["dir"]:
                continue
            p = e["path"]
            if e.get("related"):
                if p in old and old[p] != (e["size"], e["mtime"]):
                    self._thumbs.pop(p, None)      # a changed picture is read again
                    self._img_asked.discard(p)
                continue
            if p in old and old[p] != (e["size"], e["mtime"]):
                self._thumbs.pop(p, None)          # the file itself changed: make a new thumbnail
                need.append(p)
            elif p not in self._thumbs:
                need.append(p)
        self._rebuild(keep=True)
        return need

    def _meta(self, path: str):
        return self.library.get(path) if self.library is not None else None

    def _rebuild(self, keep: bool = True):
        keep_sel, cur, scroll = [], "", 0
        if keep and self._items:
            keep_sel = self.selected_files()
            cur = self._current_file()
            scroll = self.verticalScrollBar().value()
        shown = []
        if self._visual_results is not None:
            # A visual ("like:") search: `shown` is exactly its ranked results (already just the real models, never
            # a directory), in that order - not re-sorted by the sort box below, since the rank order is the point.
            by_path = {e["path"]: e for e in self._entries if not e["dir"]}
            shown = [by_path[p] for p in self._visual_results if p in by_path]
        else:
            q = parse_query(self._filter)
            meta_q = query_uses_metadata(q)
            for e in self._entries:
                if not (q["words"] or meta_q):
                    shown.append(e)
                elif e["dir"]:
                    if not meta_q and matches(q, e["name"], None):
                        shown.append(e)
                elif matches(q, e["name"], self._meta(e["path"])):
                    shown.append(e)
        _label, key, rev = SORTS[self._sort]
        dirs = sorted((e for e in shown if e["dir"]), key=lambda e: e["name"].lower())
        if self._visual_results is not None:
            files = [e for e in shown if not e["dir"]]
        else:
            files = sorted((e for e in shown if not e["dir"]), key=key, reverse=rev)
        colors = {k: c for k, _l, c in COLORS}
        self.setUpdatesEnabled(False)
        self.clear()
        self._items = {}
        self._order = []
        for e in dirs + files:
            if e["dir"]:
                it = QListWidgetItem(asset_icon("favfolder" if fav_key(e["path"]) in self.favs else "folder"), e["name"])
                it.setData(Qt.UserRole, (e["path"], True))
                it.setData(gallery_details.ROLE_COLS, gallery_details.row_cells(e, None))
            else:
                pm = self._thumbs.get(e["path"])
                m = self._meta(e["path"]) or {}
                it = QListWidgetItem(QIcon(pm) if pm is not None else asset_icon(e["ext"]), e["name"])
                it.setData(Qt.UserRole, (e["path"], False))
                it.setData(ROLE_RELATED, bool(e.get("related")))
                it.setData(gallery_details.ROLE_COLS, gallery_details.row_cells(e, m))
                it.setData(ROLE_RATING, int(m.get("rating", 0) or 0))
                nsum = None if e.get("related") else notes.summary(e["path"], self.notes_dir)
                it.setData(ROLE_NOTES, nsum)
                when = datetime.fromtimestamp(e["mtime"]).strftime("%Y-%m-%d %H:%M")
                tip = f'{e["path"]}\n{human_size(e["size"])}  ·  {when}'
                if m.get("tags"):
                    tip += "\nTags: " + ", ".join(m["tags"])
                if nsum:
                    tip += f"\nNotes: {nsum[0]} open, {nsum[1]} resolved"
                it.setToolTip(tip)
                if m.get("color") in colors:
                    it.setData(ROLE_COLOR, colors[m["color"]])
                self._items[e["path"]] = it
                if not e.get("related"):
                    self._order.append(e["path"])
            self.addItem(it)
        self.setUpdatesEnabled(True)
        if keep:
            for p in keep_sel:
                it = self._items.get(p)
                if it is not None:
                    it.setSelected(True)
            if cur in self._items:
                self.setCurrentItem(self._items[cur], QItemSelectionModel.NoUpdate)
            self.verticalScrollBar().setValue(scroll)
        total = sum(1 for e in self._entries if not e["dir"] and not e.get("related"))
        self.counts.emit(sum(1 for e in files if not e.get("related")), total)
        self._want_image_thumbs()

    def refresh_notes_badge(self, path: str):
        """The notes of one model changed: redraw its card's badge and tooltip."""
        it = self._items.get(path)
        if it is not None:
            it.setData(ROLE_NOTES, notes.summary(path, self.notes_dir))
            self.viewport().update()

    # ----- tags, colours, ratings (they live in the library file, never in the model files)
    def selected_files(self) -> list[str]:
        out = []
        for it in self.selectedItems():
            path, is_dir = it.data(Qt.UserRole)
            if not is_dir:
                out.append(path)
        return out

    def selected_folders(self) -> list[str]:
        out = []
        for it in self.selectedItems():
            path, is_dir = it.data(Qt.UserRole)
            if is_dir and path not in out:
                out.append(path)
        return out

    def _delete_key(self):
        """Delete: the selected files; with none selected, the selected folder(s) (the main window asks first)."""
        files = self._targets(self._current_file())
        if files:
            self.delete_requested.emit(files)
            return
        folders = self.selected_folders()
        if not folders:
            item = self.currentItem()
            ud = item.data(Qt.UserRole) if item is not None else None
            if ud and ud[1]:
                folders = [ud[0]]
        if folders:
            self.delete_folders_requested.emit(folders)

    def _targets(self, fallback: str = "") -> list[str]:
        sel = self.selected_files()
        return sel or ([fallback] if fallback else [])

    def set_rating_selected(self, rating: int, paths=None):
        paths = paths or self._targets()
        if self.library is not None and paths and self.library.set_rating(paths, rating):
            self._rebuild()
            self.metadata_changed.emit()

    def set_color_selected(self, color: str, paths=None):
        paths = paths or self._targets()
        if self.library is not None and paths and self.library.set_color(paths, color):
            self._rebuild()
            self.metadata_changed.emit()

    def _rate_from_menu(self, n: int, targets):
        w = QApplication.activePopupWidget()          # close the menus first, then apply
        while w is not None:
            w.close()
            w = QApplication.activePopupWidget()
        self.set_rating_selected(n, targets)

    def _tags_key(self, paths=None):
        paths = paths or self._targets()
        if self.library is not None and paths:
            self.tags_requested.emit(list(paths))

    def _duplicate_key(self):
        files = [p for p in self.selected_files() if not self._is_related(p)]
        if files:
            self.duplicate_requested.emit(files)

    def _new_folder_key(self):
        if self.folder and not self.virtual and os.path.isdir(self.folder):
            self.new_folder_requested.emit(self.folder)

    def _refresh_key(self):
        path = self._current_file()
        if path and self._is_related(path):
            return
        if path:
            self.refresh_thumb_requested.emit(path)
        else:
            self.refresh_all_requested.emit()

    def clear_thumb(self, path: str):
        """Back to the generic cube icon while a fresh thumbnail is rendered."""
        self._thumbs.pop(path, None)
        it = self._items.get(path)
        if it is not None:
            it.setIcon(asset_icon(asset_ext(path)))
            self.viewport().update()

    def file_paths(self) -> list[str]:
        return [e["path"] for e in self._entries if not e["dir"] and not e.get("related")]

    def _is_related(self, path: str) -> bool:
        it = self._items.get(path)
        return bool(it is not None and it.data(ROLE_RELATED))

    def _current_file(self) -> str:
        item = self.currentItem()
        if item is None:
            return ""
        path, is_dir = item.data(Qt.UserRole)
        return "" if is_dir else path

    def _emit_files(self, signal):
        paths = self._targets(self._current_file())
        if paths:
            signal.emit(paths)

    # ----- drag and drop (the file work itself is done by the main window through files_dropped)
    def startDrag(self, supported):
        files = self.selected_files()
        if not files:
            return
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(p) for p in files])
        md.setData(self.DRAG_MIME, b"1")
        drag = QDrag(self)
        drag.setMimeData(md)
        it = self.currentItem()
        if it is not None and not it.icon().isNull():
            pm = it.icon().pixmap(64, 64)
            drag.setPixmap(pm)
            drag.setHotSpot(pm.rect().center())
        drag.exec(Qt.CopyAction | Qt.MoveAction, Qt.MoveAction)

    def _drop_dest(self, pos) -> tuple:
        """(folder to drop into, the tile to highlight or None) for a drag at `pos`."""
        it = self.itemAt(pos)
        if it is not None:
            path, is_dir = it.data(Qt.UserRole)
            if is_dir:
                return path, it
        return ("" if self.virtual else (self.folder or "")), None

    def _set_drop_item(self, it):
        if it is not self._drop_item:
            self._drop_item = it
            self.viewport().update()

    def _drag_over(self, event):
        md = event.mimeData()
        pos = event.position().toPoint()
        dest, it = self._drop_dest(pos)
        internal = md.hasFormat(self.DRAG_MIME)
        files, move = drop_plan(md, dest, event.modifiers(), internal)
        if not files:
            self._set_drop_item(None)
            event.ignore()
            return None
        self._set_drop_item(it)
        event.setDropAction(Qt.MoveAction if move else Qt.CopyAction)
        event.accept()
        return files, dest, move

    def eventFilter(self, obj, ev):
        if obj is self.viewport():
            t = ev.type()
            if t in (QEvent.DragEnter, QEvent.DragMove, QEvent.DragLeave, QEvent.Drop):
                if t == QEvent.DragEnter:
                    self.dragEnterEvent(ev)
                elif t == QEvent.DragMove:
                    self.dragMoveEvent(ev)
                elif t == QEvent.DragLeave:
                    self.dragLeaveEvent(ev)
                else:
                    self.dropEvent(ev)
                return True
        return super().eventFilter(obj, ev)

    def dragEnterEvent(self, event):
        # Always accept the entry: a drag that starts on one of the gallery's own tiles first enters over a file, where
        # nothing can be dropped, and Qt would then stop sending the move events that find the folder tile.
        if event.mimeData().hasUrls():
            self._drag_over(event)
            event.accept()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        self._drag_over(event)

    def dragLeaveEvent(self, event):
        self._set_drop_item(None)

    def dropEvent(self, event):
        got = self._drag_over(event)
        self._set_drop_item(None)
        if got:
            files, dest, move = got
            QTimer.singleShot(0, lambda: self.files_dropped.emit(files, dest, move))   # after the drag has finished

    def paintEvent(self, e):
        super().paintEvent(e)
        if self._drop_item is not None:
            p = QPainter(self.viewport())
            p.setPen(QPen(QColor("#4da3ff"), 2))
            p.setBrush(QColor(77, 163, 255, 40))
            p.drawRoundedRect(self.visualItemRect(self._drop_item).adjusted(1, 1, -1, -1), 6, 6)
            p.end()

    def _in_grid_order(self, paths) -> list:
        rank = {os.path.normcase(p): i for i, p in enumerate(self._order)}
        return sorted(paths, key=lambda p: rank.get(os.path.normcase(p), len(rank)))

    def focusInEvent(self, e):
        super().focusInEvent(e)
        self.activated.emit()

    def _other_key(self, move: bool):
        if not self.dual:
            return
        paths = self.selected_files()
        if paths:
            self.other_pane_requested.emit(paths, move)
        folders = self.selected_folders()
        if not folders and not paths:
            item = self.currentItem()
            ud = item.data(Qt.UserRole) if item is not None else None
            if ud and ud[1]:
                folders = [ud[0]]
        if folders:
            self.other_pane_folders_requested.emit(folders, move)

    def _compare_key(self):
        paths = self.selected_files()
        if paths:
            self.compare_requested.emit(self._in_grid_order(paths))     # the main window decides what can be compared

    def _batch_key(self):
        paths = self.selected_files()
        if len(paths) >= 2:
            self.batch_rename_requested.emit(self._in_grid_order(paths))

    def _transfer_key(self, move: bool):
        files = self.selected_files()
        folders = self.selected_folders()
        if not files and not folders:
            cur = self._current_file()
            files = [cur] if cur else []
            item = self.currentItem()
            ud = item.data(Qt.UserRole) if item is not None else None
            if not files and ud and ud[1]:
                folders = [ud[0]]
        if folders:
            self.transfer_items_requested.emit(files, folders, move)
        elif files:
            self.transfer_requested.emit(files, move)

    # ----- select all files with a colour, rating or tag
    def fill_select_menu(self, menu):
        """Fill `menu` with the colours, ratings and tags of the files shown. Hold Ctrl when choosing to add to the
        selection instead of replacing it."""
        menu.clear()
        metas = {p: (self._meta(p) or {"tags": [], "color": "", "rating": 0}) for p in self._items}
        if self.library is None or not metas:
            menu.addAction("(no files shown)").setEnabled(False)
            return

        def count(kind, value=None):
            return sum(1 for m in metas.values() if meta_matches(m, kind, value))

        cm = menu.addMenu("Colour label")
        for k, label, hexc in COLORS:
            n = count("color", k)
            a = cm.addAction(f"{label}  ({n})", lambda _=False, k=k: self.select_matching("color", k, label))
            px = QPixmap(14, 14)
            px.fill(QColor(hexc))
            a.setIcon(QIcon(px))
            a.setEnabled(n > 0)
        n = count("color", "")
        cm.addAction(f"No colour  ({n})", lambda _=False: self.select_matching("color", "", "no colour")).setEnabled(n > 0)
        rm = menu.addMenu("Rating")
        for s in range(RATING_MAX, 0, -1):
            n = count("rating_min", s)
            label = f"{s} stars" if s == RATING_MAX else f"{s} stars or more"
            rm.addAction(f"{label}  ({n})", lambda _=False, s=s, label=label: self.select_matching("rating_min", s, label)
                         ).setEnabled(n > 0)
        n = count("unrated")
        rm.addAction(f"Unrated  ({n})", lambda _=False: self.select_matching("unrated", None, "unrated")).setEnabled(n > 0)
        tags: dict = {}
        for m in metas.values():
            for t in m.get("tags") or []:
                tags.setdefault(t.lower(), [t, 0])[1] += 1
        tm = menu.addMenu("Tag")
        if not tags:
            tm.addAction("(no tags on these files)").setEnabled(False)
        for t, n in sorted(tags.values(), key=lambda v: (-v[1], v[0].lower()))[:40]:
            tm.addAction(f"{t}  ({n})", lambda _=False, t=t: self.select_matching("tag", t, f"tag “{t}”"))
        menu.addSeparator()
        menu.addAction("Invert selection\tCtrl+I", self.invert_selection)

    def select_matching(self, kind: str, value, label: str):
        add = bool(QApplication.keyboardModifiers() & Qt.ControlModifier)
        hits = [p for p in self._order if p in self._items
                and meta_matches(self._meta(p) or {"tags": [], "color": "", "rating": 0}, kind, value)]
        if not add:
            self.clearSelection()
        for p in hits:
            self._items[p].setSelected(True)
        if hits:
            self.setCurrentItem(self._items[hits[0]], QItemSelectionModel.NoUpdate)
            self.scrollToItem(self._items[hits[0]])
        self.setFocus()
        self.notice.emit(f"Selected {len(hits)} file{'s' if len(hits) != 1 else ''} with {label}"
                         + (" (added to the selection)" if add else "  (hold Ctrl to add to the selection instead)"))

    def invert_selection(self):
        """Select what is not selected (files only; folders stay as they are)."""
        for i in range(self.count()):
            it = self.item(i)
            if not it.data(Qt.UserRole)[1]:
                it.setSelected(not it.isSelected())

    def _rename_key(self):
        """F2: rename the current file, or the current folder when a folder is under the cursor."""
        path = self._current_file()
        if path:
            self.rename_requested.emit(path)
            return
        item = self.currentItem()
        ud = item.data(Qt.UserRole) if item is not None else None
        if ud and ud[1] and os.path.isdir(ud[0]):
            self.rename_folder_requested.emit(ud[0])

    def _emit_file(self, signal):
        path = self._current_file()
        if path:
            signal.emit(path)

    def _context_menu(self, pos):
        item = self.itemAt(pos)
        path, is_dir = item.data(Qt.UserRole) if item is not None else ("", False)
        if item is not None:
            if item.isSelected():                 # keep a multi-selection
                self.setCurrentItem(item, QItemSelectionModel.NoUpdate)
            else:
                self.setCurrentItem(item)
        menu = QMenu(self)
        if item is not None:
            rel = bool(item.data(ROLE_RELATED))
            menu.addAction("Open" if not rel else "Open with the default app",
                           lambda _=False: (self.open_folder if is_dir else
                                            self.open_related if rel else self.open_asset).emit(path))
            menu.addAction(reveal_label(), lambda _=False, p=path: self.reveal_requested.emit(p, False))
            if is_dir and self.library is not None and os.path.isdir(path):
                menu.addSeparator()
                if self.library.is_fav(path):
                    menu.addAction("Remove from favourites", lambda _=False, p=path: self.favourite_requested.emit(p, False))
                else:
                    menu.addAction("Add to favourites", lambda _=False, p=path: self.favourite_requested.emit(p, True))
            if is_dir and os.path.isdir(path):
                menu.addSeparator()
                menu.addAction("New folder inside…", lambda _=False, p=path: self.new_folder_requested.emit(p))
                folders = self.selected_folders() if path in self.selected_folders() else [path]
                menu.addSeparator()
                ren_f = menu.addAction("Rename folder…\tF2", lambda _=False, p=path: self.rename_folder_requested.emit(p))
                ren_f.setEnabled(len(folders) == 1)
                menu.addAction("Copy to…\tCtrl+Shift+Y", lambda _=False, f=folders: self.transfer_items_requested.emit([], f, False))
                menu.addAction("Move to…\tCtrl+Shift+M", lambda _=False, f=folders: self.transfer_items_requested.emit([], f, True))
                if self.dual:
                    menu.addAction("Copy to the other pane\tCtrl+Alt+Y",
                                   lambda _=False, f=folders: self.other_pane_folders_requested.emit(f, False))
                    menu.addAction("Move to the other pane\tCtrl+Alt+M",
                                   lambda _=False, f=folders: self.other_pane_folders_requested.emit(f, True))
                menu.addAction("Delete folder…\tDel" if len(folders) == 1 else f"Delete {len(folders)} folders…\tDel",
                               lambda _=False, f=folders: self.delete_folders_requested.emit(f))
            if not is_dir and self.library is not None:
                targets = self._targets(path) if path in self.selected_files() else [path]
                menu.addSeparator()
                rm = menu.addMenu("Rating")
                row = StarRow(self.library.get(targets[0])["rating"] if targets else 0)
                wa = QWidgetAction(rm)
                wa.setDefaultWidget(row)
                rm.addAction(wa)
                row.chosen.connect(lambda n, t=targets: self._rate_from_menu(n, t))
                rm.addAction("No rating\tCtrl+0", lambda _=False, t=targets: self.set_rating_selected(0, t))
                cm = menu.addMenu("Colour label")
                for k, label, hexc in COLORS:
                    a = cm.addAction(label, lambda _=False, k=k, t=targets: self.set_color_selected(k, t))
                    px = QPixmap(14, 14)
                    px.fill(QColor(hexc))
                    a.setIcon(QIcon(px))
                cm.addAction("No colour", lambda _=False, t=targets: self.set_color_selected("", t))
                menu.addAction("Tags…\tCtrl+T", lambda _=False, t=targets: self._tags_key(t))
            if not is_dir:
                files = self._targets(path) if path in self.selected_files() else [path]
                n = len(files)
                menu.addSeparator()
                ren = menu.addAction("Rename…\tF2", lambda _=False: self.rename_requested.emit(path))
                ren.setEnabled(n == 1)
                if n >= 2:
                    menu.addAction(f"Batch rename {n} files…\tCtrl+F2",
                                   lambda _=False, f=files: self.batch_rename_requested.emit(self._in_grid_order(f)))
                if n == 2 and not any(self._is_related(f) for f in files):
                    menu.addAction("Compare side by side\tCtrl+K",
                                   lambda _=False, f=files: self.compare_requested.emit(self._in_grid_order(f)))
                elif n == 1 and self.dual and not rel:
                    menu.addAction("Compare with the selected file in the other pane\tCtrl+K",
                                   lambda _=False, f=files: self.compare_requested.emit(list(f)))
                if not rel:
                    menu.addAction("Duplicate here\tCtrl+D", lambda _=False, f=files: self.duplicate_requested.emit(
                        [x for x in f if not self._is_related(x)]))
                menu.addAction("Cut\tCtrl+X", lambda _=False, f=files: self.cut_requested.emit(f))
                menu.addAction("Copy\tCtrl+C", lambda _=False, f=files: self.copy_requested.emit(f))
                if self.dual:
                    menu.addAction("Copy to the other pane\tCtrl+Alt+Y",
                                   lambda _=False, f=files: self.other_pane_requested.emit(f, False))
                    menu.addAction("Move to the other pane\tCtrl+Alt+M",
                                   lambda _=False, f=files: self.other_pane_requested.emit(f, True))
                menu.addAction("Copy to…\tCtrl+Shift+Y", lambda _=False, f=files: self.transfer_requested.emit(f, False))
                menu.addAction("Move to…\tCtrl+Shift+M", lambda _=False, f=files: self.transfer_requested.emit(f, True))
                if not rel:
                    menu.addAction("Refresh thumbnail\tF5", lambda _=False: self.refresh_thumb_requested.emit(path))
        if self.library is not None and self._items:
            self.fill_select_menu(menu.addMenu("Select all with…"))
        mime = QApplication.clipboard().mimeData()
        paste = menu.addAction("Paste\tCtrl+V", lambda _=False: self.paste_requested.emit())
        paste.setEnabled(bool(mime is not None and mime.hasUrls()))
        if item is None:
            menu.addSeparator()
            if self.folder and not self.virtual and os.path.isdir(self.folder):
                menu.addAction("New folder…\tCtrl+Shift+N", lambda _=False: self.new_folder_requested.emit(self.folder))
            if self.folder and not self.virtual and os.path.isdir(self.folder):
                menu.addAction("Search this folder and its sub-folders…", lambda _=False: self.search_subfolders_requested.emit())
                menu.addAction(reveal_label(inside=True), lambda _=False: self.reveal_requested.emit(self.folder, True))
            menu.addAction("Reload the folder\tCtrl+R", lambda _=False: self.reload_requested.emit())
            menu.addAction("Refresh all thumbnails\tF5", lambda _=False: self.refresh_all_requested.emit())
        if item is not None and not is_dir:
            menu.addSeparator()
            files = self._targets(path) if path in self.selected_files() else [path]
            menu.addAction("Delete\tDel" if len(files) == 1 else f"Delete {len(files)} files\tDel",
                           lambda _=False, f=files: self.delete_requested.emit(f))
        menu.exec(self.viewport().mapToGlobal(pos))

    def _activated(self, item: QListWidgetItem):
        path, is_dir = item.data(Qt.UserRole)
        if not is_dir and item.data(ROLE_RELATED):
            self.open_related.emit(path)
            return
        (self.open_folder if is_dir else self.open_asset).emit(path)
