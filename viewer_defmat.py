"""The default material: a standard engineering look for parts that came with no material of their own (CAD, STL, PLY, plain OBJ)."""
from __future__ import annotations

import cad_materials as CM


class DefaultMaterialMixin:
    """Methods of Viewer: choose and apply the default material (settings 'default_material' and 'default_material_color')."""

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
