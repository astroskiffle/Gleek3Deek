# Gleek3Deek v0.9.17

(Draft: this release is still being worked on.)

## Fixed

- **See-through parts no longer turn near white in MatCap.** Glass, smoke and other see-through parts lost the MatCap's
  shading and glowed, more so where they overlapped. It showed on parts whose colour map makes them see-through, and on
  plain glass with **Glass edge** switched off, and started when MatCaps stopped being tinted by the colour map.

## Behind the scenes

- **GitHub's picture check counts again.** Its reference pictures dated from before several wanted changes, so 15 of 29
  never matched, and a mismatch did not turn the run red. The references are renewed, a mismatch now fails the run,
  and new references can be made from the Actions page. It also draws with the VTK version the program needs (9.7); the
  9.3 it used before showed panoramas turned round.
