"""Convert the linked winter plants for the JF shot copy."""
from pathlib import Path
import json
import sys
import bpy
from mathutils import Matrix

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from asset_library import Shoot
from export_ue_courses import Palette, Piece, write_abc, dump

out = Path(sys.argv[sys.argv.index('--')+1])
out.mkdir(exist_ok=True, parents=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.context.scene.render.engine = 'CYCLES'
model = Shoot(['winter@v1']).models['winter@v1']
bpy.context.scene.collection.children.link(model)
bpy.context.view_layer.update()
graph = bpy.context.evaluated_depsgraph_get()
colours = Palette(out)
colours.items = json.loads((out.parent/'props/palette.json').read_text(encoding='utf8'))
for entry in colours.items:
    if entry['name'].startswith('Azalea.'):
        entry['rgb'] = [.094, .122, .037]
items = {}
cache = []
for group in model.children:
    key = group.name.split('.')[-1]
    print(key, group.instance_offset, flush=True)
    obj = Piece(colours, group.name, False)
    obj.collect(group.all_objects, Matrix.Translation(-group.instance_offset),graph)
    arrays = obj.finish()
    xyz = arrays[0][:,[0,2,1]]*[1,1,-1]
    name = 'SM_December_'+key
    items[key] = dict(name=name, lo=xyz.min(0).tolist(), hi=xyz.max(0).tolist())
    cache.append((name, arrays))
bpy.ops.wm.read_factory_settings(use_empty=True)
for name, arrays in cache:
    write_abc(out, name, arrays)
dump(colours.path, colours.items)
dump(out/'winter.json',items)
print(items)
