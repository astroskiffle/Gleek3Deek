"""Which files besides the models belong to a model: the pictures, material and data files that sit next to it.
(Plain Python, no Qt: the gallery, the preview pane and the tests all use it.)"""
from __future__ import annotations

import os

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tga", ".tif", ".tiff"}
TEXT_EXTS = {".mtl", ".json"}
DATA_EXTS = {".bin"}
RELATED_EXTS = IMAGE_EXTS | TEXT_EXTS | DATA_EXTS

RELATED_COLORS = {"image": "#66BB6A", "text": "#FFB74D", "data": "#9575CD"}
TEXT_PREVIEW_BYTES = 256 * 1024


def ext_of(path: str) -> str:
    return os.path.splitext(path)[1].lower()


def related_kind(path_or_ext: str) -> str:
    """'image', 'text' or 'data' for a related file, '' for anything else."""
    e = path_or_ext.lower() if path_or_ext.startswith(".") and "/" not in path_or_ext and "\\" not in path_or_ext \
        else ext_of(path_or_ext)
    if e in IMAGE_EXTS:
        return "image"
    if e in TEXT_EXTS:
        return "text"
    if e in DATA_EXTS:
        return "data"
    return ""


def is_related(path: str) -> bool:
    return bool(related_kind(path))


def read_text_preview(path: str, limit: int = TEXT_PREVIEW_BYTES) -> tuple[str, bool]:
    """(text, was_cut) of the start of a text file. Bad bytes are replaced, never raised."""
    try:
        with open(path, "rb") as f:
            raw = f.read(limit + 1)
    except OSError as e:
        return f"(could not read the file: {e})", False
    cut = len(raw) > limit
    return raw[:limit].decode("utf-8", "replace"), cut


def describe_bin(path: str) -> str:
    try:
        n = os.path.getsize(path)
    except OSError:
        return "(missing)"
    return f"{n:,} bytes of binary data (glTF buffer or similar); nothing to show."
