# Gleek3Deek v0.8.7

(In progress. Entries are added here as each change is made.)

## New
- **Generate UVs: xatlas runs in its own process.** Cancel now stops it at once (it used to finish in the background first). xatlas reports no percentage while it works (it prints only a summary at the end), so the time-based guess and bar stay. If the process crashes without a message it is tried once more; if a process cannot be started, xatlas runs inside the program as before. `diag_xatlas.bat` shows what your xatlas build prints.

- **Bloom: a soft halo around glowing parts.** **Look → Bloom** (off by default) adds a halo around emissive parts (lamps, screens, eyes, flames), with **Bloom strength** (soft, normal, strong) and **Bloom size** (small, medium, large, as a share of the picture height). VTK has no bloom pass, so the viewer makes it itself: it draws the emissive map alone on black without showing it, blurs that picture and lays it over the view. The halo is hidden while the camera moves and comes back about a quarter of a second after it stops, and screenshots include it. It shows only in the shaded look of a model that has an emissive map, and not in the split view. The glow picture contains only the model's own parts, so the ground floor, grid and markers never bloom. The two compare panes follow each other's bloom settings. `diag_bloom.py` is the probe it was built from; the render check has a new `bloom` case (run `gpucheck.bat --update --only bloom` once to save its reference picture).

## Changed

## Fixed
- **OBJ models no longer look washed out beside the same GLB.** vtkOBJImporter left ambient and specular at full strength and often takes a highlight width of 0 from the `.mtl` (`Ns 0`), which never fades and laid a constant grey veil over everything lit. OBJ parts now get the glTF strengths (ambient 0.15, specular 0.2), keep the `.mtl` colours, and a highlight width below 1 becomes 1.
- **Normal maps on quad OBJ files.** VTK's tangent filter refused a quad mesh ("only supports triangles") and the map was dropped. The mesh is now turned into triangles first, and if the filter still fails the tangents are worked out from the UVs.
- **Generate UVs (xatlas): layouts are no longer stretched.** xatlas packs into a rectangle that is rarely square (a cube came back 2251 × 1525) and returns the UVs divided by its width and height separately, so every shape was stretched by that ratio when used on a square texture (a cube's square faces read as stretch 1.48 in the heatmap). The UVs are now scaled by the longer side, so shapes stay true and the shorter side keeps an empty strip.
