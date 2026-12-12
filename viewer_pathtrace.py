"""Path-traced view: the model drawn by a ray tracer on an NVIDIA RTX card (Mitsuba 3 / OptiX), as an optional extra.

While it is on, a picture from the ray tracer covers the 3D view. It is rough but quick while you orbit (the OptiX denoiser
cleans it up) and refines on its own when you stop, up to 512 samples per pixel. The ordinary view is still running underneath,
so orbit, pan and zoom work as always; the part highlight is hidden until you switch it off. Measure markers, size labels and pins
are drawn over the picture (pt_overlay).
Esc or the same menu item returns to the normal view."""
from __future__ import annotations

import time

import os
import numpy as np
from PySide6.QtCore import QEventLoop, QTimer, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QLabel

from formats import _mapper_data, uv_v_down
import ground_material
import pt_core
from viewer_helpers import PT_FLOOR_DROP
from pt_core import PtMesh, ProgressiveImage
from pt_overlay import MARK_COLS, paint_items
from environment import frame_to_world, hemisphere_envmap, mitsuba_envmap, sky_view


def texture_array(tex, cache=None):
    """A vtkTexture's image as an H x W x 3 uint8 array in picture order (top row first), or None."""
    if tex is None:
        return None
    if cache is not None and id(tex) in cache:
        return cache[id(tex)][1]
    arr = _texture_array(tex)
    if cache is not None:
        cache[id(tex)] = (tex, arr)                              # keeps the texture alive so its id stays its own
    return arr


def _texture_array(tex):
    try:
        from vtkmodules.util import numpy_support
        img = tex.GetInput() or tex.GetInputDataObject(0, 0)
        w, h, _ = img.GetDimensions()
        sc = img.GetPointData().GetScalars()
        arr = numpy_support.vtk_to_numpy(sc).reshape(h, w, sc.GetNumberOfComponents())
        if arr.dtype != np.uint8:
            arr = np.clip(arr, 0, 255).astype(np.uint8)
        if arr.shape[2] == 1:
            arr = np.repeat(arr, 3, 2)
        return np.ascontiguousarray(arr[::-1, :, :3])          # VTK rows run bottom to top
    except Exception:
        return None


def texture_alpha(tex):
    """The alpha channel of a vtkTexture's image as an H x W uint8 array in picture order (top row first), or None when the
    image has no alpha channel or is (almost) fully opaque."""
    try:
        from vtkmodules.util import numpy_support
        img = tex.GetInput() or tex.GetInputDataObject(0, 0)
        w, h, _ = img.GetDimensions()
        sc = img.GetPointData().GetScalars()
        if sc.GetNumberOfComponents() != 4:
            return None
        arr = numpy_support.vtk_to_numpy(sc).reshape(h, w, 4)
        if arr.dtype != np.uint8:
            return None
        a = arr[..., 3]
        if float(np.mean(a < 250)) < 0.01:
            return None
        return np.ascontiguousarray(sharpen_alpha(a[::-1]))
    except Exception:
        return None


def sharpen_alpha(a: np.ndarray) -> np.ndarray:
    """Make a blended picture's soft edge firmer: below about a quarter coverage nothing is drawn, above about three quarters it
    is solid. The faint, pale strands at the fringe's edge otherwise add up, over its many layers, to a bright grey band."""
    if os.environ.get("GLEEK_PT_HARD_ALPHA"):                     # a test switch: no partial transparency at all
        return np.where(np.asarray(a) > 127, 255, 0).astype(np.uint8)
    x = np.clip((np.asarray(a, np.float32) / 255.0 - 0.25) / 0.5, 0.0, 1.0)
    return (x * x * (3.0 - 2.0 * x) * 255.0 + 0.5).astype(np.uint8)


def mesh_from_actor(a, respect_transparency: bool = True, cache=None) -> PtMesh | None:
    """One actor as a PtMesh (geometry in the part's own coordinates, its matrix, its material), or None if it has no surface."""
    from vtkmodules.util import numpy_support
    from vtkmodules.vtkFiltersCore import vtkTriangleFilter
    m = a.GetMapper()
    pd = _mapper_data(m) if m is not None else None
    if pd is None or pd.GetNumberOfPoints() == 0 or pd.GetNumberOfPolys() + pd.GetNumberOfStrips() == 0:
        return None
    tri = vtkTriangleFilter()
    tri.SetInputData(pd)
    tri.PassVertsOff()
    tri.PassLinesOff()
    tri.Update()
    out = tri.GetOutput()
    conn = out.GetPolys().GetConnectivityArray()
    faces = numpy_support.vtk_to_numpy(conn).reshape(-1, 3).astype(np.int64)
    if len(faces) == 0:
        return None
    verts = numpy_support.vtk_to_numpy(out.GetPoints().GetData()).astype(np.float32)
    nrm = out.GetPointData().GetNormals()
    uvs = out.GetPointData().GetTCoords()
    nrm_a = None if nrm is None else numpy_support.vtk_to_numpy(nrm).astype(np.float32)
    uv_a = None if uvs is None else numpy_support.vtk_to_numpy(uvs).astype(np.float32)
    if uv_a is not None and not uv_v_down(pd):
        uv_a[:, 1] = 1.0 - uv_a[:, 1]                    # OBJ, PLY and the rest run V up; the path tracer takes glTF's V down
    if nrm_a is not None:
        nrm_a = pt_core.repair_normals(verts, faces, nrm_a)          # a vertex with no usable normal would shade black
    keep = None
    used = np.zeros(len(verts), bool)
    used[faces.reshape(-1)] = True
    if not used.all():                                   # the importer gives every part of an OBJ the whole point list: keep only the points this part uses
        keep = used
        remap = np.cumsum(used) - 1
        verts = verts[used]
        nrm_a = None if nrm_a is None else nrm_a[used]
        uv_a = None if uv_a is None else uv_a[used]
        faces = remap[faces]
    vcol = None
    try:
        if m.GetScalarVisibility() and a.GetTexture() is None and a.GetProperty().GetTexture("albedoTex") is None:
            cell = m.GetScalarMode() == 2                                               # VTK_SCALAR_MODE_USE_CELL_DATA
            arr = out.GetCellData().GetScalars() if cell else out.GetPointData().GetScalars()
            c = pt_core.colours_to_u8(numpy_support.vtk_to_numpy(arr)) if arr is not None else None    # 8-bit, 16-bit or float colours (a glTF COLOR_0 is floats)
            if c is not None:
                if cell and len(c) == len(faces):                                      # a colour per face: give every face its own corners
                    verts, nrm_a, uv_a = verts[faces.reshape(-1)], None if nrm_a is None else nrm_a[faces.reshape(-1)], None if uv_a is None else uv_a[faces.reshape(-1)]
                    faces = np.arange(len(verts), dtype=np.int64).reshape(-1, 3)
                    vcol = np.repeat(c, 3, axis=0)
                elif not cell and keep is not None and len(c) == len(keep):
                    vcol = c[keep]
                elif not cell and len(c) == len(verts):
                    vcol = c
    except Exception:
        vcol = None
    mat = a.GetMatrix()
    p = a.GetProperty()
    albedo = p.GetTexture("albedoTex") or a.GetTexture()
    r, g, b = p.GetColor()
    pbr = getattr(a, "_pbr", None) or (0.0, 0.5)
    if getattr(a, "_pt_unmetal", False):
        pbr = (0.0, pbr[1])
    flat = getattr(a, "_emis_flat", None)
    em = p.GetTexture("emissiveTex")
    try:
        efac = tuple(float(x) for x in p.GetEmissiveFactor())          # glTF emissiveFactor: the map's strength
    except Exception:
        efac = None
    # see-through parts: the material's own transparency (the app starts a part solid when 'Respect transparency' is off)
    t = getattr(a, "_tr", None)
    see = bool(respect_transparency and t is not None and getattr(t, "has_effect", False))
    op = (float(getattr(a, "_glass_op", 1.0)) if getattr(a, "_glass", False) else float(p.GetOpacity())) if see else 1.0
    cut = bool(see and getattr(t, "cutout", False))
    alpha = None
    try:
        tex0 = a.GetTexture() or albedo
        if see and tex0 is not None and t.layers and any(o is tex0 for o in t.layers[0][1]):
            w, h, _ = tex0.GetInput().GetDimensions()
            orig = np.asarray(t.layers[0][3])
            if orig.size == w * h and (cut or float(np.mean(orig < 250)) >= 0.01):
                alpha = np.ascontiguousarray(orig.reshape(h, w)[::-1])
    except Exception:
        alpha = None
    if alpha is None and respect_transparency and albedo is not None and getattr(a, "_alpha_mode", None) in ("BLEND", "MASK"):
        # a glTF PBR part keeps its colour picture as a property texture, not the actor's own, so the lookup above misses
        # it: take the picture's own alpha channel (fringes, leaves, lace)
        alpha = texture_alpha(albedo)
    if os.environ.get("GLEEK_PT_TIMING"):
        try:
            comps = albedo.GetInput().GetPointData().GetScalars().GetNumberOfComponents() if albedo is not None else None
        except Exception:
            comps = "?"
        pt_core.tlog(f"part {getattr(a, '_gk_name', '') or getattr(a, '_name', '')}: alpha_mode={getattr(a, '_alpha_mode', None)}, see={see}, "
                     f"albedo components={comps}, alpha map={'yes' if alpha is not None else 'no'}, opacity={op:.2f}")
    glass = bool(see and not cut and alpha is None and op < 0.99)
    return pt_core.glow_both_sides(PtMesh(
        name=str(getattr(a, "_gk_name", "") or ""), verts=verts, faces=faces,
        normals=nrm_a, uv=uv_a, vcol=vcol, uv_xf=getattr(a, "_uv_xf", None), uv_wrap=getattr(a, "_uv_wrap", None), specular=float(getattr(a, "_specular", 1.0)),
        matrix=np.array([[mat.GetElement(i, j) for j in range(4)] for i in range(4)], np.float64),
        base_rgb=(float(r), float(g), float(b)) if albedo is None else (1.0, 1.0, 1.0),
        # the shaded view multiplies the colour map by the part's colour
        base_tex=(pt_core.tint_texture(texture_array(albedo, cache), (r, g, b)) if albedo is not None else None),
        rough=float(pbr[1]), metal=float(pbr[0]),
        orm_k=(tuple(float(x) for x in getattr(a, "_pbr_map", None)) if getattr(a, "_pbr_map", None) else None),
        orm_tex=texture_array(p.GetTexture("materialTex"), cache), normal_tex=texture_array(p.GetTexture("normalTex"), cache),
        emissive_tex=pt_core.bake_emission(texture_array(em, cache), efac, alpha, op) if em is not None else None,
        emissive_rgb=tuple(flat) if (em is None and flat) else None,
        opacity=op, alpha_tex=alpha, glass=glass,
        two_sided=bool(getattr(a, "_plain", False) or getattr(a, "_double_sided", False)),   # no materials (CAD, STL, PLY): faces may point either way; glTF doubleSided: an open end shows the inside. Either way a back face must not go black
        coat=float((getattr(a, "_coat", None) or (0.0, 0.1))[0]), coat_rough=float((getattr(a, "_coat", None) or (0.0, 0.1))[1]),
        glass_closed=bool(glass and pt_core.is_closed(verts, faces))))


class _PicLabel(QLabel):
    """The ray-traced picture. It sits over the 3D view, so it passes every mouse event on to the view underneath
    (orbit, pan, zoom, picking) instead of swallowing them."""

    def __init__(self, parent, target, items=None, dim=None):
        super().__init__(parent)
        self._target = target
        self._items = items                          # callable: what to draw over the picture (pins, measure points)
        self._dim = dim                              # callable: the shape whose outside is darkened (the Animation tab's frame guide), or None
        self.setMouseTracking(True)
        self.setScaledContents(True)

    def _paint_dim(self):
        try:
            ratio = self._dim() if self._dim is not None else None
        except Exception:
            return
        if not ratio:
            return
        import turntable as T
        p = QPainter(self)
        try:
            for x, y, w, h in T.dim_rects(self.width(), self.height(), ratio):
                p.fillRect(x, y, w, h, QColor(0, 0, 0, 128))
        finally:
            p.end()

    def paintEvent(self, ev):
        super().paintEvent(ev)
        self._paint_dim()
        if self._items is None:
            return
        try:
            items = self._items()
        except Exception:
            return
        if items:
            p = QPainter(self)
            try:
                paint_items(p, items)
            finally:
                p.end()

    def _pass(self, ev):
        QApplication.sendEvent(self._target, ev)
        ev.accept()

    mousePressEvent = mouseReleaseEvent = mouseMoveEvent = mouseDoubleClickEvent = wheelEvent = _pass


class PathTraceMixin:
    """Methods of Viewer: the path-traced view."""

    def _pt_init(self):
        self.pt_on = False
        self._pt = None                             # the PathTracer
        self._pt_label = None
        self._pt_sig = None
        self._pt_lsig = None
        self._pt_key = None
        self._pt_moving_until = 0.0
        k = str(self.settings.value("pt_quality", pt_core.PT_QUALITY_DEFAULT))
        self.pt_quality = k if k in pt_core.PT_QUALITY else pt_core.PT_QUALITY_DEFAULT
        q = pt_core.PT_QUALITY[self.pt_quality]
        self._pt_prog = ProgressiveImage(q["spp"], q["batch"])
        self.pt_denoise = str(self.settings.value("pt_denoise", "true")).lower() not in ("false", "0", "no")
        self._pt_dn_told = False
        self._pt_capturing = False
        self._pt_last = None                        # the latest linear picture (to redo exposure and tone without rendering)
        self._pt_plan = None
        self._pt_post = None
        self._pt_timer = QTimer(self)
        self._pt_timer.setInterval(15)
        self._pt_timer.timeout.connect(self._pt_tick)
        self._pt_build_quality_menu()

    # ----- quality levels
    def _pt_build_quality_menu(self):
        from PySide6.QtGui import QAction, QActionGroup
        from PySide6.QtWidgets import QMenu
        self.m_ptq = QMenu("Path-traced quality", self)
        self.m_ptq.setToolTip("How many samples per pixel the path-traced view refines to when you stop, and how small it draws while you move. "
                              "Draft keeps a slower card responsive; Best gives the cleanest picture. The same sample counts as the turntable export.")
        grp = QActionGroup(self.m_ptq)
        self._pt_q_actions = {}
        for k, q in pt_core.PT_QUALITY.items():
            a = QAction(f"{q['label']}  ({q['spp']} samples)", self.m_ptq, checkable=True)
            a.setChecked(k == self.pt_quality)
            a.triggered.connect(lambda _=False, k=k: self.set_pt_quality(k))
            grp.addAction(a)
            self.m_ptq.addAction(a)
            self._pt_q_actions[k] = a
        self.m_ptq.addSeparator()
        self.act_ptdn = QAction("Denoise (OptiX AI denoiser)\tN", self.m_ptq, checkable=True)
        self.act_ptdn.setChecked(self.pt_denoise)
        self.act_ptdn.setToolTip("Smooths the grain of a rough picture. Turn it off to see the raw samples, or if it makes fine detail look soft.")
        self.act_ptdn.toggled.connect(self.set_pt_denoise)
        self.m_ptq.addAction(self.act_ptdn)

    def toggle_pt_denoise(self):
        """The N key: denoiser on or off while the path-traced view is showing."""
        if not self.pt_on:
            self.message.emit("The denoiser is part of the path-traced view: press F9 to turn that on first")
            return
        self.act_ptdn.toggle()

    def set_pt_denoise(self, on: bool):
        self.pt_denoise = bool(on)
        try:
            self.settings.setValue("pt_denoise", "true" if on else "false")
        except Exception:
            pass
        a = getattr(self, "act_ptdn", None)
        if a is not None and a.isChecked() != self.pt_denoise:
            a.setChecked(self.pt_denoise)
        self._pt_prog.reset()                                  # start refining again so the change shows
        self._pt_key = None
        if getattr(self, "pt_on", False):
            self.message.emit("Path-traced denoiser " + ("on" if on else "off"))

    def _pt_render(self, params, spp, seed, depth=None):
        """Render with the bounce limit only when there is one (keeps tracers without the option working)."""
        return self._pt.render(params, spp, seed, depth) if depth else self._pt.render(params, spp, seed)

    def _pt_den(self, arr):
        """The denoised picture, or the picture itself when the denoiser is switched off or cannot run (said once)."""
        if not self.pt_denoise or self._pt is None:
            return arr
        out = self._pt.denoise(arr)
        if getattr(self._pt, "denoise_ok", True) is False and not self._pt_dn_told:
            self._pt_dn_told = True
            why = getattr(self._pt, "denoise_error", "") or "OptiX is not available"
            self.message.emit(f"The denoiser could not run, so the picture stays grainy: {why}")
        return out

    def set_pt_quality(self, key: str):
        """Choose a quality level for the path-traced view; it takes effect at once (the picture starts refining again)."""
        if key not in pt_core.PT_QUALITY:
            return
        self.pt_quality = key
        try:
            self.settings.setValue("pt_quality", key)
        except Exception:
            pass
        q = pt_core.PT_QUALITY[key]
        self._pt_prog.max_spp, self._pt_prog.max_batch = q["spp"], q["batch"]
        self._pt_prog.reset()                                  # the picture size changes with the level
        self._pt_key = None
        a = getattr(self, "_pt_q_actions", {}).get(key)
        if a is not None and not a.isChecked():
            a.setChecked(True)
        if self.pt_on:
            self.message.emit(f"Path-traced quality: {q['label']} ({q['spp']} samples)")

    # ----- switching it on and off
    def toggle_pathtrace(self):
        self.set_pathtrace(not self.pt_on)

    def set_pathtrace(self, on: bool):
        on = bool(on)
        if on == self.pt_on:
            return
        if on:
            if not self.actors:
                self.message.emit("Open a model first")
                return self._pt_sync_action(False)
            if self._split_visible() or self.split_on:
                self.message.emit("The path-traced view is for a single view: close the split first")
                return self._pt_sync_action(False)
            import pt_backend
            ok, why = pt_backend.probe()
            if not ok:
                self.message.emit(why)
                return self._pt_sync_action(False)
            if self.renderer.GetActiveCamera().GetParallelProjection():
                self.message.emit("The path-traced view needs perspective (turn off the orthographic camera first)")
                return self._pt_sync_action(False)
            self.message.emit("Preparing the path tracer…")
            self.repaint()
            if not self._pt_build():
                return self._pt_sync_action(False)
            if self._pt_label is None:
                self._pt_label = _PicLabel(self.stage, self.vtk_widget, self.annotation_items, self.guide_dim_ratio)
            self.pt_on = True
            self._pt_place()
            self._pt_label.show()
            self._pt_key = None
            self._pt_timer.start()
            self._pt_sync_action(True)
            self.message.emit("Path-traced view on (Esc or the same menu item to leave)")
            self._pt_env_off = None
            self._pt_env_note()
            self.animation_context_changed.emit()
        else:
            self.pt_on = False
            self._pt_timer.stop()
            if self._pt_label is not None:
                self._pt_label.hide()
            self._pt_free()
            self._pt_last = None
            self._pt_sync_action(False)
            self.message.emit("Path-traced view off")
            self.animation_context_changed.emit()

    def _pt_env_note(self):
        """Say, when the Environment panel is switched off, what lights the path-traced view instead (once per change)."""
        off = not bool(self.env.get("enabled", True))
        if off == getattr(self, "_pt_env_off", None):
            return
        self._pt_env_off = off
        if off:
            self.message.emit("Environment is off: the path-traced view is lit by the default sky, with no sun or floor shadows")

    def _pt_sync_action(self, on: bool):
        act = getattr(self, "act_pt", None)
        if act is not None and act.isChecked() != on:
            act.blockSignals(True)
            act.setChecked(on)
            act.blockSignals(False)
            for fn in list(getattr(self, "_shot_listeners", [])):          # the Scene panel's checkbox follows
                try:
                    fn()
                except Exception:
                    pass

    def _pt_free(self):
        if self._pt is not None:
            try:
                self._pt.close()
            except Exception:
                pass
        self._pt, self._pt_sig, self._pt_rig = None, None, None

    def _pt_place(self):
        if self._pt_label is not None:
            self._pt_label.setGeometry(self.vtk_widget.geometry())
            self._pt_label.raise_()
            self._place_hud()                       # the buttons and info stay above the picture
            for w in (getattr(self, "info_panel", None), getattr(self, "overlay", None)):
                if w is not None and w.isVisible():
                    w.raise_()

    # ----- building the scene
    def _pt_light_signature(self):
        """What the light of the scene depends on: the sky and the sun. These change in place, without reloading the parts."""
        keys = ("enabled", "lighting", "pbr", "pano_light", "ambient", "sun_az", "sun_el", "sun_int", "yaw")
        return (self._pano_path, self.up_axis, tuple(str(self.env.get(k)) for k in keys),
                tuple(tuple(self.env.get(k, ())) for k in ("sky", "equator", "ground", "sun_color")))

    def _pt_signature(self):
        """What the parts of the scene depend on (the parts, the cut, the floor); a change rebuilds the scene."""
        keys = ("enabled", "skybox", "floor", "floor_size", "floor_material", "floor_rough", "floor_reflect", "floor_color")
        sig = [self.up_axis, tuple(str(self.env.get(k)) for k in keys), round(float(getattr(self, "floor_offset", 0.0)), 6),
               (bool(getattr(self, "section_on", False)), int(getattr(self, "section_axis", 0)),
                round(float(getattr(self, "section_pos", 0.5)), 4), bool(getattr(self, "section_flip", False))),
               ]
        for a in self.actors:
            m = a.GetMapper()
            pd = _mapper_data(m) if m is not None else None
            sig.append((id(a), a.GetVisibility(), a.GetMTime(), 0 if pd is None else pd.GetMTime()))
        return tuple(sig)

    def _pt_lighting(self):
        """(plan, sky picture, sun) from the Environment panel, in the form the path tracer takes."""
        self._ensure_pano()
        plan = pt_core.plan_lighting(self.env, self._pano is not None)
        amb = plan["ambient"]
        if plan["source"] == "pano":
            img = pt_core.srgb_decode(np.clip(mitsuba_envmap(self._pano["disp"], self.up_axis, float(self.env.get("yaw", 0.0))) * amb, 0, None))
        else:
            img = pt_core.srgb_decode(hemisphere_envmap(self.env, self.up_axis, amb))
        sun = None
        if plan["sun"]:
            to_sun = frame_to_world(self._sun_frame_dir(), self.up_axis)
            k = float(self.env["sun_int"])
            rgb = np.pi * pt_core.srgb_decode(np.array(self.env["sun_color"], np.float32) * k)        # a Lambert surface then returns albedo x colour x intensity
            sun = {"direction": [-float(x) for x in to_sun], "rgb": rgb}
        return plan, img, sun

    def _pt_cut(self, meshes):
        """The Measure panel's cross-section applied to the parts the path tracer gets."""
        self._pt_outline = None
        if not (getattr(self, "section_on", False) and self.actors):
            return meshes
        try:
            lo, hi = self._model_bounds()
            o, n = pt_core.section_plane(lo, hi, int(self.section_axis), float(self.section_pos), bool(self.section_flip))
            self._pt_outline = (o, n, pt_core.section_segments(meshes, o, n))
            cut = [c for c in (pt_core.clip_mesh(m, o, n) for m in meshes) if c is not None]
        except Exception:
            return meshes
        if not cut:
            self.message.emit("The cross-section removes every part")
            return meshes
        return cut

    def _pt_build(self, rig: bool = False) -> bool:
        """Read the parts into a new scene. With `rig` the parts stay separate shapes (no merging by material) and the build
        remembers where each stood, so pt_rig_move can shift them in place afterwards (an animation of moving parts)."""
        import pt_backend
        self._pt_free()
        t0 = pt_core.tlog("build: start")
        self._pt_first_done = False
        meshes, owners = [], []
        tex_cache = {}                                   # parts that share a texture convert it once
        for ai, a in enumerate(self.actors):
            if not a.GetVisibility():
                continue
            try:
                pm = mesh_from_actor(a, bool(self.transparent), tex_cache)
            except Exception:
                pm = None
            if pm is not None:
                meshes.append(pm)
                owners.append(ai)
        if not meshes:
            self.message.emit("Nothing to draw: every part is hidden")
            return False
        t0 = pt_core.tlog(f"build: {len(meshes)} parts read", t0)
        if rig:
            rig_info = {"owners": owners, "frames": [self._actor_frame(self.actors[i]) for i in owners], "floor": None}
        else:
            rig_info = None
            meshes = pt_core.merge_same_material(self._pt_cut(meshes))
        t0 = pt_core.tlog(f"build: cut and merge, {len(meshes)} mesh(es) left", t0)
        plan, img, sun = self._pt_lighting()
        self._pt_env = img
        if plan["floor"]:
            fl = self._pt_floor()
            if fl is not None:
                if rig_info is not None:
                    rig_info["floor"] = (len(meshes), self._mesh_centre(fl))
                meshes.append(fl)
        try:
            self._pt_has_glass = any(m.glass for m in meshes)
            self._pt = pt_backend.create_tracer(meshes, env_image=img, env_rgb=(0.8, 0.8, 0.8), sun=sun)
            pt_core.tlog("build: path tracer created", t0)
        except Exception as e:
            self.message.emit(f"The path tracer could not start: {str(e)[:160]}")
            self._pt = None
            return False
        self._pt_plan = plan
        self._pt_rig = rig_info
        self._pt_sig = self._pt_signature()
        self._pt_lsig = self._pt_light_signature()
        if self.pt_on:
            self._pt_env_note()                                  # a rebuild after the Environment panel was switched
        self._pt_prog.reset()
        return True

    @staticmethod
    def _actor_frame(a):
        """(3x3 linear part, translation) of the matrix the path tracer is given for this part."""
        m = a.GetMatrix()
        mat = np.array([[m.GetElement(r, c) for c in range(4)] for r in range(4)], float)
        return mat[:3, :3].copy(), mat[:3, 3].copy()

    @staticmethod
    def _mesh_centre(pm):
        mat = np.asarray(pm.matrix, float)
        return (np.asarray(pm.verts, float) @ mat[:3, :3].T + mat[:3, 3]).mean(0)

    def pt_rig_ok(self) -> bool:
        """Can the parts be moved inside the path tracer's scene (rather than reading the model again for each picture)?
        Not with the cross-section on, or where an exploded part has been cut into pieces that each move on their own."""
        if getattr(self, "section_on", False) or self._pt is None or not hasattr(self._pt, "move_parts"):
            return False
        if any((getattr(a, "_xg", None) or {}).get("moved") for a in self.actors):
            return False
        try:
            return not (self._explode_splitting() and any(self._split_info(a) is not None for a in self.actors))
        except Exception:
            return False

    def pt_rig_build(self) -> bool:
        """(Re)build the scene so parts can be moved in place. Returns whether that is possible (the scene is built either way)."""
        ok = self.pt_rig_ok()
        if not self._pt_build(rig=ok):
            raise RuntimeError("the path tracer could not follow the moving parts")
        return bool(ok and self._pt_rig is not None and hasattr(self._pt, "move_parts"))

    def pt_rig_move(self) -> bool:
        """Put the path-traced parts where the viewport has them now, without reading them again. False when that cannot be done
        (the caller then builds the scene afresh)."""
        r = getattr(self, "_pt_rig", None)
        if not r or self._pt is None:
            return False
        try:
            deltas = {}
            for k, (ai, (lin0, t0)) in enumerate(zip(r["owners"], r["frames"])):
                lin, t = self._actor_frame(self.actors[ai])
                if not np.allclose(lin, lin0, atol=1e-9):
                    return False
                deltas[k] = tuple(t - t0)
            if r["floor"] is not None:                                    # the ground follows the lowest part
                fi, c0 = r["floor"]
                fl = self._pt_floor()
                if fl is None:
                    return False
                deltas[fi] = tuple(self._mesh_centre(fl) - c0)
            self._pt.move_parts(deltas)
        except Exception:
            return False
        self._pt_sig = self._pt_signature()
        self._pt_prog.reset()
        return True

    def _pt_apply_light(self, lsig) -> bool:
        """The sky or sun changed: give the scene the new light without reading the parts again (or, where the renderer cannot,
        by loading the scene again with the same part files)."""
        try:
            plan, img, sun = self._pt_lighting()
            setter = getattr(self._pt, "set_light", None) or self._pt.relight
            setter(img, (0.8, 0.8, 0.8), sun)
            self._pt_env, self._pt_plan = img, plan
        except Exception:
            return self._pt_build()                                  # the light could not be changed: start the scene afresh
        self._pt_lsig = lsig
        self._pt_env_note()
        self._pt_prog.reset()
        self._pt_moving_until = time.monotonic() + pt_core.MOVING_SECONDS   # a quick small picture first
        return True

    # ----- the render loop
    def _pt_tick(self):
        if not self.pt_on or self._pt is None or self._pt_capturing or getattr(self, "_pt_hold", False):
            return
        if not self.actors:
            return self.set_pathtrace(False)
        sig = self._pt_signature()
        now = time.monotonic()
        if sig != self._pt_sig:                                  # a part was hidden, moved or changed, or the environment
            if sig != getattr(self, "_pt_pending", None):        # still changing (a slider being dragged): wait until it settles
                self._pt_pending, self._pt_pending_t = sig, now
                return
            if now - self._pt_pending_t < 0.25:
                return
            if not self._pt_build():
                return self.set_pathtrace(False)
            self._pt_key = None
        else:
            lsig = self._pt_light_signature()
            if lsig != getattr(self, "_pt_lsig", None):
                if not getattr(self._pt, "fast_light", False):       # a reload: wait for a slider to settle (a change in place does not)
                    if lsig != getattr(self, "_pt_lpending", None):
                        self._pt_lpending, self._pt_lpending_t = lsig, now
                        return
                    if now - self._pt_lpending_t < 0.15:
                        return
                if not self._pt_apply_light(lsig):
                    return self.set_pathtrace(False)
        if self._pt_last is not None and self._pt_post_key() != self._pt_post:       # exposure, tone curve or background changed
            self._pt_show(self._pt_last)
        cam = self.renderer.GetActiveCamera()
        if cam.GetParallelProjection():
            self.message.emit("The path-traced view needs perspective")
            return self.set_pathtrace(False)
        dpr = float(self.devicePixelRatioF())
        W, H = int(self.vtk_widget.width() * dpr), int(self.vtk_widget.height() * dpr)
        if W < 16 or H < 16:
            return
        pos, foc, up, fov = cam.GetPosition(), cam.GetFocalPoint(), cam.GetViewUp(), cam.GetViewAngle()
        key = pt_core.camera_key(pos, foc, up, fov, False, W, H)
        now = time.monotonic()
        if key != self._pt_key:
            self._pt_key = key
            self._pt_prog.reset()
            self._pt_moving_until = now + pt_core.MOVING_SECONDS
            self._pt_place()
        try:
            q = pt_core.PT_QUALITY[self.pt_quality]
            if now < self._pt_moving_until:                       # moving: small, noisy, denoised
                w, h = pt_core.render_size(W, H, q["move_scale"])
                _t = pt_core.tlog("render: quick picture") if not getattr(self, "_pt_first_done", False) else None
                img = self._pt_render(pt_core.camera_params(pos, foc, up, fov, w, h), q["move_spp"], int(now * 1000) & 0xFFFF, pt_core.live_depth(q))
                if _t is not None:
                    _t = pt_core.tlog("render: first quick picture rendered", _t)
                self._pt_show(self._pt_den(pt_core.despeckle(img)))
                if _t is not None:
                    pt_core.tlog("render: denoised and shown", _t)
                    self._pt_first_done = True
                return
            prog = self._pt_prog
            if prog.done():
                return
            w, h = pt_core.render_size(W, H, q["scale"])
            n = prog.next_batch()
            img = self._pt_render(pt_core.camera_params(pos, foc, up, fov, w, h), n, prog.spp + 1, pt_core.live_depth(q))
            prog.add(pt_core.despeckle(img), n)
            mean = pt_core.final_clean(prog.mean())
            den = self._pt_den(mean)
            # early on the denoised picture; later only where grain is left (shadows seen through glass), so detail stays
            self._pt_show(den if prog.spp < 256 or den is mean else pt_core.blend_denoised(mean, den))
            if prog.done():
                tail = "  ·  Environment is off: default sky, no sun" if not bool(self.env.get("enabled", True)) else ""
                self.message.emit(f"Path-traced ({q['label']}): {prog.spp} samples{tail}")
        except Exception as e:
            self.message.emit(f"The path tracer stopped: {str(e)[:160]}")
            self.set_pathtrace(False)

    def _pt_floor(self):
        """The ground plane of the Environment panel as a sheet the path tracer can light and shade."""
        try:
            self._sync_floor()
            fl = getattr(self, "_floor", None)
            if fl is None or not getattr(self, "_floor_added", False):
                return None
            from vtkmodules.util import numpy_support
            pd = _mapper_data(fl.GetMapper())
            pts = numpy_support.vtk_to_numpy(pd.GetPoints().GetData()).astype(np.float32)
            if len(pts) != 4:
                return None
            c = pts.mean(0).astype(np.float64)
            try:                                                    # the ray tracer has no grid or blob to clear: sit almost on the ground
                vax = 2 if self.up_axis == "Z" else 1
                lo_, hi_ = self._model_bounds()
                c[vax] = float(self._floor_ground) - PT_FLOOR_DROP * float((np.asarray(hi_) - np.asarray(lo_)).max())
            except Exception:
                pass
            e1, e2 = (pts[1] - pts[0]).astype(np.float64), (pts[2] - pts[0]).astype(np.float64)
            half = float(np.linalg.norm(pts - c, axis=1).mean())                    # how far the normal view's floor reaches
            try:
                lo, hi = self._model_bounds()
                r_model = 0.5 * float(np.linalg.norm(np.asarray(hi, float) - np.asarray(lo, float)))
            except Exception:
                r_model = 0.0
            radius = max(3.0 * half, 8.0 * r_model)                                 # well past the picture, then a soft rim
            return pt_core.floor_disc(c, np.cross(e1, e2), e1, radius, tuple(self._floor_color()), **ground_material.pt_params(self.env))
        except Exception:
            return None

    def _pt_post_key(self):
        plan = pt_core.plan_lighting(self.env, self._pano is not None)
        return (plan["ev"], plan["tone"], tuple(self.renderer.GetBackground()), tuple(self.renderer.GetBackground2()),
                bool(self.renderer.GetGradientBackground()), bool(plan["show_sky"]), round(float(self.env.get("sky_blur", 0.0)), 3),
                round(float(self.env.get("yaw", 0.0)), 3))

    def _pt_backdrop(self, plan: dict, cam: dict):
        """For a picture size and camera: (what the renderer's own environment shows in each pixel, in linear light; the
        panorama as the sky behind the model in display colours, or None). The second is read straight from the panorama at the
        picture's own resolution, not from the smaller picture the lighting uses, and is softened by *Sky blur*. Cached."""
        env = getattr(self, "_pt_env", None)
        want_sky = bool(plan["show_sky"] and self._pano is not None)
        key = (id(env), want_sky, self._pano_path, self.up_axis, round(float(self.env.get("yaw", 0.0)), 3),
               round(float(self.env.get("sky_blur", 0.0)), 3), round(plan["ambient"], 3), round(plan["ev"], 3), str(plan["tone"]),
               pt_core.camera_key(cam["origin"], cam["target"], cam["up"], cam["fov_y"], False, cam["w"], cam["h"]))
        hit = getattr(self, "_pt_backdrop_cache", None)
        if hit is not None and hit[0] == key:
            return hit[1], hit[2]
        h = int(cam["h"])
        envs, skies = [], []
        for r0 in range(0, h, 256):                                  # strips keep the memory use small on a big screenshot
            d = pt_core.camera_dirs(cam, (r0, min(h, r0 + 256)))
            envs.append(pt_core.env_lookup(env, d) if env is not None else np.zeros(d.shape, np.float32))
            if want_sky:
                skies.append(sky_view(self._pano["disp"], self.up_axis, float(self.env.get("yaw", 0.0)), d,
                                      float(self.env.get("sky_blur", 0.0))))
        e_lin = np.concatenate(envs, 0)
        sky = None
        if want_sky:
            lin = pt_core.srgb_decode(np.clip(np.concatenate(skies, 0) * plan["ambient"], 0.0, None))
            sky = pt_core.to_display(lin, plan["ev"], plan["tone"])
        self._pt_backdrop_cache = (key, e_lin, sky)
        return e_lin, sky

    def _pt_finish(self, lin: np.ndarray, plan: dict, cam: dict, keep_alpha: bool = False):
        """A linear picture (rgb + coverage) as display colours: the model's own colour (the renderer's sky taken out where the
        model only partly covers a pixel), exposure and tone curve, then laid over the panorama sky or the view's background.
        With keep_alpha the model is left on its own, as (colour, coverage), for a transparent background."""
        a = np.clip(lin[..., 3], 0.0, 1.0)
        e_lin, sky = self._pt_backdrop(plan, cam)
        disp = pt_core.to_display(pt_core.unpremultiply(lin[..., :3], a, e_lin), plan["ev"], plan["tone"])
        if keep_alpha:
            return disp, a
        if sky is not None:
            out = pt_core.composite_over(disp, a, sky)
        else:
            bottom = self.renderer.GetBackground()
            top = self.renderer.GetBackground2() if self.renderer.GetGradientBackground() else bottom
            out = pt_core.composite_background(disp, a, bottom, top)
        return self._pt_draw_outline(out, cam), a

    def _pt_draw_outline(self, disp: np.ndarray, cam: dict) -> np.ndarray:
        """The yellow line where the cross-section cuts the model, as in the normal view. Drawn only when the camera looks at
        the cut face (from the removed side): from the other side the plane is behind the model and the line would show through."""
        ol = getattr(self, "_pt_outline", None)
        if not ol or not getattr(self, "section_on", False):
            return disp
        try:
            o, n, segs = ol
            if float((np.asarray(cam["origin"], float) - o) @ n) >= 0.0:
                return disp
            return pt_core.draw_segments(disp, segs, cam, radius=1 if max(disp.shape[:2]) <= 1600 else 2)
        except Exception:
            return disp

    def _pt_show(self, lin: np.ndarray):
        """Finish a linear picture the way the shaded view does (exposure, tone curve) and lay it over the background."""
        self._pt_last, self._pt_post = lin, self._pt_post_key()
        plan = pt_core.plan_lighting(self.env, self._pano is not None)
        if lin.shape[2] > 3:
            cam = self.renderer.GetActiveCamera()
            h, w = lin.shape[:2]
            params = pt_core.camera_params(cam.GetPosition(), cam.GetFocalPoint(), cam.GetViewUp(), cam.GetViewAngle(), w, h)
            disp, _a = self._pt_finish(lin, plan, params)
        else:
            disp = pt_core.to_display(lin[..., :3], plan["ev"], plan["tone"])
        rgb = np.ascontiguousarray(pt_core.to_uint8(disp))
        h, w = rgb.shape[:2]
        qi = QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy()
        self._pt_label.setPixmap(QPixmap.fromImage(qi))
        self._pt_anno_update()

    def annotation_items(self) -> list:
        """What the overlay over the path-traced picture draws: [(kind, data)] in view pixels, from the same state as the
        3D view's annotation layer (note pins, the measure points, lines and distances, and the size labels)."""
        from analysis import fmt_num, unit_scale
        from viewer_measure import dim_labels
        from viewer_pins import COL_DONE, COL_OPEN, COL_SELECTED
        if not self.pt_on or not self.actors:
            return []
        out = []
        pts = [np.asarray(q, float) for q in getattr(self, "_meas_pts", [])]
        k = unit_scale(self.unit_src, self.unit_disp)
        for i in range(len(pts) - 1):
            a, b = self._world_to_view(pts[i]), self._world_to_view(pts[i + 1])
            out.append(("line", {"p0": a, "p1": b, "col": (1.0, 0.85, 0.1)}))
        for i, q in enumerate(pts):
            out.append(("dot", {"p": self._world_to_view(q), "r": 5.0, "col": MARK_COLS[min(i, 2)]}))
        for i in range(len(pts) - 1):
            mx, my = self._world_to_view((pts[i] + pts[i + 1]) / 2.0)
            d = float(np.linalg.norm(pts[i + 1] - pts[i])) * k
            out.append(("text", {"p": (mx, my), "text": f"{fmt_num(d)} {self.unit_disp}", "fg": (1.0, 0.95, 0.4),
                                 "bg": (0, 0, 0), "alpha": 140}))
        if getattr(self, "show_dims", False):
            lo, hi = self._model_bounds()
            for _ax, text, p0, p1, col in dim_labels(lo, hi, k, self.unit_disp):
                a, b = self._world_to_view(p0), self._world_to_view(p1)
                out.append(("line", {"p0": a, "p1": b, "col": col}))
                mx, my = self._world_to_view((np.asarray(p0, float) + np.asarray(p1, float)) / 2.0)
                out.append(("text", {"p": (mx, my), "text": text, "fg": col, "bg": (0, 0, 0), "alpha": 140, "pt": 12}))
        for it in getattr(self, "_pin_items", []):
            if it.get("pos") is None:
                continue
            col = COL_SELECTED if it["id"] == self._pin_selected else (COL_DONE if it["resolved"] else COL_OPEN)
            x, y = self._world_to_view(it["pos"])
            out.append(("dot", {"p": (x, y), "r": 4.0, "col": col}))
            out.append(("text", {"p": (x, y - 16), "text": str(it["number"]), "fg": (1, 1, 1), "bg": col}))
        return out

    def pt_annotate(self, img):
        """A path-traced screenshot with the pins, measure points and size labels painted on, as the normal view's screenshots
        have them (positions scale from the view to the picture)."""
        try:
            items = self.annotation_items()
            if not items:
                return img
            k = img.width() / max(1.0, float(self.vtk_widget.width()))
            out = img.copy()
            p = QPainter(out)
            try:
                p.scale(k, k)
                paint_items(p, items)
            finally:
                p.end()
            return out
        except Exception:
            return img

    def _pt_anno_update(self):
        lab = self._pt_label
        if lab is not None and self.pt_on:
            lab.update()

    # ----- turntable frames
    def pt_frame(self, long_side: int, spp: int, relight: bool, denoise: str | None = None, should_stop=None):
        """One turntable frame in the path-traced view. With `relight` the sky and sun are taken from the Environment panel
        again first (the turntable turns them with the camera)."""
        if relight and self._pt is not None:
            try:
                plan, img, sun = self._pt_lighting()
                (getattr(self._pt, "set_light", None) or self._pt.relight)(img, (0.8, 0.8, 0.8), sun)
                self._pt_env = img
            except Exception as e:
                self.message.emit(f"The path tracer could not follow the light: {str(e)[:120]}")
        img = self.grab_pathtraced(long_side, spp, denoise, should_stop)      # raises pt_core.Stopped if should_stop() turns true
        if img is not None and self._pt_label is not None:        # the viewport shows each frame as it is finished
            self._pt_label.setPixmap(QPixmap.fromImage(img))
        return img

    def pt_hold(self, on: bool):
        """While a turntable is being rendered the live loop must not rebuild the scene; afterwards it rebuilds once so the
        light is the panel's again."""
        self._pt_hold = bool(on)
        if not on:
            self._pt_sig, self._pt_pending = None, None

    # ----- screenshots
    def grab_pathtraced(self, long_side: int = 0, spp: int | None = None, denoise: str | None = None, should_stop=None, on_progress=None):
        """A screenshot of the path-traced view: the same camera, rendered at the screenshot scale to PT_SHOT_SPP samples per
        pixel (the denoiser is mixed in only where the picture is grainy), finished like the live picture. Transparent background if that is set.
        `denoise`: "off", "light" (the denoiser mixed in only where the picture is grainy: crisp texture stays) or "full" (the whole
        picture denoised, for few samples); None follows the viewport's Denoise switch (light, or off).
        `should_stop`: asked between passes; when it turns true the picture is dropped and pt_core.Stopped is raised. While it is given the window
        also handles clicks between passes (the export's Cancel button), which a plain screenshot does not.
        `on_progress(done, total)`: told after each pass (the screenshot's progress window)."""
        if not (self.pt_on and self._pt is not None):
            return None
        cam = self.renderer.GetActiveCamera()
        dpr = float(self.devicePixelRatioF())
        W = int(self.vtk_widget.width() * dpr) * max(1, int(self.shot_scale))
        H = int(self.vtk_widget.height() * dpr) * max(1, int(self.shot_scale))
        if long_side:                                            # a given picture size (the turntable), same shape as the view
            k = float(long_side) / max(W, H)
            W, H = max(16, int(round(W * k))), max(16, int(round(H * k)))
        w, h = pt_core.render_size(W, H, 1.0, cap=pt_core.MAX_SHOT_SIDE)
        pos, foc, up, fov = cam.GetPosition(), cam.GetFocalPoint(), cam.GetViewUp(), cam.GetViewAngle()
        params = pt_core.camera_params(pos, foc, up, fov, w, h)
        total = int(spp) if spp else (pt_core.SHOT_SPP_GLASS if getattr(self, "_pt_has_glass", False) else pt_core.SHOT_SPP)
        prog = ProgressiveImage()
        self._pt_capturing = True
        try:
            def between(done):
                self.message.emit(f"Rendering the screenshot… {done} of {total} samples")
                if on_progress is not None:
                    on_progress(done, total)
                if should_stop is None:
                    QApplication.processEvents(QEventLoop.ExcludeUserInputEvents)
                else:
                    QApplication.processEvents()                       # an export's progress window is modal: its Cancel button must be heard
            pt_core.render_samples(lambda n, seed: self._pt.render(params, n, seed), prog, total, pt_core.SHOT_BATCH, 1000, between, should_stop)
            lin = pt_core.final_clean(prog.mean())
            ok = getattr(self._pt, "denoise_ok", True)
            mode = denoise or ("light" if self.pt_denoise else "off")
            if mode == "full" and hasattr(self._pt, "guides") and self._pt.guides(params):
                den = self._pt.denoise(lin, True)               # guided by albedo and normals: keeps texture edges sharper
            else:
                den = self._pt.denoise(lin) if mode != "off" else lin
            if hasattr(self._pt, "denoise_ok"):
                self._pt.denoise_ok = ok                       # a failure on a very large shot must not switch off the live one
            if den is not lin:
                lin = den if mode == "full" else pt_core.blend_denoised(lin, den)
        except pt_core.Stopped:
            raise
        except Exception as e:
            self.message.emit(f"The path-traced screenshot failed: {str(e)[:140]}")
            return None
        finally:
            self._pt_capturing = False
        plan = pt_core.plan_lighting(self.env, self._pano is not None)
        try:
            if self.shot_transparent:
                disp, a = self._pt_finish(lin, plan, params, keep_alpha=True)
                disp = pt_core.clear_under_transparent(disp, a)
                rgba = np.ascontiguousarray(np.concatenate([pt_core.to_uint8(disp), pt_core.to_uint8(a[..., None])], -1))
                return QImage(rgba.data, w, h, 4 * w, QImage.Format_RGBA8888).copy()
            disp, _a = self._pt_finish(lin, plan, params)
            rgb = np.ascontiguousarray(pt_core.to_uint8(disp))
        finally:
            self._pt_backdrop_cache = None                       # a big screenshot's pictures are not kept
        self.message.emit("Path-traced screenshot ready")
        return QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy()
