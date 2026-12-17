"""Workshop photos of the stored collections on linen. No asset builders or race data."""
import argparse
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from asset_library import _instance, _link, catalog
from build_asset import TEXTILE_VERSIONS, light, reset, setup_studio


def linen(*, wall, portrait):
    """Fine, uneven warp and weft on the floor and behind the models."""
    mat = bpy.data.materials.new("Linen")
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    shader = nodes["Principled BSDF"]
    shader.inputs["Roughness"].default_value = .91
    coord = nodes.new("ShaderNodeTexCoord").outputs["Object"]
    noise = nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 6.
    noise.inputs["Detail"].default_value = 4.
    links.new(coord, noise.inputs["Vector"])
    yarn = nodes.new("ShaderNodeMath")
    yarn.operation = "MULTIPLY"
    for i, axis in enumerate(("X", "Y")):
        weave = nodes.new("ShaderNodeTexWave")
        weave.bands_direction = axis
        weave.inputs["Scale"].default_value = ((7.7, 6.9) if portrait else (5., 5.8))[i]
        weave.inputs["Distortion"].default_value = 4.6 if portrait else 1.4
        weave.inputs["Detail Scale"].default_value = 5.1 if portrait else 2.4
        links.new(coord, weave.inputs["Vector"])
        links.new(weave.outputs["Fac"], yarn.inputs[i])
    bump = nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = .39
    bump.inputs["Distance"].default_value = .011
    links.new(yarn.outputs[0], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], shader.inputs["Normal"])
    mix = nodes.new("ShaderNodeMixRGB")
    mix.inputs[1].default_value = (.44, .32, .208, 1.)
    mix.inputs[2].default_value = (.69, .57, .43, 1.)
    links.new(noise.outputs["Fac"], mix.inputs[0])
    links.new(mix.outputs[0], shader.inputs["Base Color"])
    if wall and portrait:
        # A distant, plain cloth behind the close-up.
        bump.inputs["Strength"].default_value = .01
        noise.inputs["Scale"].default_value = 1.
        mix.inputs[1].default_value = (.29, .239, .182, 1.)
        mix.inputs[2].default_value = (.39, .325, .25, 1.)
    elif portrait:
        # The linen threads also change the colour where they cross, so the
        # surface remains legible at the grazing angle of the portrait.
        bump.inputs["Strength"].default_value = .53
        bump.inputs["Distance"].default_value = .017
        warp = nodes.new("ShaderNodeMixRGB")
        warp.blend_type = "MULTIPLY"
        warp.inputs[0].default_value = .28
        links.new(mix.outputs[0], warp.inputs[1])
        links.new(yarn.outputs[0], warp.inputs[2])
        slub = nodes.new("ShaderNodeTexNoise")
        slub.inputs["Scale"].default_value = 125.
        slub.inputs["Detail"].default_value = 2.
        links.new(coord, slub.inputs["Vector"])
        pigment = nodes.new("ShaderNodeMixRGB")
        pigment.blend_type = "OVERLAY"
        pigment.inputs[0].default_value = .74
        links.new(warp.outputs[0], pigment.inputs[1])
        links.new(slub.outputs["Fac"], pigment.inputs[2])
        links.new(pigment.outputs[0], shader.inputs["Base Color"])
    elif wall:
        links.new(mix.outputs[0], shader.inputs["Emission Color"])
        shader.inputs["Emission Strength"].default_value = .19
    return mat


def photo(library, suffix, yaw, out, device, portrait):
    reset()
    scene = bpy.context.scene
    setup_studio(scene, device)
    trees = [("cherry", 0.)] if portrait else [("cherry", -2.30), ("ginkgo", 2.30)]
    for species, x in trees:
        key = species + suffix + "@" + TEXTILE_VERSIONS[species]
        info = catalog.check_asset(library, key)
        col = _link(library.joinpath(*catalog.split_key(key)), info["collection"])
        _instance(scene.collection, col, (x, 0, 0), math.radians(yaw), 1.)
    centre = Vector((0., 0., 1.94 if portrait else 2.03))
    bpy.ops.mesh.primitive_plane_add(size=40., location=(0., 0., -.001),
                                    rotation=(0., 0., .17 if portrait else 0.))
    bpy.context.object.data.materials.append(linen(wall=False, portrait=portrait))
    wall_y = 11.40 if portrait else 10.
    bpy.ops.mesh.primitive_plane_add(size=40., location=(0., wall_y, 0.), rotation=(math.pi/2, 0., 0.))
    bpy.context.object.data.materials.append(linen(wall=True, portrait=portrait))
    light(scene, centre, 6.2)
    scene.world.node_tree.nodes["Background"].inputs["Strength"].default_value = .84
    scene.view_settings.exposure = -.12
    if portrait:
        # A higher side window and a soft front bounce keep the stitching
        # legible without whitening the loose fibres along the left shoulder.
        scene.objects["Day"].location = (-6.35, -1.45, 6.64)
        scene.objects["Day"].rotation_euler = (centre - scene.objects["Day"].location).to_track_quat('-Z', 'Y').to_euler()
        scene.objects["Day"].data.energy = 1740.
        scene.objects["Day"].data.color = (1., .965, .925)
        scene.objects["Day"].data.size = 4.18
        scene.objects["Rim"].location = (-2.9, 4.8, 7.2)
        scene.objects["Rim"].rotation_euler = (centre - scene.objects["Rim"].location).to_track_quat('-Z', 'Y').to_euler()
        scene.objects["Rim"].data.energy = 565.
        bounce = scene.objects["Window"]
        bounce.location = (1.1, -4.9, 5.05)
        bounce.rotation_euler = (Vector((.30, -1., 3.19)) - bounce.location).to_track_quat('-Z', 'Y').to_euler()
        bounce.data.energy = 89.
        bounce.data.size = 3.6
        bounce.data.color = (1., .98, .965)
        scene.world.node_tree.nodes["Background"].inputs["Strength"].default_value = .73
        scene.view_settings.look = "AgX - Medium High Contrast"
        scene.view_settings.exposure = .10
    cam = bpy.data.cameras.new("Textiles")
    if portrait:
        cam.type = "PERSP"
        cam.lens = 72.
        cam.dof.use_dof = True
        # Focus on the embroidery. Match a tabletop depth of field on the
        # full-height library model, keeping individual fibres in front sharp.
        cam.dof.focus_distance = 10.38
        cam.dof.aperture_fstop = .95
    else:
        cam.type = "ORTHO"
        cam.ortho_scale = 9.64
    camera = bpy.data.objects.new(cam.name, cam)
    scene.collection.objects.link(camera)
    camera.location = centre + Vector((0., -11.5, 1.34) if portrait else (0., -15., 2.08))
    camera.rotation_euler = (centre - camera.location).to_track_quat('-Z', 'Y').to_euler()
    scene.camera = camera
    scene.cycles.samples = 64
    scene.render.resolution_x = 1200 if portrait else 1920
    scene.render.resolution_y = 1600 if portrait else 1000
    scene.render.filepath = str(out.resolve())
    bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, default=catalog.LIBRARY)
    parser.add_argument("--variant", choices=("A", "B", "C"), required=True)
    parser.add_argument("--portrait", action="store_true", help="close-up of the cherry on its own")
    parser.add_argument("--yaw", type=float, required=True)
    parser.add_argument("--device", choices=("CPU", "OPTIX"), required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--")+1:])
    if args.out.suffix.lower() != ".jpg" or args.out.exists():
        parser.error("use a new .jpg file")
    photo(args.library.resolve(), {"A": "", "B": "_b", "C": "_c"}[args.variant],
          args.yaw, args.out, args.device, args.portrait)
