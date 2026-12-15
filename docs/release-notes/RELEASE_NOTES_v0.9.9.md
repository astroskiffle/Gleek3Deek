# Gleek3Deek v0.9.9

A much faster Animation-tab preview when lighting follows the camera, a round of UI polish across the Parts, Gallery
and Notes tabs and the toolbar, and visual search (phase 1): find a model by what it looks like.

## Fixed

- **The Animation tab's live preview no longer slows to a crawl with "Lighting turns with the camera" on.** Scrubbing
  or playing the preview with follow-light enabled was rebuilding and re-uploading the panorama skybox's texture from
  scratch on every single frame, regardless of the panorama's resolution or the model's size — that per-frame churn,
  not the maths of the reprojection itself, was the real cost. The live preview now swaps the real skybox for the
  flat sky gradient for as long as follow-light is on, and puts the real skybox straight back the instant the preview
  ends or follow-light is unticked mid-scrub. The exported animation, and the preview with follow-light off, are
  unaffected — both still use the real skybox exactly as before.

- **The Scene panel's View tab, and the Transfer dialog's "Folders used before" list, no longer get squeezed off a
  short window.** The View tab had no scroll area of its own, unlike every other Scene panel tab — on a short dock
  this could push the View/Animation tab bar itself out of reach. The Transfer dialog's folder list had the same
  fixed-height-with-no-stretch problem already fixed once in the Tags dialog. Both now scroll their own content
  instead of squeezing or clipping the rest of the dialog.

- **The Gallery and Notes tab now say so when there's nothing to show, instead of staying blank.** An empty folder
  or a search with no matches used to leave the Gallery viewport a plain blank rectangle; it now reads "This folder
  has no models" or "No files match your search" as appropriate. The Notes tab gains a third empty-state message,
  "No notes match this filter," distinct from "no notes yet" and "select a note."

- **The dual-pane (F3) title no longer silently clips at a narrow pane width.** It now elides with "…" on resize,
  and the full path is still available in its tooltip.

## Changed

- **The Favourites list and the Tags dialog's tag list are now sorted alphabetically.** Favourites previously
  listed in add order, which was hard to scan once it was laid out in columns; Tags previously listed most-used
  first. Both now sort by name, matching how most photo/asset browsers (Lightroom, Capture One, digiKam) present a
  browsable list. The "Browse by tag" context menu's top-60 quick-access list is untouched and still shows the most
  frequently used tags first.

- **Viewport HUD mode buttons (Wire/Points/Shaded/MatCap) now show which mode is active.** Previously only the View
  menu's tick marks reflected the current mode; the HUD toolbar gave no indication without opening the menu. The
  buttons are now checkable and stay in sync with the active mode.

- **The Parts tab has a filter box.** Typing in it hides tree leaves and groups that don't match, and expands any
  group that does match so results don't need a manual click to reveal. It clears automatically whenever a new
  model loads, so a leftover filter can't hide the new model's parts. The Parts tab's "Default material" and
  "Explode" controls are now collapsible sections, matching the existing LOD section, instead of flowing together
  undifferentiated.

- **Toolbar and panel grouping tidied up.** The Details toggle is now an icon button beside Preview in the toolbar's
  first row (both mean "see more about the selection"), rather than sitting apart with the text-style Sub-folders
  and Related-files toggles — Sub-folders and Related files keep their text labels, since neither has an
  established icon the way Preview, split-view, copy and move do. The Notes tab's Pin and Export button rows now
  have small muted-label headers, so its 10 buttons read as two grouped rows rather than one undifferentiated
  block. The Look menu's roughly 20 actions gained two more separators, splitting surface/edge look, path-trace
  quality, emissive/bloom and material tint/glass/AO into clearer clusters.

## Added

- **Visual search (Phase 1 of 4; optional, off until installed): find a model by what it looks like.** A search for "mossy
  rock" or "red toy bicycle" can now match a file whose name, tags and notes say nothing about either, using a small
  on-device image model (CLIP). Nothing leaves the machine: no picture, thumbnail or search phrase is sent anywhere, and
  none of it is used to train any model. `python main.py visual-index FOLDER` builds a local index (one small thumbnail
  per model, embedded and then removed again; only the embedding vector is kept, in a sidecar file next to the library),
  and `python main.py visual-index --search "..."` searches it. The MCP server gains two tools for the same index:
  `gleek_visual_search` (read-only) and `gleek_visual_index_build` (behind a new `--allow-visual-index` flag, in the same
  style as the library-write tools). Needs the optional `torch` and `open-clip-torch` packages
  (`install_visual_search.bat`, or `install_visual_search_exe.bat` for the packaged program, CPU only, no graphics card
  needed); without them, both the command line and the MCP tools answer with a plain message instead of failing. See
  [Visual search](GUIDE.md#visual-search) in the guide, and `claude/POLYDEX_FEATURE_STRATEGY.md` in the project for the
  phased plan this is the first phase of.
