# Gleek3Deek v0.8.10

(In progress. Entries are added here as each change is made.)

## New
- **USD files (`.usd` `.usda` `.usdc` `.usdz`) open.** Assimp has no USD reader, so these never opened before. Gleek3Deek's own reader (`usd_reader.py`, using Pixar's `usd-core`: `pip install usd-core`) loads every visible mesh as a part with the scene's transforms, texture coordinates, normals, display colours and the UsdPreviewSurface colour, opacity and colour map, also from inside a .usdz package. Z-up scenes are turned to Y-up. Not read: subdivision, point instancers, curves, skeletons, animation, MaterialX. The `.exe` does not bundle `usd-core`; use a source install for USD.
- **Explode: "Split parts into pieces" is a plain two-state box.** It was three-state (the partly ticked state meant automatic and looked disabled). It now shows what is happening: ticked automatically for models with fewer than 30 parts, and ticking or unticking it chooses for the open model only; the next model starts automatic again.
