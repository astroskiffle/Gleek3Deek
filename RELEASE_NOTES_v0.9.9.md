# Gleek3Deek v0.9.9

(In progress. Entries are added here as each change is made.)

## Fixed

- **The Animation tab's live preview no longer slows to a crawl with "Lighting turns with the camera" on.** Scrubbing
  or playing the preview with follow-light enabled was rebuilding and re-uploading the panorama skybox's texture from
  scratch on every single frame, regardless of the panorama's resolution or the model's size — that per-frame churn,
  not the maths of the reprojection itself, was the real cost. The live preview now swaps the real skybox for the
  flat sky gradient for as long as follow-light is on, and puts the real skybox straight back the instant the preview
  ends or follow-light is unticked mid-scrub. The exported animation, and the preview with follow-light off, are
  unaffected — both still use the real skybox exactly as before.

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
