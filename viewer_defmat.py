"""The default material (a standard engineering look for parts that came with no material of their own), and
overriding a part's own colour / metallic / roughness by hand (the Parts tab's Material section)."""
from __future__ import annotations

import cad_materials as CM

DEFAULT_PBR = (0.0, 0.6)             # a plain, fairly matte look: what pbr_factors() falls back to when a map can't be read


class DefaultMaterialMixin:
    """Methods of Viewer: choose and apply the default material (settings 'default_material' and 'default_material_color'),
    and override one or more parts' own colour / metallic / roughness by hand."""

    def default_material_setting(self) -> str:
        return str(self.settings.value("default_material", "auto") or "auto")

    def default_material_colour(self) -> str:
        return str(self.settings.value("default_material_color", "") or "")

    def plain_parts(self) -> list:
        return [a for a in self.actors if CM.needs_default(a)]

    def default_material_key(self) -> str:
        """The preset that applies to this model now ('none' = leave the parts as loaded)."""
        plain = self.plain_parts()
        return CM.resolve(self.default_material_setting(), bool(plain) and all(getattr(a, "_cad", False) for a in plain))

    def apply_default_material(self, render: bool = True, key: str | None = None, colour: str | None = None):
        """Give every part that has no material of its own the chosen default (or put its loaded look back for 'none')."""
        plain = self.plain_parts()
        if not plain:
            return
        key = self.default_material_key() if key is None else key
        hexc = self.default_material_colour() if colour is None else colour
        for a in plain:
            CM.apply_to_actor(a, key, hexc)
        if render:
            try:
                self._env_refresh()
            except Exception:
                pass
            self.rw.Render()

    def set_default_material(self, key: str, colour: str = ""):
        """The person's choice from the Parts panel ('auto', 'none' or a preset key; a colour for paints and plastics)."""
        self.settings.setValue("default_material", key)
        self.settings.setValue("default_material_color", colour or "")
        self.apply_default_material()

    # ----- per-part material override (Parts tab > Material): colour, metallic and roughness by hand -----------
    def part_material_values(self, idx: int) -> dict | None:
        """The colour / metallic / roughness a part is showing now, for the Material sliders. None if idx is out of range."""
        if not (0 <= idx < len(self.actors)):
            return None
        a = self.actors[idx]
        metal, rough = getattr(a, "_pbr", None) or DEFAULT_PBR
        return {"colour": CM.rgb_to_hex(a.GetProperty().GetColor()), "metal": metal, "rough": rough,
                "edited": hasattr(a, "_matedit_orig")}

    def set_parts_material(self, idxs: list, colour: str | None = None, metal: float | None = None, rough: float | None = None):
        """Override colour and/or metallic/roughness on the given parts (None leaves that property as it is). The look the
        part had just before its first override is kept (actor._matedit_orig), so reset_parts_material() can put it back."""
        touched = False
        for i in idxs:
            if not (0 <= i < len(self.actors)):
                continue
            a = self.actors[i]
            p = a.GetProperty()
            if not hasattr(a, "_matedit_orig"):
                a._matedit_orig = (tuple(p.GetColor()), getattr(a, "_pbr", None),
                                   getattr(a, "_pbr_map", None), getattr(a, "_pbr_raster", None))
            if colour is not None:
                p.SetColor(*CM.safe_rgb(CM.hex_to_rgb(colour)))
            if metal is not None or rough is not None:
                cur_m, cur_r = getattr(a, "_pbr", None) or DEFAULT_PBR
                new = (metal if metal is not None else cur_m, rough if rough is not None else cur_r)
                a._pbr = new
                if getattr(a, "_pbr_map", None) is not None:
                    a._pbr_map = new           # keep the map's per-pixel detail, recalibrated to the new overall level
                if hasattr(a, "_pbr_raster"):
                    del a._pbr_raster          # a deliberate override applies everywhere alike, raster view included
            p.Modified()
            touched = True
        if touched:
            try:
                self._env_refresh()
            except Exception:
                pass
            self.rw.Render()

    def reset_parts_material(self, idxs: list):
        """Put back what the given parts looked like just before set_parts_material() first touched them."""
        touched = False
        for i in idxs:
            if not (0 <= i < len(self.actors)):
                continue
            a = self.actors[i]
            orig = getattr(a, "_matedit_orig", None)
            if orig is None:
                continue
            col, pbr, pbr_map, pbr_raster = orig
            p = a.GetProperty()
            p.SetColor(*col)
            for name, val in (("_pbr", pbr), ("_pbr_map", pbr_map), ("_pbr_raster", pbr_raster)):
                if val is None:
                    if hasattr(a, name):
                        delattr(a, name)
                else:
                    setattr(a, name, val)
            del a._matedit_orig
            p.Modified()
            touched = True
        if touched:
            try:
                self._env_refresh()
            except Exception:
                pass
            self.rw.Render()

    def parts_material_edited(self, idxs: list) -> bool:
        return any(hasattr(self.actors[i], "_matedit_orig") for i in idxs if 0 <= i < len(self.actors))
