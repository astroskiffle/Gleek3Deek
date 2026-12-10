# Gleek3Deek v0.9.5

(In progress. Entries are added here as each change is made.)

## New

- **Cancel now works inside a path-traced frame.** When you exported a path-traced animation and pressed Cancel, nothing happened until the frame being drawn was finished (the clicks were ignored while a picture was being drawn), which at high quality could be a long wait. The picture is now drawn in passes of 32 samples, the export's progress window hears the click between passes, and the export stops within one pass: the frame is dropped, the viewport is put back as it was, and "Animation export cancelled" is shown. A plain path-traced screenshot (no progress window) is unchanged. Only the passes can be interrupted: the denoiser, which runs after the last pass, takes a moment and is not.
