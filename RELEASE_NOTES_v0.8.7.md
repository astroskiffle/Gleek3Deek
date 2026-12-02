# Gleek3Deek v0.8.7

(In progress. Entries are added here as each change is made.)

## New
- **Generate UVs: xatlas runs in its own process.** Cancel now stops it at once (it used to finish in the background first). xatlas reports no percentage while it works (it prints only a summary at the end), so the time-based guess and bar stay. If the process crashes without a message it is tried once more; if a process cannot be started, xatlas runs inside the program as before. `diag_xatlas.bat` shows what your xatlas build prints.

## Changed

## Fixed
- **Generate UVs (xatlas): layouts are no longer stretched.** xatlas packs into a rectangle that is rarely square (a cube came back 2251 × 1525) and returns the UVs divided by its width and height separately, so every shape was stretched by that ratio when used on a square texture (a cube's square faces read as stretch 1.48 in the heatmap). The UVs are now scaled by the longer side, so shapes stay true and the shorter side keeps an empty strip.
