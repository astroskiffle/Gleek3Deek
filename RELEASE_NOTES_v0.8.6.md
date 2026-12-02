# Gleek3Deek v0.8.6

## New
- **UV panel: repeat the texture across the layout.** A new tick box in the UV tab ("Repeat the texture across the layout") draws the texture in every whole tile the UVs reach, so a model with tiled or wrapped textures no longer shows an empty space under the UVs outside 0–1. It is remembered.
- **UV panel: see the chosen part in 3D.** In the UV tab, press `Q` (or tick "Show the chosen part as a wireframe in the 3D view") to draw the part picked in the Part box as an amber wireframe over the model. While it is on, clicking a part in the 3D view chooses it and the Part box follows. `Ctrl`+click adds or removes a part, so several can be inspected together; with none left it is All parts again.
- **Measure tool: drag the points.** The placed points can be dragged over the surface to correct them, and the distances and angle update as you move, so there is no need to clear and start again.
- **Measure tool: readouts always visible.** The markers, lines and distance labels are drawn over the model, so the object no longer hides them.
- **UV layout zooms to the chosen parts.** Choosing one or more parts in the UV tab fits the layout view to just their UVs.
- **Measure tool: size on the model and corner snapping.** A tick box in the Measure tab draws the model's X, Y and Z size on it (coloured lines with labels), and measure points can snap to the nearest triangle corner for exact vertex-to-vertex distances.
- **Generate UVs shows how long it is taking.** The UV tab shows the time so far, a progress bar and, after a first run, a rough guess of the time left (a curve fitted to your earlier runs, because the time does not grow in step with the triangle count), because xatlas reports no progress itself.
- **UV panel: texture size estimate.** Set a target (pixels per cm) in the UV tab and it works out the map size the chosen parts need, from their texel density and stretch: enough for most of the surface, enough for the thinnest 10%, what stretch costs, how much of the 0–1 square the triangles fill and, when the parts share one map, what that map delivers now.
- **UV panel: texture target from the camera.** *Set from view* sets the target pixels per cm from the current view: choose the render height (720p to 4K) and 1 or 2 texels per pixel, orbit to the closest the object will come, and the target follows, so the size estimate answers "how big for this shot".
- **Checks and tests ignore your saved settings.** The program now gets its settings from one place, and `gpucheck`, `memcheck`, the render command and the test suite point that at an empty temporary file first and stop with an error if that cannot be done. (The earlier attempt at this never worked: Qt ignores the temporary-folder setting for the way the app opens its settings, so a saved preference could leak into a check. The new GitHub render check found it.)
- **Render check on GitHub.** A workflow draws the GPU-check scene with software OpenGL on every push and compares it with its own references (see the guide for the one-time setup).

## Changed
- **Parts tab: wireframe instead of a box.** Selected parts are drawn as an amber wireframe, not a bounding box, and clicking a part in the 3D view selects it in the Parts list (`Ctrl`+click adds to the selection).

## Fixed
- **UV heatmap on glTF cushions.** A colour map held in the material is now taken off while a UV heatmap shows, so it no longer darkens the heat colours into black blocks.
