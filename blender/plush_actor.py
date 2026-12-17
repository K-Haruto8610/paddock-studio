"""Dress and pose a horse from a validated Shoot. No source model or builder import.

    actor = HorseActor(shoot, "horse@v1", scene.collection, name="demo",
                       coat="#926039", mane="#251e1b", blinker=False,
                       silks=silks_path, number=transparent_number_path)
    actor.root.location = x, y, z
    actor.pose(nod=head_angle, legs=(hind_left, hind_right, fore_left, fore_right))

For a hooded entry use "hooded@v1", blinker=True and hood="#b8343c"
(replace the example colour with the entry's actual hood colour).
Angles are radians in the app's +Y-up frame. Number and silk inputs use the
same orientation as the app's PNG canvases. Pack them into the working scene.
Static geometry, including all the hair curves, stays linked to the library.
"""
import math
import re
from pathlib import Path

import bpy
import numpy as np

from asset_library import Shoot, catalog


def _linear(code):
    if not isinstance(code, str) or not re.fullmatch(r'#[a-fA-F0-9]{6}', code):
        raise ValueError('Expected an sRGB colour in #rrggbb format')
    rgb = (v / 255 for v in bytes.fromhex(code[1:]))
    return tuple(s / 12.92 if s < .04045 else ((s + .055) / 1.055) ** 2.4 for s in rgb)


def _dye(mat, rgb):
    mat.diffuse_color = (*rgb, 1.)
    nodes = mat.node_tree.nodes
    nodes['Dye'].outputs[0].default_value = mat.diffuse_color
    nodes['Principled BSDF'].inputs['Sheen Tint'].default_value = (*(v ** .48 for v in rgb), 1.)


def _art(mat, image, *, panel):
    # The blanket runs all the way from one hem to the other. Mirror the single
    # web silk around its spine. Each number overlay already faces its own side.
    nodes, link = mat.node_tree.nodes, mat.node_tree.links.new

    def node(kind, x, y):
        obj = nodes.new(kind)
        obj.location = (x, y)
        return obj

    uv = node('ShaderNodeTexCoord', -1800, 760)
    xy = node('ShaderNodeSeparateXYZ', -1590, 760)
    link(uv.outputs['UV'], xy.inputs[0])
    v = node('ShaderNodeMath', -1360, 670)
    v.operation = 'SUBTRACT' if panel else 'PINGPONG'
    if panel:
        v.inputs[0].default_value = 1.
        link(xy.outputs['Y'], v.inputs[1])
    else:
        twice = node('ShaderNodeMath', -1550, 530)
        twice.operation = 'MULTIPLY'
        twice.inputs[1].default_value = 2.
        link(xy.outputs['Y'], twice.inputs[0])
        link(twice.outputs[0], v.inputs[0])
        v.inputs[1].default_value = 1.
    coords = node('ShaderNodeCombineXYZ', -1120, 760)
    link(xy.outputs['X'], coords.inputs['X'])
    link(v.outputs[0], coords.inputs['Y'])
    tex = node('ShaderNodeTexImage', -880, 760)
    tex.image = image
    tex.extension = 'EXTEND'
    link(coords.outputs[0], tex.inputs['Vector'])
    bsdf = nodes['Principled BSDF']
    link(tex.outputs['Color'], bsdf.inputs['Base Color'])
    if panel:
        link(tex.outputs['Alpha'], bsdf.inputs['Alpha'])


def _image(path, *, panel):
    file = Path(path).resolve(strict=True)
    image = bpy.data.images.load(str(file), check_existing=False)
    if min(image.size) <= 0 or (panel and image.depth not in (32, 64, 128)):
        bpy.data.images.remove(image)
        raise ValueError(f'Invalid artwork or missing alpha channel: {file}')
    if panel:
        pixels = np.empty(len(image.pixels), dtype=np.float32)
        image.pixels.foreach_get(pixels)
        alpha = pixels[3::4]
        if not np.isfinite(alpha).all() or alpha.min() != 0. or alpha.max() <= 0.:
            bpy.data.images.remove(image)
            raise ValueError('The number overlay must have both visible and transparent areas')
    image.pack()
    return image


def _objects(source, name, materials):
    # Local object handles and one local copy of the pose node graph per horse.
    # Keep the expensive mesh and hair datablocks shared. Remap every Object
    # Info node and parent so no horse can inherit another horse's angles.
    col = bpy.data.collections.new(name)
    clones = {o: o.copy() for o in source.objects}
    groups = {}
    for original, local in clones.items():
        col.objects.link(local)
        if original.parent:
            local.parent = clones[original.parent]
            # Reparenting resets Blender's inverse. The original head pieces
            # were authored in horse space, with a nonzero neck pivot.
            local.matrix_parent_inverse = original.matrix_parent_inverse.copy()
        for slot in local.material_slots:
            role = slot.material.get('role')
            if role in materials:
                slot.link = 'OBJECT'
                slot.material = materials[role]
        for mod in local.modifiers:
            if mod.type != 'NODES':
                continue
            group = mod.node_group
            if group not in groups:
                groups[group] = group.copy()
                for node in groups[group].nodes:
                    if node.bl_idname == 'GeometryNodeObjectInfo':
                        target = node.inputs['Object']
                        target.default_value = clones[target.default_value]
            mod.node_group = groups[group]
    return col, {ob.name: local for ob, local in clones.items()}


class HorseActor:
    """Independent pose and costume for one bare-headed or hooded entry."""

    def __init__(self, shoot: Shoot, key, parent, *, name, coat, mane, blinker, silks, number, hood=None):
        model, version = catalog.split_key(key)
        if (not isinstance(shoot, Shoot) or key not in shoot.models
                or version not in catalog.HORSE_VERSIONS.get(model, ())):
            raise ValueError('Expected a supported horse from the validated shot list')
        if blinker is not (model == 'hooded') or blinker != (hood is not None):
            raise ValueError('Use blinker=True and an explicit hood colour only for the hooded model')
        if not name or name in bpy.data.objects:
            raise ValueError('Use a distinct name for each horse')
        source = shoot.models[key]
        fur, hair = _linear(coat), _linear(mane)
        dyes = {'Velour': fur, 'Nap': fur, 'Ears': fur, 'Mane': hair,
                'Thread': tuple(v * .36 for v in fur)}
        if blinker:
            cap = _linear(hood)
            dyes.update(Hood=cap, Ears=cap, HoodThread=tuple(.048 + v * .95 for v in cap))
        slots = {slot.material.get('role'): slot.material for obj in source.objects for slot in obj.material_slots}
        silk_map = _image(silks, panel=False)
        try:
            number_map = _image(number, panel=True)
        except Exception:
            bpy.data.images.remove(silk_map)
            raise
        self.materials = {role: slots[role].copy() for role in (*dyes, 'Silks', 'Number')}
        for role, rgb in dyes.items():
            _dye(self.materials[role], rgb)
        _art(self.materials['Silks'], silk_map, panel=False)
        _art(self.materials['Number'], number_map, panel=True)
        self.collection, self.parts = _objects(source, name, self.materials)
        self.root = bpy.data.objects.new(name, None)
        self.root.instance_type = 'COLLECTION'
        self.root.instance_collection = self.collection
        self.root['model_key'] = key
        parent.objects.link(self.root)

    def pose(self, *, nod, legs):
        """Set absolute angles. Never accumulate deltas or rotate the shared source."""
        angles = (nod, *legs)
        if len(angles) != 5 or not all(math.isfinite(v) for v in angles):
            raise ValueError('Expected one finite head angle and four finite leg angles')
        names = ('horse_head', 'horse_leg_HL', 'horse_leg_HR', 'horse_leg_FL', 'horse_leg_FR')
        for name, angle in zip(names, angles, strict=True):
            self.parts[name].rotation_euler.y = -angle
