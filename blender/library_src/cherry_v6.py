"""Turn the tips of the v5 boa back into their locks, retaining every fibre."""
import numpy as np

from cherry_blossom_v4 import scatter_v6
from cherry_v3 import profile_a, profile_b, profile_c
from cherry_v4 import make_tree
from cherry_v5 import BOA_V5


def _comb(label, local, t):
    if label not in {"Curl", "Down"}:
        return
    # Work in each lock's tangent frame. Ease the tips into the curl before
    # fitting the pile under the appliqués. Roots and the undercoat stay put.
    s = np.clip((t - .18) / .82, 0., 1.)[..., None]
    ease = s*s*(3. - 2.*s)
    local[:, :, 1:-1] += .23 * ease[:, :, 1:-1] * (
        local[:, :, :-2] + local[:, :, 2:] - 2*local[:, :, 1:-1])
    local += (.19 if label == "Down" else .34) * ease * (local.mean(axis=1, keepdims=True) - local)
    local[..., 2] -= (.015 if label == "Down" else .009) * s[..., 0]**2


def _feather(col):
    # A curve represents a wisp of wool. The loose end scatters less light
    # than the middle. Keep the v5 material for the short fibres below.
    mat = col.objects["Cherry.Panel0.Curl"].data.materials[0].copy()
    mat.name = "Cherry.SoftTips"
    nodes, link = mat.node_tree.nodes, mat.node_tree.links.new
    hair = nodes.new("ShaderNodeHairInfo")
    hair.location = (-240, 620)
    taper = nodes.new("ShaderNodeMapRange")
    taper.location = (0, 600)
    taper.interpolation_type = "SMOOTHSTEP"
    taper.inputs["From Min"].default_value = .13
    taper.inputs["From Max"].default_value = 1.
    taper.inputs["To Min"].default_value = .14
    taper.inputs["To Max"].default_value = .73
    link(hair.outputs["Intercept"], taper.inputs["Value"])
    # Blend optical coverage and light transmission on the same curve.
    # Reuse the v5 shadow switch so there is just one transparent closure.
    output = nodes["Material Output"]
    veil = output.inputs["Surface"].links[0].from_node
    weight = veil.inputs[0].links[0].from_node
    path = weight.inputs[0].links[0].from_node
    path.location = (0, 1040)
    shadow = nodes.new("ShaderNodeMath")
    shadow.operation = "MULTIPLY_ADD"
    shadow.location = (230, 660)
    # With taper t, the blend is t for the visible fibre, .60 + .36t in shadow.
    shadow.inputs[1].default_value = -.64
    shadow.inputs[2].default_value = .60
    link(taper.outputs[0], shadow.inputs[0])
    weight.operation = "MULTIPLY_ADD"
    weight.location = (450, 740)
    link(shadow.outputs[0], weight.inputs[1])
    link(taper.outputs[0], weight.inputs[2])
    veil.location = (710, 300)
    output.location = (950, 300)
    veil.inputs[2].links[0].from_node.location = (460, 120)
    base = veil.inputs[1].links[0].from_node
    base.location = (460, 340)
    base.inputs[2].links[0].from_node.location = (160, 300)
    base.inputs[1].links[0].from_node.inputs["Sheen Weight"].default_value = .82
    for o in col.objects:
        if o.name.startswith("Cherry.Panel") and o.name.endswith((".Curl", ".Down")):
            o.data.materials[0] = mat


def _tree(seed, profiles):
    col = make_tree(seed, profiles, BOA_V5, scatter_v6, _comb)
    _feather(col)
    return col


def build_cherry():
    return _tree(*profile_a())


def build_cherry_b():
    return _tree(*profile_b())


def build_cherry_c():
    return _tree(*profile_c())
