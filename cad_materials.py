"""Default materials for parts that came with none (CAD files, STL, PLY, plain OBJ): a few standard engineering looks.

Every value is chosen for clear highlights and strong edge definition without noise for the path tracer's AI denoiser: no pure black
or white, no mirror-smooth roughness on big flat faces, no fine bump. Colours are display (sRGB) values, as in the Environment panel.
Pure data and small helpers: nothing here needs Qt, so the command line and the tests use it too."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Preset:
    key: str
    label: str
    hex: str                     # the base colour
    metal: float
    rough: float
    coat: float = 0.0            # clear-coat strength (a lacquer layer over the surface)
    coat_rough: float = 0.1      # how soft that layer's highlight is
    spec: float = 0.35           # the highlight in the plain (non-path-traced) views
    spec_power: float = 30.0
    raster_rough: float = 0.0    # roughness in the plain (non-path-traced) views, where the reflection blurs differently; 0 = same as rough
    raster_metal: float = -1.0   # metallic in the plain views (a metal only shows what it reflects, so a dim room makes it dark); -1 = same as metal
    tintable: bool = False       # a paint or plastic: the colour can be changed


PRESETS = (
    Preset("aluminium", "Bead-blasted aluminium", "#A8ACB0", 0.85, 0.45, spec=0.55, spec_power=25.0, raster_rough=0.65, raster_metal=0.45),
    Preset("abs", "Satin plastic (ABS)", "#E5E5E5", 0.0, 0.38, coat=0.3, coat_rough=0.15, spec=0.35, spec_power=30.0, tintable=True),
    Preset("powder", "Matte powder-coat", "#333638", 0.2, 0.60, spec=0.2, spec_power=15.0, tintable=True),
    Preset("enamel", "Gloss enamel paint", "#B3262E", 0.0, 0.40, coat=1.0, coat_rough=0.03, spec=0.6, spec_power=60.0, tintable=True),
)
KEYS = tuple(p.key for p in PRESETS)
BY_KEY = {p.key: p for p in PRESETS}
CAD_DEFAULT = "aluminium"


def hex_to_rgb(h: str) -> tuple:
    h = str(h).strip().lstrip("#")
    if len(h) != 6:
        raise ValueError(f"not a colour: {h!r}")
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def rgb_to_hex(rgb) -> str:
    return "#" + "".join(f"{max(0, min(255, int(round(float(c) * 255)))):02X}" for c in rgb)


def safe_rgb(rgb) -> tuple:
    """A paint colour kept off pure black and white (which clip the shading and flatten it): channels lie in 0.04..0.94."""
    return tuple(min(0.94, max(0.04, float(c))) for c in rgb)


def resolve(setting: str, is_cad: bool) -> str:
    """The preset key to use for a part: the setting ('auto', 'none' or a key) with 'auto' meaning aluminium for CAD, nothing otherwise."""
    s = str(setting or "auto").lower()
    if s == "auto":
        return CAD_DEFAULT if is_cad else "none"
    return s if s in BY_KEY else "none"


def needs_default(actor) -> bool:
    """A part that came with no material of its own (its colour is the app's plain light grey-blue)."""
    return getattr(actor, "_plain", False) is True


def apply_to_actor(actor, key: str, hex_colour: str = "") -> None:
    """Give the part the preset (or, with key 'none', put back what it had when it was loaded)."""
    p = actor.GetProperty()
    if not hasattr(actor, "_defmat_orig"):
        actor._defmat_orig = (tuple(p.GetColor()), float(p.GetSpecular()), float(p.GetSpecularPower()),
                              getattr(actor, "_pbr", None), getattr(actor, "_coat", None))
    if key not in BY_KEY:
        col, spec, power, pbr, coat = actor._defmat_orig
        p.SetColor(*col)
        p.SetSpecular(spec)
        p.SetSpecularPower(power)
        if hasattr(actor, "_pbr_raster"):
            del actor._pbr_raster
        for name, val in (("_pbr", pbr), ("_coat", coat)):
            if val is None:
                if hasattr(actor, name):
                    delattr(actor, name)
            else:
                setattr(actor, name, val)
        actor._defmat = None
    else:
        pr = BY_KEY[key]
        rgb = hex_to_rgb(hex_colour) if (pr.tintable and hex_colour) else hex_to_rgb(pr.hex)
        p.SetColor(*safe_rgb(rgb))
        p.SetSpecular(pr.spec)
        p.SetSpecularPower(pr.spec_power)
        actor._pbr = (pr.metal, pr.rough)
        if pr.raster_rough > 0 or pr.raster_metal >= 0:
            actor._pbr_raster = (pr.raster_metal if pr.raster_metal >= 0 else pr.metal, pr.raster_rough if pr.raster_rough > 0 else pr.rough)
        elif hasattr(actor, "_pbr_raster"):
            del actor._pbr_raster
        actor._coat = (pr.coat, pr.coat_rough) if pr.coat > 0 else None
        actor._defmat = key
    p.Modified()
    actor.Modified()


# ----- what a CAD file's exact surfaces say, kept beside the generated mesh -------------------------------------------------------
# The reader's separate process measures the solid itself (OpenCASCADE), which is exact, and stores four numbers in the mesh file's
# field data so they survive the cache. A mesh of a CAD part is only an approximation of it: its open edges, winding and triangle
# count say how the surfaces were cut into triangles, not what is wrong with the part.
CAD_FACTS_NAME = "GleekCadFacts"
CAD_UNIT = "mm"          # OpenCASCADE's STEP and IGES readers convert to millimetres; BREP carries no unit and is taken as millimetres
CAD_NOTE = ("A CAD file holds exact surfaces; this mesh was generated from them. UVs and textures do not apply, and open edges, "
            "winding and triangle count describe how the surfaces were cut into triangles, not the part itself.")


SEW_MAX_FACES = 30000     # a file with more loose faces than this is not stitched (it would take too long); it stays as it was


def sew_ladder(diagonal: float) -> list:
    """The stitching tolerances to try, tightest first, in the file's units: from a hundred-thousandth of the model's size up to
    five ten-thousandths, never below 0.0001. IGES files leave gaps between surfaces of anywhere in that range (a fan 290 mm across
    needed 0.01 mm), and a gap that is closed by a looser tolerance is still a hairline, so the tightest that closes the shape wins."""
    try:
        d = float(diagonal)
    except (TypeError, ValueError):
        d = 0.0
    if not d > 0.0:
        return [0.0001]
    out = []
    for k in (1e-5, 3e-5, 1e-4, 3e-4, 5e-4):
        t = max(d * k, 0.0001)
        if not out or t > out[-1] * 1.0001:
            out.append(t)
    return out


def pack_facts(area, volume, solids, faces, sewn=False, tolerance=0.0) -> list:
    """[area, volume (-1 = the shape has no closed solid), solid count, face count, 1 if the loose surfaces were stitched, the
    stitching tolerance]."""
    return [float(area), -1.0 if volume is None else float(volume), float(solids), float(faces), 1.0 if sewn else 0.0, float(tolerance)]


def unpack_facts(values):
    """The dict for four stored numbers, or None when they are missing or unusable."""
    try:
        v = [float(x) for x in values]
    except (TypeError, ValueError):
        return None
    if len(v) < 4 or any(x != x or x in (float("inf"), float("-inf")) for x in v) or v[0] < 0:
        return None
    return {"area": v[0], "volume": v[1] if v[1] >= 0 else None, "solids": int(v[2]), "faces": int(v[3]),
            "sewn": len(v) > 4 and v[4] > 0.5, "sew_tolerance": v[5] if len(v) > 5 else 0.0}


def combine_facts(parts):
    """One set of facts for a whole model made of several parts, or None when any part lacks them. The volume is the sum when every
    part is a solid, otherwise None."""
    parts = list(parts)
    if not parts or any(p is None for p in parts):
        return None
    vols = [p["volume"] for p in parts]
    return {"area": sum(p["area"] for p in parts), "volume": None if any(v is None for v in vols) else sum(vols),
            "solids": sum(p["solids"] for p in parts), "faces": sum(p["faces"] for p in parts),
            "sewn": any(p.get("sewn") for p in parts), "sew_tolerance": max(p.get("sew_tolerance", 0.0) for p in parts)}


def no_volume_reason(faces, sewn, solids=0) -> str:
    """Why a CAD file has no volume, in a few words (the file has no closed solid and the stitching did not give one)."""
    try:
        faces = int(faces or 0)
    except (TypeError, ValueError):
        faces = 0
    if not sewn and not solids and faces > SEW_MAX_FACES:
        return (f"this CAD file has {faces:,} faces, more than the {SEW_MAX_FACES:,} that are stitched into a solid, so it was not "
                "stitched and has no volume")
    if sewn:
        return "its surfaces were stitched together but do not close into a solid"
    return "this CAD file holds only surfaces, not a closed solid"

