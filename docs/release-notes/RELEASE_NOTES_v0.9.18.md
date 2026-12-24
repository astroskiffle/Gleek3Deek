# Gleek3Deek v0.9.18 (draft)

## Fixed

- **Some big OBJ files froze the program.** An OBJ that switches material very often, such as a terrain written tile by
  tile, was opened as thousands of parts, and every part carried the points of the whole file. Pieces of one object with
  the same material are now joined (in files with more than 200 material switches), as Blender does. Objects with their
  own name in the file stay separate. A track of 6,400 tiles now opens as 17 parts, like the same track saved as GLB.

- **Vertex counts of OBJ files with several materials.** Each part counted the points of the whole file, so the total was
  far too high and the mesh check reported loose points that were not there.
