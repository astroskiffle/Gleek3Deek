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
