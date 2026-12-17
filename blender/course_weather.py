"""Cycles weather for one shot. Seed geometry and intensities come from app/raceWeather.ts."""
import json
import math
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

from asset_library import catalog

DATA = Path(__file__).resolve().parent / "weather_data"
LOOKS = json.loads((DATA / "looks.json").read_bytes())


def _rgb(hex_code):
    values = np.array(list(bytes.fromhex(hex_code.lstrip('#'))))/255.
    return np.where(values <= .04045, values/12.92, ((values+.055)/1.055)**2.4)


def _math(tree, op, a, b):
    node = tree.nodes.new("ShaderNodeMath")
    node.operation = op
    for i, value in enumerate((a, b)):
        if isinstance(value, bpy.types.NodeSocket):
            tree.links.new(value, node.inputs[i])
        else:
            node.inputs[i].default_value = value
    return node.outputs[0]


def _mix(tree, factor, a, b):
    mix = tree.nodes.new("ShaderNodeMixRGB")
    tree.links.new(factor, mix.inputs[0])
    for idx, value in enumerate((a, b), 1):
        if isinstance(value, bpy.types.NodeSocket):
            tree.links.new(value, mix.inputs[idx])
        else:
            mix.inputs[idx].default_value = (*value[:3], 1.)
    return mix.outputs[0]


def _smooth(tree, source, low, high):
    remap = tree.nodes.new("ShaderNodeMapRange")
    remap.interpolation_type = 'SMOOTHSTEP'
    remap.inputs["From Min"].default_value = low
    remap.inputs["From Max"].default_value = high
    tree.links.new(source, remap.inputs["Value"])
    return remap.outputs[0]


def _sky(scene, look, direction):
    """The direct sun and the visible sky share a direction fixed in course space."""
    world = bpy.data.worlds.new("Course sky")
    scene.world = world
    tree = world.node_tree
    bg = tree.nodes["Background"]
    view = tree.nodes.new("ShaderNodeTexCoord").outputs["Generated"]
    noise = tree.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 5.6
    noise.inputs["Detail"].default_value = 5.
    tree.links.new(view, noise.inputs["Vector"])
    haze = _rgb(look["murkColour"])
    murk, grey = look["murk"], look["grey"]
    blue = np.array((.295, .61, .93))*(1-murk) + haze*murk
    cover = .42 if look["cover"] < 0 else look["cover"]
    threshold = .78 - .48 * cover
    clouds = _smooth(tree, noise.outputs["Fac"], threshold, threshold + .165)
    cotton = np.array((1.02, 1., .962))*(1-grey) + haze*.60*grey
    sky = _mix(tree, clouds, blue, cotton)
    dot = tree.nodes.new("ShaderNodeVectorMath")
    dot.operation = 'DOT_PRODUCT'
    tree.links.new(view, dot.inputs[0])
    dot.inputs[1].default_value = -direction
    disc = _smooth(tree, dot.outputs["Value"], .99965, .99991)
    sky = _mix(tree, _math(tree, 'MULTIPLY', disc, look["sun"]), sky, (5., 4.52, 3.8))
    # Use a soft, neutral diffuse sky for the cloth and brighter colours for the visible sky.
    path = tree.nodes.new("ShaderNodeLightPath")
    fill = np.array((.91, .95, 1.)) * (1.04 - .29*grey) * look["skyLight"]
    tree.links.new(_mix(tree, path.outputs["Is Camera Ray"], fill, sky), bg.inputs["Color"])
    bg.inputs["Strength"].default_value = 1.
    sun = bpy.data.lights.new("Course sun", 'SUN')
    sun.energy = 4.2 * look["sunLight"]
    sun.angle = .065 + .72 * (1-look["shadow"])
    sun.color = (1., .89 + .10*murk, .74 + .26*murk)
    lamp = bpy.data.objects.new(sun.name, sun)
    lamp.rotation_euler = (-direction).to_track_quat('-Z', 'Y').to_euler()
    scene.collection.objects.link(lamp)
    # Expose a separate Mist pass for the distant landscape compositor.
    scene.world.mist_settings.start = look["fog"][0]
    scene.world.mist_settings.depth = look["fog"][1] - look["fog"][0]
    scene.world.mist_settings.falloff = 'LINEAR'
    scene.view_layers[0].use_pass_mist = True


def _condition(mat, wet, turf, snow):
    local = mat.copy()
    tree = local.node_tree
    shader = tree.nodes["Principled BSDF"]
    base = shader.inputs["Base Color"]
    colour = base.links[0].from_socket if base.is_linked else tuple(base.default_value)
    coef = 1 - (.18 if turf else .30) * wet
    dye = tree.nodes.new("ShaderNodeMixRGB")
    dye.blend_type = 'MULTIPLY'
    dye.inputs[0].default_value = 1.
    dye.inputs[2].default_value = (coef, coef, coef, 1.)
    if isinstance(colour, tuple):
        dye.inputs[1].default_value = colour
    else:
        tree.links.new(colour, dye.inputs[1])
    shader.inputs["Roughness"].default_value *= 1 - (.30 if turf else .45) * wet
    result = dye.outputs[0]
    if snow:
        # Use the actual shading point in prototype space, also for the fuzzy curves.
        # A single noisy height field covers the backing and pile across each crown.
        low, high, amount = snow
        point = tree.nodes.new("ShaderNodeTexCoord").outputs["Object"]
        xyz = tree.nodes.new("ShaderNodeSeparateXYZ")
        tree.links.new(point, xyz.inputs["Vector"])
        grain = tree.nodes.new("ShaderNodeTexNoise")
        grain.inputs["Scale"].default_value = 4.
        tree.links.new(point, grain.inputs["Vector"])
        height = _math(tree, 'ADD', xyz.outputs["Z"], _math(tree, 'MULTIPLY', grain.outputs[0], .27))
        line = high - (high-low)*amount + .135
        result = _mix(tree, _smooth(tree, height, line-.06, line+.025), result, (.95, .97, 1.))
    tree.links.new(result, base)
    return local


def _fall_material(look):
    mat = bpy.data.materials.new("Falling " + look["falling"])
    tree = mat.node_tree
    tree.nodes.clear()
    link = tree.links.new
    alpha = tree.nodes.new("ShaderNodeAttribute")
    alpha.attribute_name = 'fall_alpha'
    opacity = alpha.outputs['Fac']
    snow = look["falling"] == "snow"
    if snow:
        uv = tree.nodes.new("ShaderNodeAttribute")
        uv.attribute_name = 'fall_radial'
        length = tree.nodes.new("ShaderNodeVectorMath")
        length.operation = 'LENGTH'
        link(uv.outputs["Vector"], length.inputs[0])
        radial = _smooth(tree, length.outputs["Value"], .3, 1.)
        opacity = _math(tree, 'MULTIPLY', opacity, _math(tree, 'SUBTRACT', 1., radial))
    mix = tree.nodes.new("ShaderNodeMixShader")
    emission = tree.nodes.new("ShaderNodeEmission")
    emission.inputs["Color"].default_value = (.97, .98, 1., 1.) if snow else (.86, .9, .94, 1.)
    emission.inputs["Strength"].default_value = 1.55 if snow else 1.1
    link(opacity, mix.inputs[0])
    link(tree.nodes.new("ShaderNodeBsdfTransparent").outputs[0], mix.inputs[1])
    link(emission.outputs[0], mix.inputs[2])
    link(mix.outputs[0], tree.nodes.new("ShaderNodeOutputMaterial").inputs["Surface"])
    return mat


def _fade(value):
    u = np.clip(value, 0., 1.)
    return u*u*(3-2*u)


def _particles(look):
    snow = look["falling"] == "snow"
    data = np.fromfile(DATA / (look["falling"] + ".f32"), dtype="<f4").reshape(-1, 4)
    count = look["count"]
    if len(data) < count:
        raise ValueError("incomplete weather data")
    mesh = bpy.data.meshes.new(look["falling"])
    mesh.vertices.add(4*count)
    mesh.loops.add(4*count)
    mesh.polygons.add(count)
    mesh.loops.foreach_set("vertex_index", np.arange(count*4, dtype=np.int32))
    mesh.polygons.foreach_set("loop_start", np.arange(0, count*4, 4, dtype=np.int32))
    mesh.attributes.new('fall_alpha', 'FLOAT', 'POINT')
    if snow:
        uv = np.tile([[-1,-1,0], [1,-1,0], [1,1,0], [-1,1,0]], (count,1)).astype(np.float32)
        mesh.attributes.new('fall_radial', 'FLOAT_VECTOR', 'POINT').data.foreach_set("vector", uv.ravel())
    mesh.materials.append(_fall_material(look))
    obj = bpy.data.objects.new("Weather." + look["falling"], mesh)
    obj.visible_shadow = obj.visible_diffuse = obj.visible_glossy = False
    obj.visible_transmission = obj.visible_volume_scatter = False
    return obj, data[:count].astype(np.float64)


class Weather:
    """Create one sky in a fresh Cycles scene before placing scenery. No implicit wall clock."""

    def __init__(self, scene, code, *, sun_direction):
        direction = Vector(sun_direction)
        if (scene.render.engine != 'CYCLES' or len(direction) != 3 or direction.z <= 0
                or not all(math.isfinite(v) for v in direction)):
            raise ValueError("Expected Cycles and the above-horizon vector from ground to sun")
        self.look = LOOKS[code]
        self.scene = scene
        self.code = code
        self.effect = None
        _sky(scene, self.look, direction.normalized())
        if self.look["falling"]:
            self.effect, self.seeds = _particles(self.look)
            self.effect.hide_render = True
            scene.collection.objects.link(self.effect)

    def condition(self, key, col):
        """Copy object handles and materials once per release. Source geometry stays linked."""
        model = catalog.split_key(key)[0]
        wet = self.look["wet"]
        if not wet or model in catalog.HORSE_VERSIONS:
            return col
        cover = self.look["snowCover"]
        # Measured local snow line limits for retained foliage on these specific releases.
        limits = {"pine@v1": (2.54, 3.56), "hedge@v1": (.82, 1.03)}.get(key)
        if cover and not limits and model not in ("turf", "rail"):
            raise ValueError(f"{key}: check winter compatibility before using snowfall")
        local = bpy.data.collections.new(key + "." + self.code)
        copies = {}
        for source in col.objects:
            obj = source.copy()
            local.objects.link(obj)
            for slot in obj.material_slots:
                mat = slot.material
                if mat not in copies:
                    snow = None
                    if cover and limits and mat.name in ("Pine.Spruce", "Hedge.Moss"):
                        snow = (*limits, cover)
                    copies[mat] = _condition(mat, wet, model == 'turf', snow)
                slot.link = 'OBJECT'
                slot.material = copies[mat]
        return local

    def update(self, camera, race_seconds):
        """Set absolute particle positions after camera motion and before each render."""
        if not math.isfinite(race_seconds):
            raise ValueError("non-finite race time")
        if self.effect is None:
            return
        self.scene.view_layers[0].update()
        look = self.look
        mat = camera.matrix_world
        center = np.array(mat.translation)
        cam = center[[0,2,1]] * (1,1,-1)
        box = np.array(look["box"])
        fall = np.array(look["velocity"])
        s = self.seeds[:,3,None]
        pos = self.seeds[:,:3] + fall*race_seconds*(.8 + .4*s)
        pos = cam + np.mod(pos-cam, box) - .5*box
        snow = look["falling"] == 'snow'
        if snow:
            phase = race_seconds*(.6+.5*s) + s*40
            pos[:,0:1] += .35*np.sin(phase)
            pos[:,2:3] += .35*np.cos(.8*phase)
        delta = pos-cam
        edge = np.max(np.abs(delta)/(.5*box), axis=1, keepdims=True)
        distance = np.linalg.norm(delta, axis=1, keepdims=True)
        alpha = look["opacity"] * _fade((1-edge)/.4) * _fade((distance-.4)/1.6)
        p = pos[:,[0,2,1]]*(1,-1,1)
        axes = np.array(mat.to_quaternion().to_matrix())
        right, up, forward = axes[:,0], axes[:,1], -axes[:,2]
        depth = ((p-center)@forward)[:,None]
        width = self.scene.render.resolution_x * self.scene.render.resolution_percentage/100.
        if camera.data.type not in ('ORTHO', 'PERSP'):
            raise ValueError("Expected an orthographic or perspective camera")
        corners = camera.data.view_frame(scene=self.scene)
        pixel = (max(c.x for c in corners)-min(c.x for c in corners)) / width
        if camera.data.type == 'PERSP':
            pixel = pixel * np.maximum(depth,.05) / abs(corners[0].z)
        if snow:
            r = .5*np.clip(.07+.11*s, 1.5*pixel, 28.*pixel)
            x, y = r*right, r*up
            verts = (p-x-y, p+x-y, p+x+y, p-x+y)
            alpha = np.repeat(alpha, 4, axis=1)
        else:
            streak = np.minimum(look["length"]*(.6+.6*s), .036*depth.clip(min=0))
            tail = p - fall[[0,2,1]]*(1,-1,1)/np.linalg.norm(fall)*streak
            x = .54*pixel*right
            verts = (p-x, p+x, tail+x, tail-x)
            alpha = alpha * (1., 1., .4, .4)
        mesh = self.effect.data
        mesh.vertices.foreach_set("co", np.stack(verts, axis=1).astype(np.float32).ravel())
        mesh.attributes["fall_alpha"].data.foreach_set("value", alpha.astype(np.float32).ravel())
        mesh.update()
        self.effect.hide_render = False
