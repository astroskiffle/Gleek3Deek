# Gleek3Deek v0.8.7

(In progress. Entries are added here as each change is made.)

## New
- **Generate UVs: xatlas runs in its own process.** Cancel now stops it at once (it used to finish in the background first). xatlas reports no percentage while it works (it prints only a summary at the end), so the time-based guess and bar stay. If the process crashes without a message it is tried once more; if a process cannot be started, xatlas runs inside the program as before. `diag_xatlas.bat` shows what your xatlas build prints.

## Changed

## Fixed
