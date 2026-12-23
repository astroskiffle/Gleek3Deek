# Gleek3Deek v0.9.16

A speed release. GIF exports, big gallery folders and the MCP tools that render several views all do the same work in
much less time, with the same results. Nothing to change in your setup: existing options, MCP tools and file formats
work as they did in v0.9.15.

## Faster

- **Searching, sorting, tagging and rating in a big folder** respond about 3 times as fast. The gallery asked the disk
  about notes twice for every file, and worked out the same dates and names again, at every letter typed in the search
  box.

- **`gleek_render_views` loads the model once** and takes all the views in one go, instead of starting the program and
  loading the model again for each view. Six views of a small model took 3.5 seconds instead of 13.8.

- **`gleek_compare_models` loads each model once** instead of once for every view and once more for its numbers. Two
  views of a 77 MB model against its lighter copy took 24 seconds instead of 55.

- **GIF animations are written faster:** 2 to 3 times as fast on a plain or smooth background, and about 1.4 times on
  grainy pictures. This is the step after the frames have been drawn. The file is the same, byte for byte.

## Fixed

- **Exporting an animation no longer looks frozen at the end.** The progress window closed itself at the last frame,
  while a GIF was still being written and the program did not respond. It now stays open and counts the frames as they
  are written, and **Cancel** works until the end: a cancelled GIF is not saved.

## New on the command line

- **`render --screenshot --views front,left,iso`** takes several views in one run. Each picture goes in a folder named
  after its view. `--save-camera` and `--camera` work with it: put `{view}` in the file name.

- **`render ... --audit FILE`** also writes the model's counts, size and textures to a JSON file, without loading the
  model a second time.

## For people who build the program themselves

- **`build_exe.bat` now also makes the release zip,** `dist\Gleek3Deek.zip`. It holds the program only. A zip made by
  hand from `dist\Gleek3Deek` also holds your library, search index, notes and add-ons.
