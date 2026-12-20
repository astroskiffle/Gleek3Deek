"""A quick look for an AI assistant to suggest tags from: gleek_suggest_tags.

Gleek3Deek never calls an outside vision model itself. The AI assistant driving this MCP server already has its own
vision, so this tool renders one representative picture of a model (the same way gleek_render does) and hands it
back in the reply together with the library's existing tag vocabulary and this file's current labels, so the
assistant can look at the picture itself and decide. It never writes a tag: the assistant is expected to post what
it decides as a note with gleek_add_note ("Suggested tags: ...") for the person to accept, edit or ignore, the same
pattern gleek_set_metadata's own docstring already points to. No permission flag is needed beyond --out (the render
goes there, like any other render); nothing in the library is ever touched by this tool itself.
"""
from __future__ import annotations

import mcp_assets as assets
import mcp_core as core
from mcp_core import Config, check_readable

MAX_VOCAB = 200

INSTRUCTIONS = (
    "Look at the picture, then decide tags yourself (and a short description, if that helps) for this model. Prefer a "
    "tag already in library_tag_vocabulary when it genuinely fits, so the library's wording stays consistent; "
    "existing_tags are what this file already has, so do not just repeat them back unless something real is still "
    "missing. Never call gleek_set_metadata to apply tags on your own initiative here: post what you decided as a "
    "note instead (gleek_add_note, e.g. \"Suggested tags: oak, dining chair, mid-century\"), so the person can "
    "accept, edit or ignore it.")


def suggest_tags(cfg: Config, path: str, view: str | None = None, size: int = 640) -> dict:
    """Render one representative picture of a model and return it with the library's tag vocabulary and this
    file's current labels, for an AI assistant to look at and suggest tags from (see INSTRUCTIONS). Read-only: it
    never changes the library, and the render goes into the output folder like any other render."""
    model = check_readable(cfg, path)
    p = {"kind": "screenshot", "size": size}
    if view is not None:
        p["view"] = view
    core.render_args(cfg, model, cfg.out or model, p)   # refuse a bad size/view before any folder is made
    out_dir = core.new_out_dir(cfg, model.stem + "_suggest")
    try:
        res = core.run(cfg, core.command(cfg, "render", core.render_args(cfg, model, out_dir, p)), cfg.timeout)
    except BaseException:
        core.drop_if_empty(cfg, out_dir)
        raise
    s = core.summarise(res, out_dir)
    if not s["files"] and core.drop_if_empty(cfg, out_dir):
        s["output_dir"] = None
    view_data = assets.load_view(cfg)
    meta = view_data.meta(str(model))
    s["path"] = str(model)
    s["existing_tags"] = meta["tags"]
    s["existing_color"] = meta["color"]
    s["existing_rating"] = meta["rating"]
    vocab = assets.library_info(cfg, top_tags=MAX_VOCAB)
    s["library_tag_vocabulary"] = vocab["tags"] if vocab.get("found") else []
    s["instructions"] = INSTRUCTIONS
    return s
