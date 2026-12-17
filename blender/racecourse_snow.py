"""Cycles snow on the approved 09–26 studies, applied only to shot-local copies."""

import bpy

from course_weather import _condition, _math, _mix, _smooth
from racecourse_views import STUDIES


SNOW_KEYS = {STUDIES[f"{number:02}"][0] + "@v1" for number in range(9, 27)}
_TRACK = {"Chartreuse", "Ryegrass", "Dirt oval", "Meadow", "Grass tips", "Worn fibres",
          "New growth", "Turf highlights", "Sward"}
_CLEAR = {"Stand.Bulb", "Stand.Off", "Stand.Screen", "Stand.Glass", "Stand.GreenGlass",
          "Textile.Gold type", "Cloud"}
_CROWNS = ("Crown", "Broadleaf", "Azalea.Dome", "Hedge", "Pine.Tier", "Boa tuft",
           "Boxwood", "Moss")


def _surface(obj, mat):
    # A colour used by text can also be used on the surrounding embroidery.
    if ("text" in obj or obj.name.startswith(("LED.", "Mask", "Satin", "Patch"))
            or mat.name in _CLEAR or mat.name.startswith("Textile.Card.")):
        return "clear"
    if mat.name in _TRACK:
        return "track"
    if mat.name.startswith(("Dry ", "Damp ")):
        return "dirt"
    if obj.name.startswith(_CROWNS) and not obj.name.startswith("Hedge.Trunk"):
        return "crown"
    if mat.name in ("Textile.Spring", "Stand.Turf", "Forest wool", "Olive binding"):
        return "verge"
    return "surface"


def _z(tree, vector):
    node = tree.nodes.new("ShaderNodeSeparateXYZ")
    tree.links.new(vector, node.inputs["Vector"])
    return node.outputs["Z"]


def _attribute(tree, name):
    attr = tree.nodes.new("ShaderNodeAttribute")
    attr.attribute_type = 'OBJECT'
    attr.attribute_name = name
    return attr.outputs["Fac"]


def _settle(mat, kind, cover, scale):
    tree = mat.node_tree
    amount = tree.nodes.new("ShaderNodeValue")
    amount.label = "SnowCover"
    amount.outputs[0].default_value = cover
    point = tree.nodes.new("ShaderNodeTexCoord").outputs["Object"]
    grain = tree.nodes.new("ShaderNodeTexNoise")
    grain.inputs["Scale"].default_value = scale
    grain.inputs["Detail"].default_value = 3.
    tree.links.new(point, grain.inputs["Vector"])
    # Sample the open hemisphere above the point to shelter seats under a roof,
    # the ground under a gate, and the inner folds of the fabric.
    sky = tree.nodes.new("ShaderNodeAmbientOcclusion")
    sky.samples = 4
    up = tree.nodes.new("ShaderNodeCombineXYZ")
    up.inputs["Z"].default_value = 1.
    tree.links.new(up.outputs[0], sky.inputs["Normal"])
    sky.inputs["Distance"].default_value = 7. / scale
    open_sky = sky.outputs["AO"]
    if kind == "crown":
        # Curls and silk have view-dependent ribbon normals. Use the top of
        # each local crown instead, including on the pile covering the mesh.
        offset = _math(tree, 'SUBTRACT', _z(tree, point), _attribute(tree, "snow_base"))
        height = _math(tree, 'MULTIPLY', offset, _attribute(tree, "snow_inverse_height"))
        drift = _math(tree, 'MULTIPLY', grain.outputs[0], .62)
        layer = _math(tree, 'ADD', height, drift)
        level = _math(tree, 'ADD', layer, _math(tree, 'MULTIPLY', amount.outputs[0], .54))
        powder = _smooth(tree, level, 1.23, 1.39)
        exposure = _math(tree, 'ADD', .71, _math(tree, 'MULTIPLY', open_sky, .29))
    else:
        normal = tree.nodes.new("ShaderNodeNewGeometry").outputs["Normal"]
        upward = _smooth(tree, _z(tree, normal), .05, .9)
        drift = _math(tree, 'MULTIPLY', grain.outputs[0], .86)
        layer = _math(tree, 'ADD', drift, _math(tree, 'MULTIPLY', amount.outputs[0], .47))
        level = _math(tree, 'ADD', layer, _math(tree, 'MULTIPLY', open_sky, .25))
        powder = _smooth(tree, level, .81, 1.02)
        exposure = _math(tree, 'MULTIPLY', upward, _smooth(tree, open_sky, .09, .72))
    factor = _math(tree, 'MULTIPLY', powder, exposure)
    if kind in ("dirt", "verge"):
        # Preserve hoofprints in the brushed surfaces and green fibres in the fringe.
        factor = _math(tree, 'MULTIPLY', factor, .39 if kind == "dirt" else .83)
    base = tree.nodes["Principled BSDF"].inputs["Base Color"]
    wet = base.links[0].from_socket
    tree.links.new(_mix(tree, factor, wet, (.95, .97, 1.)), base)


def snow_batch(weather, key, objects):
    """Return local handles in input order for asset_library._condition_tree."""
    cover = weather.look["snowCover"]
    if key not in SNOW_KEYS or not cover:
        raise ValueError(f"{key}: unsupported snow treatment")
    root = bpy.data.collections.new(key + "." + weather.code)
    root["racecourse_snow"] = cover
    copies = {}
    for source in objects:
        obj = source.copy()
        root.objects.link(obj)
        for slot in obj.material_slots:
            mat = slot.material
            kind = _surface(source, mat)
            if kind == "crown":
                heights = [corner[2] for corner in source.bound_box]
                if max(heights) <= min(heights):
                    raise ValueError(f"{key}: no crown height on {source.name}")
                obj["snow_base"] = min(heights)
                obj["snow_inverse_height"] = 1 / (max(heights) - min(heights))
            if (mat, kind) not in copies:
                local = _condition(mat, weather.look["wet"], kind == "track", None)
                if kind not in ("clear", "track"):
                    scale = .39 if key in ("hanshin_stand@v1", "venue_stands@v1") else 3.8
                    _settle(local, kind, cover, scale)
                copies[mat, kind] = local
            slot.link = 'OBJECT'
            slot.material = copies[mat, kind]
    return root
