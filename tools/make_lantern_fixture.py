"""Makes the small synthetic lantern the GPU check uses to compare GLB and FBX loading (gpu_fixtures/lantern_synth.*).

Run it with Blender (any recent version) from the Gleek3Deek folder:

    "C:\\Program Files\\Blender Foundation\\Blender 4.2\\blender.exe" -b --python tools\\make_lantern_fixture.py

It builds a lantern-like model with the traits that once made the old Lantern.glb/.fbx load differently:
  * a baked colour map with a few stray see-through texels (the loader must ignore them),
  * an emissive map (a glowing window),
  * dark baked vertex colours (glTF multiplies them in, the viewer's loader leaves them off for textured parts),
  * a second, plain material (the cap and the chain).
It then exports the same model as GLB and as FBX, with the pictures next to them."""
import math
import os

import bpy

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "gpu_fixtures")   # the project folder's gpu_fixtures (this script lives in tools/)
NAME = "lantern_synth"
SIZE = 128


def picture(name, fill):
    """A SIZE x SIZE RGBA picture from fill(x, y) -> (r, g, b, a) in 0..1, saved as a PNG in OUT."""
    img = bpy.data.images.new(name, SIZE, SIZE, alpha=True)
    px = []
    for y in range(SIZE):
        for x in range(SIZE):
            px.extend(fill(x, y))
    img.pixels = px
    img.filepath_raw = os.path.join(OUT, name + ".png")
    img.file_format = "PNG"
    img.save()
    return img


def wood(x, y):
    g = 0.5 + 0.5 * math.sin(x * 0.55)                       # vertical grain
    a = 1.0
    if (x * 7 + y * 13) % 311 == 0:                          # a few stray clear texels (under 1%)
        a = 0.0
    return (0.30 + 0.25 * g, 0.16 + 0.12 * g, 0.07 + 0.05 * g, a)


def glow(x, y):
    inside = 38 < x < 90 and 34 < y < 96                     # the glowing window
    return (1.0, 0.55, 0.10, 1.0) if inside else (0.0, 0.0, 0.0, 1.0)


def material(name, colour_img=None, emit_img=None):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Roughness"].default_value = 0.7
    if colour_img is None:
        bsdf.inputs["Base Color"].default_value = (0.10, 0.10, 0.11, 1.0)
        bsdf.inputs["Metallic"].default_value = 1.0
        bsdf.inputs["Roughness"].default_value = 0.4
        return m
    t = nt.nodes.new("ShaderNodeTexImage")
    t.image = colour_img
    nt.links.new(t.outputs["Color"], bsdf.inputs["Base Color"])
    if emit_img is not None:
        e = nt.nodes.new("ShaderNodeTexImage")
        e.image = emit_img
        emit_img.colorspace_settings.name = "sRGB"
        nt.links.new(e.outputs["Color"], bsdf.inputs["Emission Color"])
        bsdf.inputs["Emission Strength"].default_value = 1.0
    return m


def main():
    os.makedirs(OUT, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    wood_img = picture(NAME + "_color", wood)
    glow_img = picture(NAME + "_emissive", glow)
    body_mat = material("body", wood_img, glow_img)
    metal_mat = material("metal")

    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, 0))
    body = bpy.context.active_object
    body.name = "body"
    body.scale = (0.8, 0.8, 1.2)
    bpy.ops.object.transform_apply(scale=True)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.cube_project(cube_size=1.0)
    bpy.ops.object.mode_set(mode="OBJECT")
    body.data.materials.append(body_mat)
    attr = body.data.color_attributes.new("Col", "BYTE_COLOR", "CORNER")      # dark baked shading
    for i, d in enumerate(attr.data):
        k = 0.25 + 0.2 * ((i % 4) / 3.0)
        d.color = (k, k, k, 1.0)

    bpy.ops.mesh.primitive_cone_add(vertices=24, radius1=0.75, radius2=0.1, depth=0.4, location=(0, 0, 0.8))
    cap = bpy.context.active_object
    cap.name = "cap"
    cap.data.materials.append(metal_mat)
    bpy.ops.mesh.primitive_torus_add(major_radius=0.18, minor_radius=0.04, location=(0, 0, 1.15))
    ring = bpy.context.active_object
    ring.name = "ring"
    ring.data.materials.append(metal_mat)

    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)   # each part's position into its mesh: the viewer reads an FBX's meshes
    #                                                                          as stored, without the position Blender keeps on the part
    glb = os.path.join(OUT, NAME + ".glb")
    kw = dict(filepath=glb, export_format="GLB", use_selection=True)
    try:
        bpy.ops.export_scene.gltf(export_vertex_color="ACTIVE", **kw)
    except TypeError:
        try:
            bpy.ops.export_scene.gltf(export_colors=True, **kw)
        except TypeError:
            bpy.ops.export_scene.gltf(**kw)
    bpy.ops.export_scene.fbx(filepath=os.path.join(OUT, NAME + ".fbx"), use_selection=True, path_mode="COPY",
                             embed_textures=False, axis_forward="-Z", axis_up="Y",
                             bake_space_transform=True)       # the mesh itself Y-up, as a GLB is: the viewer reads FBX meshes as stored
    print("written to", OUT)


main()
