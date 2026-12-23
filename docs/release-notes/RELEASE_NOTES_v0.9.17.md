# Gleek3Deek v0.9.17

See-through parts look right in MatCap again, and your library of tags, ratings and favourites is better protected: it can
go back to its last good copy after damage, and "Clean up library…" finds more that is out of date. Nothing to change in
your setup.

## New

- **A damaged library file offers its last good copy.** If the file with your tags, ratings and favourites cannot be
  read, the program now offers the newest readable backup, and says how old it is. If you say no, that backup is kept:
  before, the next few changes replaced it with a nearly empty one.

- **"Clean up library…" finds more:** favourite folders that no longer exist, and left-over entries of the visual
  search index. Favourites on a drive that is not connected are left alone. If the folders are too large to search
  completely, nothing is offered for removal.

## Fixed

- **See-through parts no longer turn near white in MatCap.** Glass, smoke and other see-through parts lost the MatCap's
  shading and glowed, more so where they overlapped. It showed on parts whose colour map makes them see-through, and on
  plain glass with **Glass edge** switched off, and started when MatCaps stopped being tinted by the colour map.

## Behind the scenes

- **GitHub's picture check counts again.** Its reference pictures dated from before several wanted changes, so 15 of 29
  never matched, and a mismatch did not turn the run red. The references are renewed, a mismatch now fails the run,
  and new references can be made from the Actions page. It also draws with the VTK version the program needs (9.7); the
  9.3 it used before showed panoramas turned round.
