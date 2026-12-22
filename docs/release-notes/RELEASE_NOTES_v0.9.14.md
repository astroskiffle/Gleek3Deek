# Gleek3Deek v0.9.14

Adds a round-trip workflow for cleaning up or regenerating a model elsewhere (Blender's MCP connector, for
example) and bringing it back into the library: `gleek_copy_models` can now move rather than only copy, and a new
`gleek_compare_roundtrip` tool catches what a pixel comparison alone misses (a dropped skin/animation, a lost
texture channel, a material or triangle-count jump, a changed orientation, a flipped alpha mode). `gleek_inspect`
can also warn beforehand, from non-manifold edges, duplicate faces and UV island count, that a model is likely to
come apart unevenly under LOD reduction, and the Mesh tab's LOD preview gained an "Ignore UV seams" option for a
collision mesh, a distant LOD, or to check how much of a model's LOD trouble is the seams themselves. Also fixes
the path-traced render carrying the wrong colours after previewing a rigged glTF/GLB animation and stopping it.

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
  checkbox welds a model's UV-seam vertex splits back together by position before simplifying, so the decimator
  can collapse straight through what would otherwise be a protected boundary. A seam always splits a vertex into
  one position-coincident copy per side, and each side is a genuine one-triangle-wide boundary edge that most
  decimators (quadric decimation included) protect from collapsing, whatever UV-related setting is or isn't on.
  Useful for a collision mesh, a distant LOD or a silhouette level where texture alignment doesn't matter, or to
  check how much of a model's LOD trouble is the seams themselves versus its topology, by comparing a run with the
  box checked against one without. Those levels come back honestly untextured (the UV coordinates are dropped
  outright, not carried through mangled) rather than textured-looking but wrong.
