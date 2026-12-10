"""The ground floor's material: presets, and how a preset's numbers become the path tracer's. No Qt, no VTK.

A floor has a colour (None: follow the panorama's own floor colour, as before), a roughness (0 sharp mirror, 1 matte) and a
reflectivity (0 none, 1 a mirror). Reflections show in the path-traced view; the normal view draws the floor unlit, so it shows
the colour only."""
from __future__ import annotations

# key: (label, colour or None, roughness, reflectivity)
GROUND_MATERIALS = {
    "matte": ("Matte (follows the panorama)", None, 1.0, 0.0),
    "satin": ("Satin concrete", [0.50, 0.50, 0.50], 0.55, 0.15),
    "glossy_white": ("Glossy white", [0.90, 0.90, 0.90], 0.10, 0.45),
    "polished_black": ("Polished black", [0.025, 0.025, 0.03], 0.05, 0.55),
    "mirror": ("Mirror", [0.85, 0.85, 0.88], 0.0, 1.0),
}
GROUND_CUSTOM = "custom"
DEFAULTS = {"floor_material": "matte", "floor_rough": 1.0, "floor_reflect": 0.0, "floor_color": None}


def keys() -> list:
    return list(GROUND_MATERIALS)


def slug(key: str) -> str:
    """The name used on the command line: glossy_white -> glossy-white."""
    return key.replace("_", "-")


def names() -> list:
    return [slug(k) for k in GROUND_MATERIALS]


def resolve(name: str) -> str:
    """A command-line or tool name (any case, - or _) to a preset key. Raises ValueError."""
    k = str(name).strip().lower().replace("-", "_").replace(" ", "_")
    if k not in GROUND_MATERIALS:
        raise ValueError(f"unknown ground material '{name}' (use one of: {', '.join(names())})")
    return k


def clean_color(c):
    """A list of three numbers in 0..1, or None."""
    if isinstance(c, (list, tuple)) and len(c) == 3:
        try:
            return [min(1.0, max(0.0, float(x))) for x in c]
        except (TypeError, ValueError):
            return None
    return None


def clean_into(e: dict, raw: dict) -> None:
    """Put the ground settings of `raw` (if valid) into the settings dict `e`, which already holds the defaults."""
    if raw.get("floor_material") in GROUND_MATERIALS or raw.get("floor_material") == GROUND_CUSTOM:
        e["floor_material"] = raw["floor_material"]
    for k in ("floor_rough", "floor_reflect"):
        if k in raw:
            try:
                e[k] = min(1.0, max(0.0, float(raw[k])))
            except (TypeError, ValueError):
                pass
    if "floor_color" in raw:
        e["floor_color"] = clean_color(raw["floor_color"])


def apply_material(env: dict, key: str) -> None:
    """Set the colour, roughness and reflectivity of a preset into the settings (not for 'custom')."""
    _label, colour, rough, reflect = GROUND_MATERIALS[key]
    env.update(floor_material=key, floor_color=None if colour is None else list(colour), floor_rough=rough, floor_reflect=reflect)


def preset_for(env: dict) -> str:
    """The preset the settings match exactly, else 'custom'."""
    col = clean_color(env.get("floor_color"))
    for k, (_label, colour, rough, reflect) in GROUND_MATERIALS.items():
        if (abs(float(env.get("floor_rough", 1.0)) - rough) < 1e-6 and abs(float(env.get("floor_reflect", 0.0)) - reflect) < 1e-6
                and ((col is None) if colour is None else (col is not None and all(abs(a - b) < 1e-4 for a, b in zip(col, colour))))):
            return k
    return GROUND_CUSTOM


def color_override(env: dict):
    """The floor colour the settings ask for, or None to follow the panorama."""
    return clean_color(env.get("floor_color"))


def pt_params(env: dict) -> dict:
    """roughness, metal, specular (glTF scale, 1 = default), coat, coat_rough for the path tracer's ground sheet.
    Reflectivity gives a clear-coat layer (the reflection of a glossy dielectric) and, near the top, metal (a mirror)."""
    r = min(1.0, max(0.0, float(env.get("floor_reflect", 0.0))))
    rough = min(1.0, max(0.0, float(env.get("floor_rough", 1.0))))
    return {"rough": rough, "metal": max(0.0, (r - 0.6) / 0.4) * 0.95, "specular": 1.0 + r,
            "coat": min(1.0, r * 1.6), "coat_rough": max(0.02, 0.5 * rough)}
