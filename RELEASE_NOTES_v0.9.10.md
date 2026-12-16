# Gleek3Deek v0.9.10

(In progress. Entries are added here as each change is made.)

## Added

- **Presentation mode (F11): just the model, full screen, no menu bar, status bar, folder tree or side panels.**
  Everything else about the viewer works exactly as before — the HUD and every key command (W/P/S/R, F12
  screenshot, next/previous model, path tracing and so on) still work, since presentation mode only hides the
  app's own chrome and makes the window full screen; it doesn't change the viewer itself. Esc leaves it (before
  anything else Esc would normally back out of), and it's also in the Panels menu for discoverability. Your
  normal panel layout, folder-tree preference and window size are never touched by turning it on or off — it's a
  pure overlay on top of whatever you had open, restored exactly as it was. `Gleek3Deek.exe` only; the console
  build (`Gleek3Deekc.exe`) has no window to present. `Gleek3Deek.exe path\to\model.ext --present` opens that
  model straight into presentation mode — `--present` works in either order with the file path, and is the one
  `-`-looking option that doesn't send the launch to the read-only command-line mode the way every other one does.
