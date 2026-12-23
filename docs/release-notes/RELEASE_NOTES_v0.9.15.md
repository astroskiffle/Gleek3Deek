# Gleek3Deek v0.9.15

A reliability release, from an audit of the whole program. It closes several ways that notes, tags or the visual
search index could be lost, makes `render --watch` and `main.py visual-index` work past their first model, and lets
a model moved with `gleek_copy_models` keep its tags, rating and notes. No new features, and nothing to change in
your setup: the options, the MCP tools and the file formats are the same as in v0.9.14.

## Fixed: lost data

- **Two copies of the program saving at almost the same moment no longer lose each other's changes.** The library
  and the notes are merged when another copy (the MCP server, say) has saved in the meantime, but that was noticed
  only by the file's modified time. Two saves close enough together share one, so the second quietly replaced the
  first. The file's size and identity are now checked as well.

- **A file that is only locked is no longer taken for an empty or damaged one.** If the library, a notes file or the
  visual search index could not be opened for a moment (a backup or sync program had it, for example), the program
  carried on as if there were nothing in it, and the next save could overwrite the real one. It now leaves the file
  alone, says so, and reads it again before saving.

- **A library file with something unexpected in it no longer costs the whole library.** One rating that was not a
  number made the program set the entire file aside; now only that rating is dropped. A file of the wrong shape
  could stop the program from opening at all; now it is kept under another name and the program starts.

- **`gleek_copy_models` with `move=true` now takes the model's tags, colour, rating and review notes along,** as a
  move inside the app always has. They used to stay behind at the old path. The library is backed up first.

- **A move that cannot finish no longer leaves half a model behind.** When the original was open in another program,
  a second copy of the model stayed at the destination without its textures. The move is now undone completely.

- **Copying and moving no longer mistakes one texture for another.** Two files of the same size that began and ended
  alike were treated as identical, so a model could end up using the wrong texture. Files that match at both ends
  are now compared in full.

- **`main.py export --force` can no longer overwrite the model it is exporting.** It now stops with an error. An
  export that fails also cleans up its unfinished file, which the next run used to keep as if it were complete.

- **Rebuilding the exe keeps everything the program saved beside it.** `build_exe.bat` put back only the library, so
  every rebuild deleted the visual search index, the notes of models in read-only folders and the library's
  backups. All of them are now kept, the build stops before deleting anything if they cannot be copied, and the
  last copy stays in a `.dist_keep..._last` folder. This only affects people who build the program themselves.

## Fixed: crashes and wrong results

- **`main.py render --watch` keeps going after the first change.** It used to stop with an error the first time a
  watched model was saved.

- **`main.py visual-index` indexes every model it is given.** Only the first model of each run was indexed and the
  rest were counted as failed, for the same reason as above. (`gleek_visual_index_build` was not affected.)

- **Visual search works when the allowed folder is a whole drive.** With `--allow D:\` it found nothing.

- **"Watch open file for changes" copes with programs that delete the file and write it again.** If the new file was
  not there at once, watching stopped for good. It now waits up to ten seconds for the file to come back.

- **Checking a folder from the command line no longer stops at one bad model.** An unusual character in a loader's
  error message could end the whole run; it is now reported for that file only.

- **A thumbnail that was only half written is drawn again** instead of staying blank for ever.

- **"Select all with... > Colour label" names the colour you chose** in the status bar. It named a star rating.

- **Cancelling an animation export removes its frames** from the temporary folder.

- **MCP folder scans stop at their time limit even when a folder holds no models,** and `gleek_check_folder` is
  faster on folders with many files.

## Behind the scenes

- Code that had been copied between modules now lives in one place: library backups and audit logs, animation
  writing, panel labels and forms, and number settings. Unused functions and imports are gone.
- Every fix above has a test. The tests that need a real window had drifted, because the automatic test run has no
  Qt or VTK; they are repaired and pass again with both installed.
