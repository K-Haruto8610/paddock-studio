"""Spring sakura. Open locks of crimped wool on a lightly stuffed backing."""
from dataclasses import dataclass
from math import tau

import numpy as np

from cherry_v3 import _panel, profile_a, profile_b, profile_c
from cherry_blossom_v4 import press, scatter
from cherry_stock_v4 import stock
from flora import _locks
from wool import _collection, _felt, _fibres, _surface


@dataclass(frozen=True)
class Pile:
    pitch: float
    radius: tuple
    turns: tuple
    loft: tuple
    spread: float
    flyaway: float
    layers: tuple
    nap: float
    transmission: float


BOA_V4 = Pile(
    pitch=.187, radius=(.028, .051), turns=(.53, 1.08), loft=(.089, .145),
    spread=.012, flyaway=.024,
    layers=(("Curl", 42, 11, .0038, .00342),
            ("Down", 20, 8, .0082, .00185),
            ("Base", 17, 6, .010, .00255)),
    nap=3550., transmission=.51,
)


def _soft_fibres(pile):
    mat = _felt("Cherry.Pastel", (.904, .48, .524))
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    surface = nodes["Principled BSDF"]
    surface.inputs["Sheen Weight"].default_value = .53
    surface.inputs["Sheen Tint"].default_value = (1., .824, .784, 1.)
    transmit = nodes.new("ShaderNodeBsdfTranslucent")
    transmit.inputs["Color"].default_value = (.99, .768, .711, 1.)
    soft = nodes.new("ShaderNodeMixShader")
    soft.inputs[0].default_value = .40
    links.new(surface.outputs[0], soft.inputs[1])
    links.new(transmit.outputs[0], soft.inputs[2])
    # Allow some daylight between the microscopic fibres represented by
    # each strand. Otherwise a few overlapping locks black out the backing.
    path = nodes.new("ShaderNodeLightPath")
    factor = nodes.new("ShaderNodeMath")
    factor.operation = 'MULTIPLY'
    factor.inputs[1].default_value = pile.transmission
    links.new(path.outputs["Is Shadow Ray"], factor.inputs[0])
    veil = nodes.new("ShaderNodeMixShader")
    through = nodes.new("ShaderNodeBsdfTransparent")
    links.new(factor.outputs[0], veil.inputs[0])
    links.new(soft.outputs[0], veil.inputs[1])
    links.new(through.outputs[0], veil.inputs[2])
    links.new(veil.outputs[0], nodes["Material Output"].inputs[0])
    return mat


def _tufts(col, mesh, profiles, index, dye, rng, flowers, pile, comb):
    roots, n = _locks(mesh, rng, pile.pitch)
    outer = np.ones(len(n), bool)
    for j, (_, centre, radii, _, _) in enumerate(profiles):
        if index != j:
            outer &= np.linalg.norm((roots - centre)/radii, axis=1) > .79
    roots, n = roots[outer], n[outer]
    u = np.cross(n, rng.normal(size=n.shape))
    u /= np.linalg.norm(u, axis=1, keepdims=True)
    frame = np.stack((u, np.cross(n, u), n), axis=1)
    shape = (len(n), 1, 1)
    radius = rng.uniform(*pile.radius, shape)
    spin = rng.choice([-1., 1.], shape)*rng.uniform(*pile.turns, shape)*tau
    loft = rng.uniform(*pile.loft, shape)
    lean = rng.uniform(-.066, .066, shape)
    # No solid strand inside the lock. Each filament starts at the cloth,
    # sweeps around a shared arc and trails away at a slightly different point.
    for label, count, steps, fuzz, weight in pile.layers:
        dist = (len(n), count, 1)
        t = np.linspace(0., 1., steps)[None, None, :]
        s = t * rng.uniform(.86, 1.08, dist)
        lift = 1 - np.exp(-5.8*s)
        phi = spin*(s-.32) + rng.normal(0., .32, dist)
        r = (radius + rng.normal(0., .016, dist))*(.43+.57*lift)
        x = r*np.cos(phi) + lean*s
        y = r*np.sin(phi) + rng.normal(0., pile.spread, dist)*s
        z = (loft + rng.normal(0., .016, dist))*lift - .010 + .026*np.sin(phi)*s
        if label == "Down":
            z += s*pile.flyaway
            x += s*rng.normal(0., .034, dist)
        if label == "Base":
            phi = rng.uniform(0., tau, dist) + t*2.2
            x, y = .084*np.cos(phi)*t, .084*np.sin(phi)*t
            z = -.006 + t*rng.uniform(.031, .074, dist)
        local = np.stack((x, y, z), -1)
        local += rng.normal(0., fuzz, local.shape) * lift[..., None]
        if comb is not None:
            comb(label, local, t)
        paths = roots[:, None, None] + local @ frame[:, None]
        press(paths, flowers)
        widths = weight*rng.uniform(.68, 1.2, (len(n)*count, 1))
        _fibres(col, mesh.name+"."+label, dye, paths.reshape(-1, steps, 3),
                widths*(1.-.90*t.reshape(1, steps)**5))


def make_tree(seed, profiles, pile, sew, comb):
    col = _collection("Cherry")
    col["seed"] = seed
    stock(col)
    mat = _felt("Cherry.Backing", (.928, .506, .541))
    panels = [_panel(col, mat, i, profile) for i, profile in enumerate(profiles)]
    flowers = sew(col, panels, seed)
    dye = _soft_fibres(pile)
    rng = np.random.default_rng(seed)
    for i, mesh in enumerate(panels):
        _tufts(col, mesh, profiles, i, dye, rng, flowers, pile, comb)
        # A brushed lining breaks up reflections between the curled tips.
        under = np.random.default_rng(seed*10+i)
        p, n = _surface(mesh, under, pile.nap)
        t = np.linspace(-.08, 1., 5)[None, :, None]
        d = n * under.uniform(.031, .093, (len(p), 1)) + under.normal(0., .030, p.shape)
        hair = p[:, None] + t*d[:, None]
        hair += under.normal(0., .009, hair.shape) * t
        _fibres(col, mesh.name+".Nap", dye, hair, [.0033, .0032, .0029, .0021, .00065])
    return col


def build_cherry():
    return make_tree(*profile_a(), BOA_V4, scatter, None)


def build_cherry_b():
    return make_tree(*profile_b(), BOA_V4, scatter, None)


def build_cherry_c():
    return make_tree(*profile_c(), BOA_V4, scatter, None)
