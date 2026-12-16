"""Shared Blender builders for geometry, textile surfaces and individual fibres."""

import bpy
import numpy as np


def _collection(name):
    col = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(col)
    return col


def _link(col, geometry, material):
    geometry.materials.append(material)
    obj = bpy.data.objects.new(geometry.name, geometry)
    col.objects.link(obj)
    return obj


def _felt(name, dye):
    """Counter-dyed fibres. The two scales are fixed in local object space."""
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = (*dye, 1)
    nodes = mat.node_tree.nodes
    link = mat.node_tree.links.new
    shader = nodes.get("Principled BSDF")
    shader.inputs["Roughness"].default_value = 1.0
    shader.inputs["Specular IOR Level"].default_value = .1
    shader.inputs["Sheen Weight"].default_value = .16
    shader.inputs["Sheen Roughness"].default_value = .75
    shader.inputs["Sheen Tint"].default_value = (*np.sqrt(dye), 1)
    coord = nodes.new("ShaderNodeTexCoord")
    coord.location = (-1120, 150)
    colour = nodes.new("ShaderNodeValToRGB")
    colour.location = (-550, 300)
    for stop, value, level in zip(colour.color_ramp.elements, (.29, .71), (.67, 1.38)):
        stop.position = value
        stop.color = (*(np.array(dye) * level), 1)
    bump = nodes.new("ShaderNodeBump")
    bump.location = (-500, -130)
    bump.inputs["Strength"].default_value = .48
    bump.inputs["Distance"].default_value = .003
    for y, scale, target in ((350, 3.5, colour.inputs[0]), (-40, 190., bump.inputs["Height"])):
        tex = nodes.new("ShaderNodeTexNoise")
        tex.location = (-850, y)
        tex.inputs["Scale"].default_value = scale
        tex.inputs["Detail"].default_value = 3.
        link(coord.outputs["Object"], tex.inputs["Vector"])
        link(tex.outputs["Fac"], target)
    link(colour.outputs["Color"], shader.inputs["Base Color"])
    link(bump.outputs[0], shader.inputs["Normal"])
    return mat


def _surface(mesh, rng, density):
    """Uniform coverage per unit of fabric, including the scalloped undersides."""
    mesh.calc_loop_triangles()
    xyz = np.empty((len(mesh.vertices), 3), np.float32)
    mesh.vertices.foreach_get("co", xyz.ravel())
    index = np.empty((len(mesh.loop_triangles), 3), np.int32)
    mesh.loop_triangles.foreach_get("vertices", index.ravel())
    triangles = xyz[index]
    face = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    area = np.linalg.norm(face, axis=1).astype(float) / 2
    # Stratification by cumulative area mitigates bald patches between neighbouring locks.
    count = round(area.sum() * density)
    i = np.searchsorted(np.cumsum(area), (np.arange(count) + rng.random(count)) * area.sum() / count)
    roots = (triangles[i] * rng.dirichlet([1., 1., 1.], count)[:, :, None]).sum(axis=1)
    return roots, face[i] / (2 * area[i, None])


def _fibres(col, name, mat, pts, radii):
    data = bpy.data.hair_curves.new(name)
    data.add_curves([pts.shape[1]] * len(pts))
    data.position_data.foreach_set("vector", np.ascontiguousarray(pts, np.float32).ravel())
    rad = data.attributes.new("radius", "FLOAT", "POINT")
    rad.data.foreach_set("value", np.ascontiguousarray(np.broadcast_to(radii, pts.shape[:2]), np.float32).ravel())
    data.update_tag()
    _link(col, data, mat)
