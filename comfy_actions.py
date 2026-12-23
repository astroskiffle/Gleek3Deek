"""Workflow actions: named ComfyUI workflows that Gleek3Deek can run on a picture (a texture, a map, the screenshot).

No Qt, no VTK. An action is a plain dict:
    name        what the person sees ("Weather it", "Upscale ×4")
    workflow    the ComfyUI workflow in API format (a dict), or None for a built-in action
    builtin     "upscale" | "restyle" for the two actions that ship with the app, else ""
    prompt      default prompt ("" = keep whatever the workflow has)
    max_input   longest side, in pixels, of the picture that is sent (0 = send it as it is). A big texture can
                run a small graphics card out of memory, so the default is 1024
    keep_size   True: the result is scaled back to the size of the picture that went in (an edit),
                False: it keeps the size ComfyUI made (an upscale)

Saved actions live one per file in a folder (see ActionStore). The built-in actions need only models that ComfyUI
already ships nodes for: an upscale model, or any ordinary checkpoint for an image-to-image edit.
"""
from __future__ import annotations

import json
import os
import re

import numpy as np

import comfy_client as cc

FILE_TAG = "gleek3deek_action"

BUILTINS = [
    {"name": "Upscale (upscale model)", "builtin": "upscale", "workflow": None, "prompt": "", "max_input": 1024,
     "keep_size": False,
     "note": "Makes the picture bigger and sharper with an upscale model from your ComfyUI (for example 4x-UltraSharp). "
             "Needs no prompt."},
    {"name": "Edit with a checkpoint (img2img)", "builtin": "restyle", "workflow": None, "prompt": "", "max_input": 1024,
     "keep_size": True,
     "note": "Repaints the picture following your prompt, using an ordinary checkpoint. The Change slider sets how far "
             "it may depart from the original: low keeps the layout, high repaints more."},
]


def slug(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", name.strip()).strip("._")
    return (s or "action")[:60]


def describe_workflow(wf: dict) -> dict:
    """What a workflow offers an action: how many Load Image nodes, whether a positive prompt can be replaced, whether
    it saves a picture. Used to warn the person when they add it."""
    prompt_nodes = []
    for nid in sorted(wf, key=cc._num_key):
        ins = wf[nid].get("inputs", {})
        t = cc._text_node_for(wf, ins.get("positive"))
        if t and t not in prompt_nodes:
            prompt_nodes.append(t)
    return {"images": len([1 for v in wf.values() if v.get("class_type") == "LoadImage"]),
            "has_prompt": bool(prompt_nodes),
            "saves": any(v.get("class_type") in ("SaveImage", "PreviewImage") for v in wf.values())}


def make_action(name: str, workflow: dict, prompt: str = "", max_input: int = 1024, keep_size: bool = True) -> dict:
    """Validate a workflow and wrap it as an action. Raises ComfyError with a message meant for the person."""
    name = (name or "").strip()
    if not name:
        raise cc.ComfyError("Give the action a name")
    info = describe_workflow(workflow)
    if info["images"] == 0:
        raise cc.ComfyError("That workflow has no Load Image node, so there is nowhere to put the picture")
    if not info["saves"]:
        raise cc.ComfyError("That workflow has no Save Image node, so it would make no picture")
    return {"name": name, "builtin": "", "workflow": workflow, "prompt": prompt or "", "max_input": max(0, int(max_input)),
            "keep_size": bool(keep_size)}


class ActionStore:
    """Saved actions, one JSON file each in `folder`. Built-in actions are always listed first and cannot be removed."""

    def __init__(self, folder: str):
        self.folder = folder

    def _path(self, name: str) -> str:
        return os.path.join(self.folder, slug(name) + ".json")

    def list(self) -> list:
        out = [dict(b) for b in BUILTINS]
        try:
            files = sorted(os.listdir(self.folder))
        except OSError:
            return out
        for fn in files:
            if not fn.lower().endswith(".json"):
                continue
            try:
                with open(os.path.join(self.folder, fn), "r", encoding="utf-8") as fh:
                    d = json.load(fh)
                if isinstance(d, dict) and d.get(FILE_TAG) and isinstance(d.get("workflow"), dict) and d.get("name"):
                    out.append({"name": str(d["name"]), "builtin": "", "workflow": d["workflow"],
                                "prompt": str(d.get("prompt", "")), "max_input": int(d.get("max_input", 1024)),
                                "keep_size": bool(d.get("keep_size", True))})
            except (OSError, ValueError, TypeError):
                continue                      # a damaged file must not hide the others
        return out

    def get(self, name: str):
        return next((a for a in self.list() if a["name"] == name), None)

    def save(self, action: dict, replace: str = ""):
        """Write an action. `replace` is the old name when it is being renamed. Built-in names are reserved."""
        if action.get("builtin") or any(action["name"] == b["name"] for b in BUILTINS):
            raise cc.ComfyError("That name belongs to a built-in action; choose another")
        os.makedirs(self.folder, exist_ok=True)
        d = {FILE_TAG: 1, "name": action["name"], "prompt": action.get("prompt", ""),
             "max_input": int(action.get("max_input", 1024)), "keep_size": bool(action.get("keep_size", True)),
             "workflow": action["workflow"]}
        tmp = self._path(action["name"]) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(d, fh, indent=1)
        os.replace(tmp, self._path(action["name"]))
        if replace and os.path.normcase(self._path(replace)) != os.path.normcase(self._path(action["name"])):     # only once the new file is safely there
            self.delete(replace)

    def delete(self, name: str) -> bool:
        try:
            os.remove(self._path(name))
            return True
        except OSError:
            return False


# ---- built-in graphs -----------------------------------------------------------------------------------------------

def build_upscale(image_name: str, model: str) -> dict:
    return {"1": {"class_type": "LoadImage", "inputs": {"image": image_name}},
            "2": {"class_type": "UpscaleModelLoader", "inputs": {"model_name": model}},
            "3": {"class_type": "ImageUpscaleWithModel", "inputs": {"upscale_model": ["2", 0], "image": ["1", 0]}},
            "4": {"class_type": "SaveImage", "inputs": {"filename_prefix": "gleek3deek_action", "images": ["3", 0]}}}


def build_restyle(opt: dict, image_name: str) -> dict:
    """Image-to-image: encode the picture, repaint it with `denoise` strength, decode. Uses any checkpoint."""
    ckpt = opt["checkpoint"]
    turbo = cc.is_turbo(ckpt)
    steps = int(opt.get("steps") or (6 if turbo else 24))
    return {"1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": ckpt}},
            "2": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": opt.get("prompt", "")}},
            "3": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": opt.get("negative", "")}},
            "4": {"class_type": "LoadImage", "inputs": {"image": image_name}},
            "5": {"class_type": "VAEEncode", "inputs": {"pixels": ["4", 0], "vae": ["1", 2]}},
            "6": {"class_type": "KSampler",
                  "inputs": {"model": ["1", 0], "seed": int(opt.get("seed", 0)), "steps": steps,
                             "cfg": 1.0 if turbo else 6.0, "sampler_name": "euler_ancestral" if turbo else "dpmpp_2m",
                             "scheduler": "simple" if turbo else "karras", "positive": ["2", 0], "negative": ["3", 0],
                             "latent_image": ["5", 0], "denoise": float(opt.get("denoise", 0.45))}},
            "7": {"class_type": "VAEDecodeTiled",
                  "inputs": {"samples": ["6", 0], "vae": ["1", 2], "tile_size": 512, "overlap": 64,
                             "temporal_size": 64, "temporal_overlap": 8}},
            "8": {"class_type": "SaveImage", "inputs": {"filename_prefix": "gleek3deek_action", "images": ["7", 0]}}}


def run_action(base: str, action: dict, images: list, opt: dict, progress=None, cancelled=None, steps=None) -> bytes:
    """Run an action on one or more pictures. images: [(key, png_bytes)]. opt: prompt, negative, seed, width, height,
    plus 'denoise' and 'checkpoint' for the restyle action and 'upscale_model' for the upscale action. Returns PNG bytes."""
    base = cc.normalize_url(base)
    say = progress or (lambda _t: None)
    if not images:
        raise cc.ComfyError("There is no picture to send")
    kind = action.get("builtin") or ""
    if not kind:
        if not isinstance(action.get("workflow"), dict):
            raise cc.ComfyError("That action has no workflow")
        o = dict(opt)
        if not (o.get("prompt") or "").strip():
            o["prompt"] = action.get("prompt", "")
        return cc.generate(base, images, o, action["workflow"], progress, cancelled, False, steps)
    if kind == "upscale" and not opt.get("upscale_model"):
        raise cc.ComfyError("Choose an upscale model (ComfyUI has none installed that it told us about)")
    if kind == "restyle":
        if not opt.get("checkpoint"):
            raise cc.ComfyError("Choose a checkpoint (ComfyUI has none installed that it told us about)")
        if not (opt.get("prompt") or action.get("prompt") or "").strip():
            raise cc.ComfyError("Type a prompt that says what the picture should become")
    say("Uploading the picture…")
    name = cc.upload_image(base, images[0][1], f"gleek3deek_{images[0][0]}_{cc.random_seed()}.png")
    if kind == "upscale":
        wf = build_upscale(name, opt["upscale_model"])
    elif kind == "restyle":
        o = dict(opt)
        o["prompt"] = (opt.get("prompt") or action.get("prompt") or "").strip()
        wf = build_restyle(o, name)
    else:
        raise cc.ComfyError(f"Unknown built-in action '{kind}'")
    return cc.run_graph(base, wf, say, cancelled, steps)


# ---- pixel helpers (numpy only) ------------------------------------------------------------------------------------

def resize_nearest(arr: np.ndarray, h: int, w: int) -> np.ndarray:
    if arr.shape[0] == h and arr.shape[1] == w:
        return arr
    yi = (np.arange(h) * arr.shape[0] // h).clip(0, arr.shape[0] - 1)
    xi = (np.arange(w) * arr.shape[1] // w).clip(0, arr.shape[1] - 1)
    return arr[yi][:, xi]


def keep_alpha(new_rgb: np.ndarray, old: np.ndarray) -> np.ndarray:
    """The edited picture as an array that has the same channels as the texture it replaces: an original with an
    alpha channel (cut-outs) keeps its alpha, a single-channel original gets the edit's average, and so on."""
    rgb = new_rgb[:, :, :3] if new_rgb.shape[2] >= 3 else np.repeat(new_rgb[:, :, :1], 3, axis=2)
    h, w = rgb.shape[:2]
    c = old.shape[2]
    if c == 4:
        a = resize_nearest(old[:, :, 3:4], h, w)
        return np.ascontiguousarray(np.concatenate([rgb, a], axis=2))
    if c == 1:
        return np.ascontiguousarray(rgb.mean(axis=2, keepdims=True).astype(np.uint8))
    if c == 2:
        return np.ascontiguousarray(np.concatenate([rgb.mean(axis=2, keepdims=True).astype(np.uint8),
                                                    resize_nearest(old[:, :, 1:2], h, w)], axis=2))
    return np.ascontiguousarray(rgb)


def fit_input(w: int, h: int, max_side: int) -> tuple:
    """Size to send: the picture's own size, or scaled down so the long side is max_side (never scaled up)."""
    if not max_side or max(w, h) <= max_side:
        return w, h
    s = max_side / max(w, h)
    return max(8, round(w * s)), max(8, round(h * s))


# ---- batch upscaling: what is safe, and what the result would be --------------------------------------------------

MAX_SIDE = 8192            # beyond this, a result is slow to make, heavy in memory and refused by many engines
LOW_DENSITY_FLAG = 10.0    # % of a texture's triangles below the 'too low' texel density that marks it as worth upscaling
STRETCH_NOTE = 25.0        # % of triangles stretched past the limit at which an AI edit is likely to look uneven


def upscale_factor(model_name: str) -> int:
    """The scale of an upscale model, read from its name ('4x-UltraSharp', 'RealESRGAN_x2plus', '8x_NMKD'); 4 if unknown."""
    m = re.search(r"(?<![0-9])(\d)\s*x(?![a-z0-9]*\d{2})", model_name.lower()) or re.search(r"x(\d)(?!\d)", model_name.lower())
    return int(m.group(1)) if m and 2 <= int(m.group(1)) <= 8 else 4


def plan_upscale(w: int, h: int, factor: int, role: str = "Base colour", limit: int = MAX_SIDE) -> dict:
    """Decide whether a texture can be upscaled. Returns {ok, out_w, out_h, renormalize, notes: [...], reason}.
    Never scales the picture down first: that would throw away detail the upscaler is meant to add."""
    out_w, out_h = w * factor, h * factor
    notes = []
    plan = {"ok": False, "out_w": out_w, "out_h": out_h, "renormalize": role == "Normal map", "notes": notes, "reason": ""}
    if min(w, h) < 16:
        plan["reason"] = "too small to be worth it"
    elif max(w, h) >= limit:
        plan["reason"] = f"already {max(w, h)} px, at the {limit} px limit"
    elif max(out_w, out_h) > limit:
        plan["reason"] = (f"would become {out_w}×{out_h} px, over the {limit} px limit. Use a 2× upscale model, "
                          "or leave it")
    else:
        plan["ok"] = True
    if plan["ok"]:
        if role == "Normal map":
            notes.append("vectors are re-normalised afterwards")
        elif role != "Base colour":
            notes.append("these pixels are data, not colour: check the result")
        if max(out_w, out_h) > 4096:
            notes.append("large result: slow, and uses a lot of memory")
    return plan


def renormalize_normals(arr: np.ndarray) -> np.ndarray:
    """After resampling, tangent-space normals are no longer unit length. Rescale each pixel's vector to length 1."""
    rgb = arr[:, :, :3].astype(np.float32) / 255.0 * 2.0 - 1.0
    ln = np.linalg.norm(rgb, axis=2, keepdims=True)
    rgb = np.where(ln > 0.05, rgb / np.maximum(ln, 1e-6), np.array([0.0, 0.0, 1.0], np.float32))   # ~zero length: no direction, use 'straight up'
    out = np.clip((rgb * 0.5 + 0.5) * 255.0 + 0.5, 0, 255).astype(np.uint8)
    return np.ascontiguousarray(np.concatenate([out, arr[:, :, 3:]], axis=2) if arr.shape[2] > 3 else out)


def uv_hint(stats, generative: bool) -> str:
    """One sentence about a texture's UVs for the person, or '' if there is nothing to warn about.
    stats: analysis.texture_uv_stats() result, or None when the UV tests have not been run (or there are no UVs)."""
    if stats is None:
        return ("The UV tests have not been run, so Gleek3Deek can't say how stretched this texture's UVs are. "
                "Run them in Materials > UV." if generative else "")
    if generative and stats["stretched_pct"] >= STRETCH_NOTE:
        return (f"{stats['stretched_pct']:.0f}% of the surface using this texture is stretched past {stats['stretch_limit']:g}×. "
                "An AI edit knows nothing about the UVs, so painted detail (grain, bricks, text) will look uneven and "
                "may not match across seams. Upscaling is safer than repainting here.")
    return ""


def unique_path(folder: str, name: str) -> str:
    """A path in `folder` for `name` that does not exist yet (adds _2, _3 …), so nothing is ever overwritten."""
    base, ext = os.path.splitext(name)
    p = os.path.join(folder, name)
    n = 2
    while os.path.exists(p):
        p = os.path.join(folder, f"{base}_{n}{ext}")
        n += 1
    return p


# ---- UV island mask: change only the painted areas of a texture ------------------------------------------------------

def uv_pixel_triangles(uv: np.ndarray, tris: np.ndarray, w: int, h: int) -> np.ndarray:
    """Triangles in pixel coordinates of a w x h texture, shape (N, 3, 2), x to the right and y DOWN (row 0 = top).
    UVs outside 0..1 are wrapped into the texture the way a repeating texture is, and a triangle that crosses an edge of
    the texture is also drawn on the opposite side."""
    t = uv[tris]                                                   # (N, 3, 2) in UV units, V up
    t = t - np.floor(t.mean(axis=1, keepdims=True))                # wrap by the triangle's centre
    lo, hi = t.min(axis=1), t.max(axis=1)
    out = []
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            sel = (hi[:, 0] + dx > 0) & (lo[:, 0] + dx < 1) & (hi[:, 1] + dy > 0) & (lo[:, 1] + dy < 1)
            if sel.any():
                out.append(t[sel] + np.array([dx, dy], float))
    if not out:
        return np.empty((0, 3, 2))
    t = np.concatenate(out)
    px = np.empty_like(t)
    px[..., 0] = t[..., 0] * w
    px[..., 1] = (1.0 - t[..., 1]) * h
    return px


def dilate_fill(img: np.ndarray, filled: np.ndarray, steps: int) -> tuple:
    """Spread the colours of the filled pixels outward by up to `steps` pixels (up, down, left, right per step).
    Returns (img, filled) as new arrays. Used to give the edge of an island a gutter of its own colour."""
    img, filled = img.copy(), filled.copy()
    H, W = filled.shape
    for _ in range(max(0, steps)):
        grew = np.zeros_like(filled)
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nb = np.zeros_like(filled)                              # nb[y, x] = filled[y - dy, x - dx]
            nb[max(dy, 0):H + min(dy, 0), max(dx, 0):W + min(dx, 0)] = \
                filled[max(-dy, 0):H + min(-dy, 0), max(-dx, 0):W + min(-dx, 0)]
            take = nb & ~filled & ~grew
            ys, xs = np.nonzero(take)
            if len(ys):
                img[ys, xs] = img[ys - dy, xs - dx]
                grew[ys, xs] = True
        if not grew.any():
            break
        filled |= grew
    return img, filled


def blend_into_islands(original: np.ndarray, result: np.ndarray, mask: np.ndarray, pad: int) -> np.ndarray:
    """The edited picture where the texture is painted (mask), the original everywhere else, except for `pad` pixels
    just outside each island, which continue the edited colours so seams and mipmaps do not show a halo.
    original, result: (H, W, 3) uint8 of the same size. mask: (H, W) bool."""
    if original.shape != result.shape or mask.shape != original.shape[:2]:
        raise ValueError("the picture and the mask must have the same size")
    spread, filled = dilate_fill(np.where(mask[:, :, None], result, 0).astype(np.uint8), mask, pad)
    out = original.copy()
    out[mask] = result[mask]
    near = filled & ~mask
    out[near] = spread[near]
    return out


def default_gutter(w: int, h: int) -> int:
    """Gutter width in pixels for a texture: about 1/256 of its long side, at least 4."""
    return max(4, round(max(w, h) / 256))


# ---- tiled edits: keep the detail of a big texture ------------------------------------------------------------------

def tile_grid(w: int, h: int, tile: int, overlap: int) -> list:
    """Overlapping tiles (x0, y0, x1, y1) that cover a w x h picture. All tiles are `tile` pixels square (smaller only
    where the picture itself is smaller); the last tile in each direction is moved back so it ends at the picture's edge."""
    def axis(n):
        if n <= tile:
            return [(0, n)]
        step = max(1, tile - overlap)
        starts = list(range(0, n - tile, step)) + [n - tile]
        return [(s, s + tile) for s in starts]
    return [(x0, y0, x1, y1) for (y0, y1) in axis(h) for (x0, x1) in axis(w)]


def box_blur(a: np.ndarray, r: int, passes: int = 2, mode: str = "edge") -> np.ndarray:
    """Blur of an (H, W, C) float array: a box of radius r, repeated `passes` times (close to a Gaussian), with the
    picture's edge pixels repeated beyond its border (mode="edge") or the picture repeating like a tiling texture
    (mode="wrap")."""
    out = a.astype(np.float32, copy=True)
    if r < 1:
        return out
    for _ in range(passes):
        for axis in (0, 1):
            n = out.shape[axis]
            pad = [(0, 0)] * 3
            pad[axis] = (r + 1, r)
            c = np.cumsum(np.pad(out, pad, mode=mode), axis=axis, dtype=np.float64)
            hi = np.take(c, np.arange(2 * r + 1, 2 * r + 1 + n), axis=axis)
            lo = np.take(c, np.arange(0, n), axis=axis)
            out = ((hi - lo) / (2 * r + 1)).astype(np.float32)
    return out


def tile_window(box: tuple, size: tuple, overlap: int) -> np.ndarray:
    """Blending weights (h, w) for one tile: 1 in the middle, a ramp over `overlap` pixels on every side that has a
    neighbouring tile, and no ramp where the tile touches the picture's edge. size = (picture width, height)."""
    x0, y0, x1, y1 = box
    W, H = size
    w, h = x1 - x0, y1 - y0

    def ramp(n, lo_edge, hi_edge):
        v = np.ones(n, np.float32)
        o = min(overlap, n // 2)
        if o > 0:
            up = (np.arange(o, dtype=np.float32) + 1) / (o + 1)
            if not lo_edge:
                v[:o] = up
            if not hi_edge:
                v[n - o:] = up[::-1]
        return v
    return np.outer(ramp(h, y0 == 0, y1 >= H), ramp(w, x0 == 0, x1 >= W))


def match_lowfreq(tile_rgb: np.ndarray, ref_rgb: np.ndarray, radius: int) -> np.ndarray:
    """Give an edited tile the large-scale colour and lighting of the overview picture while keeping its own fine
    detail: detail(tile) + blur(overview). This is what makes neighbouring tiles agree where they meet."""
    t = tile_rgb.astype(np.float32)
    return t - box_blur(t, radius) + box_blur(ref_rgb.astype(np.float32), radius)


def assemble_tiles(ref: np.ndarray, tiles: list, overlap: int, radius: int) -> np.ndarray:
    """Blend edited tiles into one picture. ref: (H, W, 3) uint8, the edit of the whole picture made at low resolution.
    tiles: [(box, rgb or None)]: None means the tile was not edited (it takes the overview's pixels). Returns uint8."""
    H, W = ref.shape[:2]
    acc = np.zeros((H, W, 3), np.float32)
    wsum = np.zeros((H, W, 1), np.float32)
    for box, rgb in tiles:
        x0, y0, x1, y1 = box
        crop = ref[y0:y1, x0:x1]
        t = crop.astype(np.float32) if rgb is None else match_lowfreq(rgb, crop, radius)
        win = tile_window(box, (W, H), overlap)[:, :, None]
        acc[y0:y1, x0:x1] += t * win
        wsum[y0:y1, x0:x1] += win
    out = np.where(wsum > 0, acc / np.maximum(wsum, 1e-6), ref.astype(np.float32))
    return np.ascontiguousarray(np.clip(out + 0.5, 0, 255).astype(np.uint8))


def tile_needed(box: tuple, mask: np.ndarray, pad: int) -> bool:
    """True if any painted pixel lies in the tile or within `pad` pixels of it (a tile with none can use the overview)."""
    x0, y0, x1, y1 = box
    H, W = mask.shape
    return bool(mask[max(0, y0 - pad):min(H, y1 + pad), max(0, x0 - pad):min(W, x1 + pad)].any())
