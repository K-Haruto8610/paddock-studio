"""Blender smoke test. Uses temporary swatches, never an owner's approval record.

blender -b --factory-startup --python-exit-code 1 -P blender/library_src/plush_check.py
"""
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from asset_library import Shoot, catalog
from plush_actor import HorseActor


def swatch(folder, name, transparent):
    image = bpy.data.images.new(name, width=8, height=8, alpha=True)
    image.pixels[:] = ([.2, .4, .9, 0. if transparent else 1.] + [1., .8, .1, 1.]) * 32
    image.filepath_raw = str(folder / (name + '.png'))
    image.file_format = 'PNG'
    image.save()
    path = Path(image.filepath_raw)
    bpy.data.images.remove(image)
    return path


def expect_rejection(fn):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError('Invalid costume or pose was accepted')


def snapshot(actor):
    bpy.context.view_layer.update()
    graph = bpy.context.evaluated_depsgraph_get()
    mesh = actor.parts['horse_body'].evaluated_get(graph).data
    p = np.empty((len(mesh.vertices), 3), dtype=np.float32)
    mesh.vertices.foreach_get('co', p.ravel())
    assert np.isfinite(p).all()
    return p


def check(shoot, key, cloth, label):
    scene = bpy.context.scene
    source = shoot.models[key]
    assert source.library
    expect_rejection(lambda: shoot.place(key, scene.collection, location=(0, 0, 0), yaw=0, scale=1))
    hooded = catalog.split_key(key)[0] == 'hooded'
    default = '#b8343c' if hooded else None
    n_images = len(bpy.data.images)

    def actor(name, coat, number, blinker=hooded, hood=default):
        return HorseActor(shoot, key, scene.collection, name=key + name, coat=coat, mane='#171313',
                          blinker=blinker, hood=hood, silks=cloth, number=number)

    expect_rejection(lambda: actor('Flag', '#ffffff', label, blinker=not hooded))
    expect_rejection(lambda: actor('Hood', '#ffffff', label, hood=None if hooded else '#123456'))
    expect_rejection(lambda: actor('Opaque', '#ffffff', cloth))
    expect_rejection(lambda: actor('Bad colour', 'invalid', label))
    a = actor('First', '#b8773c', label)
    b = actor('Second', '#45332c', label, hood='#2a2b30' if hooded else None)
    expect_rejection(lambda: actor('First', '#ffffff', label))
    assert len(bpy.data.images) == n_images + 4 and all(im.packed_file for im in bpy.data.images)
    assert a.root.instance_collection == a.collection and b.root.instance_collection == b.collection
    for name, ob in a.parts.items():
        src = source.objects[name]
        assert ob.data == b.parts[name].data == src.data
        assert ob.matrix_parent_inverse == src.matrix_parent_inverse
        if src.parent:
            assert ob.parent == a.parts[src.parent.name]
        for mod in ob.modifiers:
            if mod.type == 'NODES':
                assert mod.node_group != b.parts[name].modifiers[mod.name].node_group
                for node in mod.node_group.nodes:
                    if node.bl_idname == 'GeometryNodeObjectInfo':
                        assert node.inputs['Object'].default_value in a.parts.values()
    for role in a.materials:
        assert a.materials[role] != b.materials[role] and not a.materials[role].library
    if hooded:
        assert 'horse_mane_guides_menko' in a.parts and 'horse_mane_guides' not in a.parts
        assert a.materials['Hood'].diffuse_color[:] == a.materials['Ears'].diffuse_color[:]
        assert a.materials['Hood'].diffuse_color[:] != b.materials['Hood'].diffuse_color[:]
        assert a.parts['horse_hood_seams'].parent == a.parts['horse_head']
        assert a.parts['horse_menko'].parent == a.parts['horse_head']
    else:
        assert 'horse_menko' not in a.parts and 'horse_mane_guides' in a.parts
    rest = snapshot(a)
    assert np.array_equal(rest, snapshot(b))
    source_head = source.objects['horse_head'].rotation_euler.y
    a.pose(nod=-.11, legs=(-.22, .39, -.41, .32))
    posed = snapshot(a)
    assert not np.array_equal(posed, rest) and np.array_equal(snapshot(b), rest)
    assert source.objects['horse_head'].rotation_euler.y == source_head
    expect_rejection(lambda: a.pose(nod=0., legs=(0., 0., float('nan'), 0.)))
    assert np.array_equal(snapshot(a), posed)
    a.pose(nod=0., legs=(0.,) * 4)
    assert np.array_equal(snapshot(a), rest)
    print(key, 'linked geometry, local costume, independent and reversible poses')


if __name__ == '__main__':
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.render.engine = 'CYCLES'
    keys = [f'{model}@{version}' for model, versions in catalog.HORSE_VERSIONS.items()
            for version in sorted(versions)]
    items = {key: catalog.check_asset(catalog.LIBRARY, key) for key in keys}
    # This is a unit test of actor bindings, not a release or render.
    with patch.object(catalog, 'ready', return_value=items) as gate:
        shoot = Shoot(keys)
        gate.assert_called_once_with(catalog.LIBRARY, keys)
    with tempfile.TemporaryDirectory() as directory:
        cloth = swatch(Path(directory), 'cloth', False)
        label = swatch(Path(directory), 'number', True)
        for key in keys:
            check(shoot, key, cloth, label)
            assert catalog.check_asset(catalog.LIBRARY, key) == items[key]
