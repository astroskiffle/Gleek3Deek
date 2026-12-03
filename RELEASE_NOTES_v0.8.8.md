# Gleek3Deek v0.8.8

(In progress. Entries are added here as each change is made.)

## New
- **Smoother edges (anti-aliasing options).** The viewport only used 4× MSAA, which smooths polygon outlines but not the edges of cut-out textures (leaves, fences), shader highlights or thin lines. **Look** now has: **Smooth edges (FXAA)** (on by default; a smoothing pass over the finished picture, changes at once, screenshots include it), **Smooth lines** (on by default; wireframe and edge overlays), **Graphics-card anti-aliasing (MSAA)** (Off, 2×, 4×, 8×; the window fixes it when it is made, so a change applies at the next start and the menu says so) and **Test anti-aliasing…**, which draws a test edge off screen at your MSAA level and tells you whether the graphics driver really delivered it. All are remembered; the two compare panes follow the first pane's FXAA and line smoothing. The render check pins FXAA off so its reference pictures stay valid. New module `viewer_aa.py`.

- **Tools → Performance check…** Times the frames of the model on screen (a short camera orbit, each frame waited for), with FXAA off, with the ground, shadow, grid, axes and info panel hidden, and with the model far away so it covers only a few pixels, and reports the part and triangle counts, the graphics card and what the time depends on: per-pixel work (shaders, anti-aliasing, window size) or geometry (parts and triangles). The camera and all settings are put back afterwards. New module `viewer_perf.py`.

## Changed
- **Smoother dragging.** FXAA (a full-screen pass) is left out while you drag the camera and comes back when the view rests, and the model's mappers are marked static, so VTK no longer checks the geometry for changes every frame. Pictures are unchanged (the render check matches all 29 references).
- **Tools → Use the high-performance graphics card… (Windows laptops with two graphics cards).** Windows gives programs it has not seen the integrated card, which made a 5-million-triangle model run at 18 fps instead of 90+ on the dedicated card. The action asks Windows to use the high-performance card for the program that is actually running (the real interpreter behind a virtual environment or a Microsoft Store Python, whose path cannot be browsed to in Settings): it shows the paths, asks first, and writes the same per-user setting as Settings > System > Display > Graphics > High performance. It applies at the next start. The Performance check suggests it when it sees an Intel or software renderer. New module `gpu_pref.py`.
- **Add folders to favourites from the file list.** Right-click a folder tile (thumbnail view) or row (details view) → **Add to favourites**, or **Remove from favourites** when it already is one, the same as in the folder tree.

