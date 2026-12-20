# Gleek3Deek v0.9.12

(In progress. Entries are added here as each change is made.)

## Added

- **`gleek_merge_tags` (MCP, needs `--allow-library-write`).** Renames one tag to another across every tagged model
  in one call, instead of editing files one at a time with `gleek_set_metadata`: a one-shot fix for tag spellings
  that drifted apart over a library's lifetime (e.g. "wood"/"Wood"/"timber" merged into one canonical tag). Where a
  file already has the new tag too, the old one is simply dropped there rather than duplicated. Previews by default
  (`dry_run`); a real change gets the same backup-and-audit-log treatment as `gleek_set_metadata` and never touches
  a model file.
- **`gleek_find_near_duplicates` (MCP, read-only, no flag needed).** Finds pairs of models whose thumbnails embed
  close together in the existing visual-search index -- a visually-similar-duplicate finder for re-exports and
  texture-swap copies that `gleek_check_folder`'s exact-content check cannot see. It only compares vectors already
  in the index (built by `gleek_visual_index_build`), so it needs none of the optional ML packages to run, just an
  index already built. A high score is a hint to go look, never a verdict: nothing is ever merged, deleted or
  changed. Added `VisualIndex.near_duplicate_pairs()` to `visual_index.py` as the pure, reusable computation.

## Fixed

- **Exported GLB/OBJ files lost glass transparency and double-sided materials.** The viewport and the Mitsuba
  path tracer both already render a part's glass/cutout transparency (via a shader effect) and double-sided
  lighting correctly, using `_alpha_mode` and `_double_sided` flags the glTF/GLB loader records on each part at
  import time -- but the exporter never looked at either flag, so re-exporting a model (as GLB or OBJ) silently
  turned every glass, window or alpha-cutout part opaque and single-sided, even though it still looked correct
  inside Gleek3Deek itself. `material_from_actor` now carries both flags through, and `write_glb_scene` writes
  `alphaMode`/`doubleSided` from them (falling back to the old reduced-opacity heuristic only when a part has no
  such flag at all, e.g. non-glTF sources). Verified against a real 58-material glTF model with glass and
  alpha-cutout parts: every BLEND/MASK and double-sided material now round-trips through export correctly.
