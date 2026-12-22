# Gleek3Deek v0.9.14

(In progress. Entries are added here as each change is made.)

## Fixed

- **Previewing a rigged (skinned) embedded glTF/GLB animation and stopping the preview left the path-traced render
  with wrong colours/shading, even though the shaded view and the geometry/pose were both correct.** The path
  tracer reads materials and mesh data straight off the live actor, same as the shaded view, but
  `restore_gltf_skin_bridge` was only restoring the actor's points and normals back to their rest pose -- an
  assumption about exactly which arrays posing could have disturbed. It now restores the whole rest-pose polydata
  (a full `DeepCopy` -- every array, not just points/normals) instead of copying two arrays by hand. Confirmed
  fixed against a real rigged file (a Gladiator Attack animations GLB, screenshots before/after matching).

## Added

- **`gleek_copy_models` can now move a model instead of only copying it (`move=true`).** Useful for bringing in a
  model regenerated or cleaned up elsewhere -- for example through Anthropic's Blender MCP connector -- by landing
  it in a folder the library already watches without leaving the scratch copy behind. Still needs `--allow-copy`,
  still previews by default, still never overwrites the destination, and a companion file shared with another
  model is always copied rather than taken, so that model is never broken.

- **New tool: `gleek_compare_roundtrip`, for a model that went out to another tool and came back.** A visual/pixel
  comparison (`gleek_compare_models`) only catches what shows up as a changed pixel in a still render. Several real
  failure modes of a Blender-style round trip do not: a dropped skin or animation (the exact shape of a bug this
  project already hit once -- it only shows up once the clip is previewed), a texture channel (normal, occlusion,
  emissive, ...) no material has anymore, an unexplained material or triangle count jump, a root-level orientation
  change (often just Blender's Z-up vs glTF's Y-up), or a material that flipped alpha mode or double-sided
  rendering. The new tool reads the before/after glTF/GLB files' own JSON for these -- no rendering, no desktop
  session, no permission flag -- the same pure approach `gleek_inspect`'s `lint` section already uses, just on two
  files instead of one.

- **`gleek_inspect` can now warn, before you ever run an LOD reduction, that a model is likely to come apart
  unevenly.** Prompted by a real case: a mesh cleaned up and re-unwrapped in Blender held up fine on screen but
  broke apart visibly once put through Gleek3Deek's own LOD preview, while a reference model with no UVs at all
  simplified cleanly. The LOD preview (`vtkQuadricDecimation`, as used by most decimators) protects non-manifold
  edges and UV-seam boundaries from collapsing, so a mesh with a lot of either has far more protected edges that
  can decimate at different rates on the two sides of a seam or bad edge -- invisible until the reduction gets
  aggressive. Asking for both the `mesh` and `uv` sections together now adds a `lod_risk` verdict (low/medium/high)
  built from exactly those two numbers (non-manifold edges and duplicate faces from `mesh`, UV island count from
  `uv`), so the risk shows up beforehand instead of after the model breaks.

- **The Mesh tab's "Level of detail" section can now ignore UV seams.** A new "Ignore UV seams (untextured)"
  checkbox lets the simplifier collapse straight through texture seams instead of protecting them, for a cleaner
  and more even result when texture alignment does not matter here (a collision mesh, a distant LOD, a silhouette
  level) -- or to check how much of a model's LOD trouble is the seams themselves rather than its topology, by
  comparing a run with the box checked against one without. Those levels come back honestly untextured (the UV
  coordinates are dropped, not carried through mangled) rather than textured-looking but wrong.

  **Correction, same day:** the checkbox as first shipped only stopped the decimator from weighting UV distortion
  -- it made little or no difference, because a UV seam's protection does not actually come from that weighting.
  A seam splits a vertex into one copy per side, at the same position but with a different texture coordinate,
  and that split is real mesh topology: each side is a genuine one-triangle-wide boundary edge, which the
  decimator protects regardless of any UV-related setting. "Ignore UV seams" now welds those split copies back
  together by position first, which is what actually removes the boundary, before dropping the UV coordinates
  as before.
