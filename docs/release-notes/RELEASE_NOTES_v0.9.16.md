# Gleek3Deek v0.9.16

(Draft: this release is still being worked on.)

## Faster

- **GIF animations are written faster.** Putting the finished pictures together is 2 to 3 times as fast on a plain or
  smooth background, and about 1.4 times on grainy pictures. The file is the same, byte for byte.

- **Searching, sorting, tagging and rating in a big folder respond about 3 times as fast.** The gallery asked the disk
  about notes twice for every file, and worked out the same dates and names again, at every letter typed in the search box.
  What it shows is the same.

- **`gleek_render_views` loads the model once** and takes all the views in one go, instead of starting the program and loading
  the model again for each view. The pictures and the files are the same. On the command line it is the new
  `render --screenshot --views front,left,iso`.
- **`gleek_compare_models` loads each model once** instead of once for every view and once more for its numbers. On the command line,
  `--save-camera` and `--camera` work with `--views` (put `{view}` in the file name), and `--audit FILE` writes the model's counts
  and textures from the same run.

## Fixed

- **Exporting an animation no longer looks frozen at the end.** The progress window closed itself at the last frame,
  while a GIF was still being written and the program did not respond. It now stays open and counts the frames
  as they are written, and **Cancel** works until the end: a cancelled GIF is not saved.

## For people who build the program themselves

- **`build_exe.bat` now also makes the release zip,** `dist\Gleek3Deek.zip`. It holds the program only. A zip made by
  hand from `dist\Gleek3Deek` also holds your library, search index, notes and add-ons.
