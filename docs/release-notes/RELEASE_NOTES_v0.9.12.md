# Gleek3Deek v0.9.12

Five new MCP tools (`gleek_merge_tags`, `gleek_export`, `gleek_copy_models`, `gleek_suggest_tags`,
`gleek_rename_model`), an "Untagged" smart filter and hover-to-preview/Space quick-look in the gallery, tag-menu
sorting and column layout, a new "Clean up library..." command, and fixes for a thumbnail-cleanup leak in the
visual search index and for exported GLB/OBJ files losing glass and double-sided materials.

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
- **`gleek_export` (MCP, needs no permission flag beyond `--out`).** Converts a model to STL, OBJ, glTF binary (GLB)
  or PLY without opening the app, writing one new file into its own folder in the output folder (the same place a
  render goes); the source model is never changed, moved or deleted. GLB and OBJ keep materials and textures unless
  `materials=false`; STL and PLY are geometry only. `simplify` reduces the triangle count but has no decimated glTF
  writer, so it is refused for GLB, and drops materials for OBJ too, the same way the app's own export dialog does
  when simplifying. `parts` limits the export to some parts, numbered as `gleek_inspect` does. Runs a new, Qt-free
  `export_cli.py` (`main.py export ...`) as a subprocess, the same way a render does, so the long-lived server
  process itself never needs to load VTK.
- **`gleek_copy_models` (MCP, needs `--allow-copy`).** Copies one or more models, with the companion files they
  need (textures, `.mtl`, `.bin`), into another allowed folder -- for assembling a delivery set without leaving the
  app or hand-tracking which textures go with which model. Reuses the app's own companion-aware copy machinery
  (`fileops.plan_transfer`/`execute`): the originals are always left in place, nothing at the destination is ever
  overwritten (a clashing name gets a number), and a companion another model in the same folder also uses is copied
  there too, never moved away from it. Previews by default (`dry_run`); a real copy appends one line to an audit
  log in the output folder.
- **`gleek_suggest_tags` (MCP, needs no permission flag).** Gleek3Deek has no vision model of its own, so this
  renders one representative picture of a model and hands it back to the AI assistant together with the library's
  existing tag vocabulary and the file's current tags, colour and rating -- the assistant looks at the picture
  itself and decides. It never writes a tag directly: the expected next step is posting what was decided as a note
  with `gleek_add_note` ("Suggested tags: ..."), the same pattern already documented for `gleek_set_metadata`, so
  the person can accept, edit or ignore it. Read-only towards the library.
- **`gleek_rename_model` (MCP, needs `--allow-rename`).** Renames a model file in place (same folder, same
  extension -- `gleek_export` is for converting to a different format) -- for example after `gleek_suggest_tags` or
  `gleek_check_folder` turns up a bad or inconsistent name. Its tags, colour, rating and review notes follow it to
  the new name, the same as the app's own single-file Rename; a texture or `.mtl` the model uses keeps its own name
  untouched (nothing references it by the model's name, so nothing needs to change there). Previews by default
  (`dry_run`); a real rename backs up the library first, the same discipline as `gleek_set_metadata`, and logs one
  line to `gleek-rename-log.log` in the output folder.
- **"Untagged" is now a searchable, selectable choice, not just "unrated".** `tag:none`/`tag:no` in the search box
  (GUI, smart folders, and `gleek_find_models`'s `query`) now means "files with no tags at all" -- the same special
  value `color:none` already was, just for tags. The gallery's right-click "select all with..." menu's Tag submenu
  now starts with an "Untagged (n)" entry with a live count, the same way the Rating submenu already had "Unrated
  (n)". Closes the one gap an Eagle (DAM) feature comparison flagged: finding files nobody has tagged yet, in one
  click, library-wide.
- **Hover preview and Space quick-look.** Moving the mouse over a different file now updates the preview panel
  (when it's open) to show that file -- without changing what's actually selected -- and moving off the gallery, or
  back onto the selected file, reverts it to showing the real selection. Space opens the preview panel for the
  current file if it isn't already open (or just refreshes it if it is), so a quick look no longer needs a click on
  the toolbar button first. The other item an Eagle (DAM) feature comparison flagged: there was previously no way to
  see a file's preview without clicking to select it.
- **"Browse by tag" and the gallery's "select all with..." Tag submenu now list tags alphabetically, not by
  how often each is used.** Frequency still decides which tags make the cut (top 60 / top 40), so a heavily-used
  tag is never dropped just because its name comes late in the alphabet -- but the shortlist shown is now sorted
  A-Z, which is far easier to scan for a tag you already know by name and doesn't reshuffle every time a usage
  count changes. Matches the "Existing tags" picker in the Edit Tags dialog, which already sorted this way.
- **"Browse by colour" (library pull-down) now shows a small colour-matched swatch next to each entry.** Colour
  stays in its fixed spectrum order (red/orange/yellow/green/blue/purple/gray) -- it's a small closed set, not a
  growing name-based vocabulary like tags, so alphabetising it would only scramble the familiar rainbow order for
  no scanning benefit. The gallery's own colour menus ("select all with...", "set colour") already had a swatch
  icon; this brings the library pull-down's menu in line and both now share one `color_dot_icon()` helper.
- **"Browse by tag" and the gallery's "select all with..." Tag submenu now wrap into columns instead of scrolling
  when the list is long.** The cap on these menus (60 / 40 tags) can still be taller than a lot of screens once a
  library's tag list grows, and a long scrolling menu is slower to scan than a few columns side by side -- the same
  newspaper-column layout the Edit Tags dialog's "Existing tags" picker already uses. New shared `TagColumnList`
  widget (`gallery.py`), embedded via `QWidgetAction` the same way the Rating submenu's star-picker already is.
- **"Clean up library..." (library pull-down).** Checks every tagged, coloured or rated file in the library for one
  that's gone missing, searches a chosen set of folders (defaulting to the library's own folder plus its favourite
  folders) for a file with the same content, and previews what it found before anything changes: files that moved
  or got renamed outside the app are re-linked (their tags/colour/rating follow them), several matches are left
  alone as ambiguous, and entries for files that are gone for good can be forgotten. A backup of the library is
  made first, same as every other library-changing operation. This is the exact same logic (and the same
  `mcp_library_write.py` functions, `relink_library`/`prune_library`) already exposed to an AI assistant as the
  `gleek_relink_library`/`gleek_prune_library` MCP tools -- now available directly from the app, for someone who
  wants to tidy up their own library without going through an assistant. New `LibraryCleanupDialog`
  (`panels_dialogs.py`), which runs the scan and the apply step on a background thread so a large folder scan
  doesn't freeze the window.

## Fixed

- **`gleek_visual_index_build` left every rendered thumbnail behind on disk forever.** Each build call rendered a
  screenshot per model into a scratch folder in the output directory, embedded it, and then only tried to remove
  the *folder* if it happened to be empty -- but nothing ever removed the thumbnail files themselves, so the folder
  was never actually empty and `visual_index_thumbs_*` folders accumulated on every call that embedded anything
  (confirmed: 27 such folders after one afternoon's index rebuild). `build_or_update` now deletes each thumbnail
  right after it's embedded (or after a failed embed attempt), whether called from the MCP tool or the CLI, with a
  guard that never deletes the model file itself in the (real code never does this, but a caller safely could)
  case where "the thumbnail" is the model's own path.
- **Exported GLB/OBJ files lost glass transparency and double-sided materials.** The viewport and the Mitsuba
  path tracer both already render a part's glass/cutout transparency (via a shader effect) and double-sided
  lighting correctly, using `_alpha_mode` and `_double_sided` flags the glTF/GLB loader records on each part at
  import time -- but the exporter never looked at either flag, so re-exporting a model (as GLB or OBJ) silently
  turned every glass, window or alpha-cutout part opaque and single-sided, even though it still looked correct
  inside Gleek3Deek itself. `material_from_actor` now carries both flags through, and `write_glb_scene` writes
  `alphaMode`/`doubleSided` from them (falling back to the old reduced-opacity heuristic only when a part has no
  such flag at all, e.g. non-glTF sources). Verified against a real 58-material glTF model with glass and
  alpha-cutout parts: every BLEND/MASK and double-sided material now round-trips through export correctly.
