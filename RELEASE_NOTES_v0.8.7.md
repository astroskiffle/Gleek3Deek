# Gleek3Deek v0.8.7

(In progress. Entries are added here as each change is made.)

## New
- **Generate UVs: xatlas runs in its own process.** Cancel now stops it at once (it used to finish in the background first), and the UV tab shows xatlas's own stage and percentage when it prints them, falling back to the time-based guess when it does not. `diag_xatlas.bat` shows what your xatlas build prints. If the process crashes without a message it is tried once more without xatlas's progress output; if a process cannot be started, xatlas runs inside the program as before.

## Changed

## Fixed
