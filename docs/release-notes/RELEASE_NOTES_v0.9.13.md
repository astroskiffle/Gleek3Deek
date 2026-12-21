# Gleek3Deek v0.9.13

Tags now show as pill badges everywhere (Edit Tags, tag menus, the Details view, the preview pane), a Keyboard
Shortcuts dialog (`?`), an opt-in "watch open file for changes" auto-reload for iterating alongside Blender or
Substance, and experimental preview of rigged (skinned) embedded glTF/GLB animation clips that previously couldn't
play at all. Also fixes the Details view's Rating column clipping 5-star ratings, the visual search index not
following a renamed/moved model, and removes the v0.9.12 hover-preview behaviour.

## Added

- **Tags are now shown as rounded pill badges, not plain text, everywhere they appear.** Matches the pill/chip
  style used by commercial DAM (digital asset manager) apps. New shared `tag_pills.py`:
  - **The Edit Tags dialog's tag field is now a proper tokenized pill input**, replacing the old plain
    comma-separated text box. Type a tag and press Enter (or a comma) to commit it as a pill; Backspace on an
    empty box removes the last pill; each pill has its own small × to remove it directly. Pasting "a, b, c" still
    adds three separate tags. Tags are de-duplicated case-insensitively, same as before.
  - **The "Existing tags" picker (Edit Tags dialog) and the tag-browsing menus ("Browse by tag", the gallery's
    "select all with..." Tag submenu) now paint their entries as pills** instead of plain row text -- the
    column-wrap, no-scroll layout those menus were built around earlier is completely unchanged; only how each
    cell is painted changed, via a new `PillItemDelegate`.
  - **The Details (list) view's Tags column now shows each tag as its own pill**, left to right, instead of one
    long comma-joined string that gets cut off with "…" when it's too long to fit. When there isn't room for
    every tag, a final "+N" chip shows how many more there are, the same way a lot of DAM/file-manager tag
    columns handle overflow.
  - **The preview pane's Library section also shows each tag as a small shaded chip** instead of one comma-joined
    line, matching the style used everywhere else. This one is plain HTML (the preview pane's info panel is rich
    text, not a widget tree) rather than the shared `tag_pills.py` drawing code, so it's a flatter, single-line
    chip without the rounded corners used elsewhere -- Qt's rich-text engine doesn't support border-radius (or
    border, padding or margin) on inline text, only a background colour, so that's what carries the shape here,
    and chips are kept a fixed distance apart with non-breaking spaces rather than CSS margin.
  - Pill colours come from the app's existing dark-theme palette (`theme.py`) -- neutral/muted, not per-tag
    colours -- so they never compete visually with the separate colour-label dots/stripe, which keep their own
    distinct spectrum (red/orange/yellow/green/blue/purple/gray).

- **A Keyboard Shortcuts dialog** (`?`, or **Help → Keyboard Shortcuts…**) lists every viewer shortcut, grouped by
  area (Viewing & shading, Camera & views, Bookmarks, Lighting & environment, Rendering & capture, Compare, Tools &
  panels, Window, Gallery, Folder navigation). It's built from the same one list of key bindings the app actually
  uses, not a separately maintained page, so it can't quietly go out of date the way a written reference could.

- **Watch the open file for changes** (**File → Watch open file for changes**, off by default). While it's on, the
  model open in the viewer reloads in place the instant it changes on disk, for anyone iterating in Blender,
  Substance or another tool alongside Gleek3Deek. Reloading keeps the current camera, shading mode, transparency,
  edges, environment lighting and bookmarks exactly as they were — only the geometry refreshes, unlike opening the
  file fresh, which resets all of that to the model's own defaults.

- **Embedded glTF/GLB animation preview now works for rigged (skinned) clips too, labelled "(rigged,
  experimental)".** Previously these were always greyed out as "(rigged — can't preview here)", since the normal
  glTF playback moves plain objects but can't re-skin a mesh to follow a skeleton. A clip like this now runs
  through a second, lower-level reader purely to compute the deformation, while materials, textures and cameras
  are untouched; a one-time rest-pose alignment fix corrects an orientation mismatch between that reader and the
  normal loader (confirmed against real rigged files — a walk-cycle crab and a multi-clip character rig, both with
  several embedded clips). If a file's parts can't be matched with confidence, the clip still shows as greyed out,
  same as before. Export isn't supported for a rigged clip yet, previewable or not.

## Fixed

- **The Details view's Rating column now always shows all 5 stars** for a 5-star file. At the row's normal font
  size, 5 stars didn't fit the column's usual width and got elided to "★★★…", hiding exactly the rating a
  top-rated file most needs to show. Stars in that column are now drawn a size smaller -- small enough that all
  5 always fit, however narrow the column has been resized.
- **The visual search index now keeps up with a renamed or moved model.** Its entry survived by content (never
  lost), but nothing ever refreshed its *stored path* -- not even running `gleek_visual_index_build` again --
  because a rename keeps the same content fingerprint, so the model looked "already indexed" and was skipped
  rather than updated. A stale path then made `gleek_visual_search` silently filter the model out of every
  result, as if it no longer existed. Building the index now also refreshes the stored path of any already-indexed
  model it finds at a new location, in both `gleek_visual_index_build` (MCP) and `main.py visual-index` (CLI).
  Deleting a model from within the app still leaves its entry alone until a later build prunes it, same as
  before -- that part was always working as intended, since the search tools already skip a hit whose file is
  gone rather than returning a broken result.

## Removed

- **The preview pane no longer updates just from moving the mouse over a thumbnail.** It now only follows the
  real selection (a left-click, or arrow-key navigation), the same way it already did before v0.9.12 added
  hover preview. Space quick-look is unaffected -- it still shows the current selection in the preview panel
  without needing to click the panel's own toolbar button first.
