"""Bring reusable miniature racecourses into a dedicated UE 5.9 project."""
import hashlib
import importlib
import json
import math
import os
from pathlib import Path
import struct
import sys
import time
import traceback
import zlib

import unreal as u

sys.path.insert(0, str(Path(__file__).resolve().parent))
import capture
importlib.reload(capture)

base = Path(os.environ['PADDOCK_BASE'])
exports = base/'export'
sets = Path(os.environ['PADDOCK_SETS'])
out = Path(os.environ['PADDOCK_OUT'])
out.mkdir(exist_ok=True, parents=True)
job = os.environ['PADDOCK_JOB']
mode = os.environ['PADDOCK_MODE']
ids = os.environ.get('PADDOCK_COURSES', '').split()
if not ids:
    ids = sorted(f.parent.name for f in sets.glob('*/set.json'))
log = (base/(job+'.txt')).open('w', encoding='utf8')
level = u.get_editor_subsystem(u.LevelEditorSubsystem)
actors = u.get_editor_subsystem(u.EditorActorSubsystem)
assets = u.EditorAssetLibrary
tools = u.AssetToolsHelpers.get_asset_tools()
M = u.MaterialEditingLibrary
V, R, C = u.Vector, u.Rotator, u.LinearColor
clock = time.monotonic()


def note(*parts):
    print(round(time.monotonic()-clock, 2), *parts, file=log, flush=True)


def props(obj, **kwargs):
    for k, v in kwargs.items():
        obj.set_editor_property(k, v)
    return obj


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def load(path):
    item = assets.load_asset(path)
    if not item:
        raise ValueError(path)
    return item


def save(obj):
    if not assets.save_loaded_asset(obj, False):
        raise RuntimeError('could not save '+obj.get_name())


def import_file(file, dest, options=None):
    assetpath = dest+'/'+file.stem
    if not assets.does_asset_exist(assetpath):
        task = props(u.AssetImportTask(), filename=str(file), automated=True,
                     destination_path=dest, save=True, replace_existing=False)
        if options:
            task.options = options
            task.factory = u.AlembicImportFactory()
        tools.import_asset_tasks([task])
        note('import', file.name, task.imported_object_paths)
    return load(assetpath)


def mesh(item):
    abc = u.AbcImportSettings()
    abc.import_type = u.AlembicImportType.STATIC_MESH
    abc.conversion_settings = u.AbcConversionSettings(preset=u.AbcConversionPreset.CUSTOM,
        scale=V(1,1,1), rotation=V(0,0,0), flip_v=True, flip_u=False)
    abc.static_mesh_settings = props(abc.static_mesh_settings, generate_lightmap_u_vs=False)
    abc.sampling_settings = props(abc.sampling_settings, frame_start=0, frame_end=1, skip_empty=False)
    obj = import_file(exports/(item['name']+'.abc'), '/Game/CourseMeshes', abc)
    if not isinstance(obj, u.StaticMesh):
        raise ValueError(item['name'])
    box = obj.get_bounding_box()
    bounds = [box.min, box.max]
    delta = max(abs(getattr(q, k)-x) for q, arr in zip(bounds, [item['lo'], item['hi']])
                for k,x in zip('xyz', arr))
    if delta > 1:
        raise ValueError((item['name'], delta, bounds, item['lo'], item['hi']))
    return obj


def palette_image(rows):
    # UV at the centre of a 32x32 cell, padded against interpolation.
    def channel(x):
        return round(255*(12.92*x if x<=.0031308 else 1.055*x**(1/2.4)-.055))
    def chunk(key, data):
        return struct.pack('>I',len(data))+key+data+struct.pack('>I',zlib.crc32(key+data))
    pixels = [bytes(map(channel, p['rgb'])) for p in rows]
    if len(pixels)>1024:
        raise ValueError('dye atlas is full')
    pixels += [bytes((255,0,255))]*(1024-len(pixels))
    src = b''.join((bytes(1)+b''.join(k*4 for k in pixels[i:i+32]))*4 for i in range(0,1024,32))
    image = b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',128,128,8,2,0,0,0))
    image += chunk(b'IDAT', zlib.compress(src))+chunk(b'IEND',b'')
    path = exports/('T_Dyes_'+hashlib.sha256(image).hexdigest()[:10]+'.png')
    path.write_bytes(image)
    tex = import_file(path,'/Game/Textiles')
    props(tex, srgb=True, compression_settings=u.TextureCompressionSettings.TC_EDITOR_ICON,
          mip_gen_settings=u.TextureMipGenSettings.TMGS_NO_MIPMAPS, never_stream=True)
    save(tex)
    return tex

def linear_map(path):
    img = import_file(path, '/Game/Textiles')
    props(img, compression_settings=u.TextureCompressionSettings.TC_VECTOR_DISPLACEMENTMAP,
          srgb=False, never_stream=True)
    save(img)
    return img


def field_material(key, felt):
    path = exports/('AO_'+key.replace('-','_')+'.png')
    # A trailing _1600 would be interpreted as a UDIM tile on import.
    src = path.with_name(path.stem+'m.png')
    src.write_bytes(path.read_bytes())
    tex = linear_map(src)
    name = 'MI_Field_'+key.replace('-','_')
    path = '/Game/Textiles/'+name
    inst = load(path) if assets.does_asset_exist(path) else tools.create_asset(
        name, '/Game/Textiles', u.MaterialInstanceConstant, u.MaterialInstanceConstantFactoryNew())
    M.set_material_instance_parent(inst, felt)
    if not M.set_material_instance_texture_parameter_value(inst, 'Contact', tex):
        raise RuntimeError(name)
    M.update_material_instance(inst)
    save(inst)
    return inst


def textile(tex, floor=False):
    label = 'M_Linen' if floor else 'M_Felt'
    path = '/Game/Textiles/'+label
    mat = load(path) if assets.does_asset_exist(path) else tools.create_asset(
        label, '/Game/Textiles', u.Material, u.MaterialFactoryNew())
    M.delete_all_material_expressions(mat)
    props(mat, two_sided=True, blend_mode=u.BlendMode.BLEND_OPAQUE)
    def node(cls, x, y, **kw):
        return props(M.create_material_expression(mat, cls, x, y), **kw)
    def wire(a, pin, b, slot):
        if not M.connect_material_expressions(a, pin, b, slot):
            raise RuntimeError(slot)
    def channel(a, key):
        if not M.connect_material_property(a, '', getattr(u.MaterialProperty,'MP_'+key)):
            raise RuntimeError(key)
    # Fixed world scale in centimetres. Mesh UVs select the original Blender dye.
    # The wider nap variation and fine fibre scatter stay attached to the ground.
    if floor:
        dye = node(u.MaterialExpressionConstant3Vector,-930,-175,constant=C(.49,.366,.267,1.))
    else:
        dye = node(u.MaterialExpressionTextureSample,-930,-175,texture=tex)
    pos = node(u.MaterialExpressionWorldPosition,-930,120)
    noise = """
struct Thread {
 float field(float3 p) {
  float3 i=floor(p),f=frac(p);
  f=f*f*(3.-2.*f);
  float4 h = dot(i,float3(1.,57.,113.))+float4(0.,1.,57.,58.);
  float4 s=lerp(frac(sin(h)*43758.5453),frac(sin(h+113.)*43758.5453),f.z);
  float2 a=lerp(s.xz,s.yw,f.x);
  return lerp(a.x,a.y,f.y);
 }
};
Thread t;
float3 L = P*.01;
float fibre = t.field(L*6.2)-.5;
float tuft = t.field(L*.42)-.5;
float nap = t.field(L*1.15)-.5;
float fur = t.field(L*11.8)-.5;
float yarn = t.field(L*2.25)-.5;
float fine = t.field(L*19.6)-.5;
"""
    noise += ('return Dye*float3(1.03,1.01,1.06)*(1.+.15*tuft+.18*fibre+.115*nap+.073*(sin(L.x*2.7+L.y*.23)+sin(L.y*2.7-L.x*.23)));'
              if floor else """float spread=saturate(length(fwidth(L))*1.4);
float3 rgb=lerp(Dye,dot(Dye,float3(.32,.50,.18)).xxx,.052+.111*spread);
float grass=saturate((Dye.g-Dye.b)*3.);
rgb *= lerp(float3(1.006,.963,1.),float3(.987,.793,.835)+float3(.078,.086,.26)*spread,grass);
float smoothDye=saturate((Dye.b-.2)*3.);
return rgb*(1.+(1.-smoothDye*.78)*(.36*tuft+.29*nap+
    (1.-spread*.49)*(.54*fibre+.35*fur+.33*yarn+.3*fine)));""")
    blend = node(u.MaterialExpressionCustom,-540,-150, code=noise,
                 inputs=[props(u.CustomInput(),input_name=x) for x in ['Dye','P']])
    wire(dye,'' if floor else 'RGB',blend,'Dye')
    wire(pos,'',blend,'P')
    if not floor:
        default = exports/'T_ContactWhite.png'
        data = b''.join(bytes(1)+b'\xff'*24 for _ in range(8))
        def block(k, d):
            return struct.pack('>I', len(d))+k+d+struct.pack('>I', zlib.crc32(k+d))
        default.write_bytes(b'\x89PNG\r\n\x1a\n'+block(b'IHDR',struct.pack('>IIBBBBB',8,8,8,2,0,0,0))+
                            block(b'IDAT',zlib.compress(data))+block(b'IEND',b''))
        uv = node(u.MaterialExpressionCustom,-850,480,code='return P.xy/132000.0+0.5;',
                  output_type=u.CustomMaterialOutputType.CMOT_FLOAT2,
                  inputs=[props(u.CustomInput(),input_name='P')])
        wire(pos,'',uv,'P')
        shade = node(u.MaterialExpressionTextureSampleParameter2D,-540,480,
                     texture=linear_map(default), parameter_name='Contact',
                     sampler_type=u.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR)
        wire(uv,'',shade,'UVs')
        mul = node(u.MaterialExpressionMultiply,-300,-180)
        wire(blend,'',mul,'A')
        wire(shade,'R',mul,'B')
        blend = mul
    channel(blend,'BASE_COLOR')
    ambient = node(u.MaterialExpressionMultiply,-240,130,const_b=.53)
    wire(blend,'',ambient,'A')
    channel(ambient,'EMISSIVE_COLOR')
    channel(node(u.MaterialExpressionConstant,-235,270,r=.94),'ROUGHNESS')
    channel(node(u.MaterialExpressionConstant,-220,390,r=.08),'SPECULAR')
    M.recompile_material(mat)
    save(mat)
    return mat


def spawn(klass, name, loc=V(), rot=R()):
    obj = actors.spawn_actor_from_class(klass,loc,rot)
    obj.set_actor_label(name)
    return obj


def studio(info, linen):
    f = spawn(u.StaticMeshActor,'Studio_Linen',V(0,0,info['floor']*100-60))
    f.static_mesh_component.set_static_mesh(load('/Engine/BasicShapes/Cube'))
    f.set_actor_scale3d(V(2700,2700,1))
    f.static_mesh_component.set_material(0,linen)
    light = spawn(u.DirectionalLight,'Studio_Daylight', V(0,0,9000),R(roll=0,pitch=-52,yaw=148))
    sun = light.get_component_by_class(u.DirectionalLightComponent)
    sun.set_mobility(u.ComponentMobility.MOVABLE)
    sun.set_intensity(3.84)
    sun.set_light_color(C(1,.934,.845,1))
    props(sun,dynamic_shadow_distance_movable_light=460000.,dynamic_shadow_cascades=4,
          shadow_bias=.21,light_source_angle=6.)
    return light

def name_for(key):
    return '/Game/Courses/'+key.replace('-','_')


def world(key, data, felt, linen):
    name = name_for(key)
    note('create',name)
    loaded = []
    for part in data['meshes']:
        loaded.append((part,mesh(part)))
    if assets.does_asset_exist(name):
        if not level.load_level(name):
            raise RuntimeError(name)
        remove = [a for a in actors.get_all_level_actors() if a.get_actor_label().startswith(('PS_', 'AS35_', 'Studio_'))]
        if remove:
            actors.destroy_actors(remove)
    elif not level.new_level(name):
        raise RuntimeError(name)
    ground = field_material(key, felt)
    count = 0
    for item, geom in loaded:
        for tr in item['transforms']:
            q = u.Quat(*tr[3:7])
            a = spawn(u.StaticMeshActor,'PS_'+item['name']+'_'+str(count),V(*tr[:3]),q.rotator())
            a.set_actor_scale3d(V(*tr[7:]))
            c = a.static_mesh_component
            c.set_static_mesh(geom)
            c.set_material(0, ground if item['group'] in {'Field','Courses'} else felt)
            a.set_folder_path('Paddock/'+item['group'])
            count += 1
    info = read(sets/key/'set.json')
    light = studio(info, linen)
    cameras = capture.add_cameras(sets/key)
    u.SystemLibrary.execute_console_command(light,'Editor.AsyncAssetCompilationFinishAll')
    if not level.save_current_level():
        raise RuntimeError('saving '+name)
    note('saved',name,count)
    return cameras


def verify_level(key, data, specs):
    """Read back the mutable parts, including 3D poses, from the saved map."""
    scene = {a.get_actor_label():a for a in actors.get_all_level_actors()}
    worst = [0.,0.,0.]
    n = 0
    for part in data['meshes']:
        for tr in part['transforms']:
            label = 'PS_'+part['name']+'_'+str(n)
            act = scene[label]
            geo = act.static_mesh_component
            if geo.get_editor_property('static_mesh').get_name() != part['name']:
                raise ValueError('missing mesh: '+label)
            mat = geo.get_material(0)
            expected = 'MI_Field_'+key.replace('-','_') if part['group'] in ('Field','Courses') else 'M_Felt'
            if not mat or mat.get_name()!=expected:
                raise ValueError((label,'material',expected,str(mat)))
            tf = act.get_actor_transform()
            q = tf.rotation
            dot = sum(v*t for v,t in zip((q.x,q.y,q.z,q.w),tr[3:7]))
            delta = (math.dist([tf.translation.x,tf.translation.y,tf.translation.z],tr[:3]),
                     abs(1.-abs(dot)),
                     math.dist([tf.scale3d.x,tf.scale3d.y,tf.scale3d.z],tr[7:]))
            if not (delta[0]<.1 and delta[1]<.00001 and delta[2]<.0001):
                raise ValueError((label,'transform',delta))
            worst = [max(w,v) for w,v in zip(worst,delta)]
            n += 1
    for spec in specs:
        actor = scene['AS35_'+spec['label']]
        cam = actor.get_component_by_class(u.CameraComponent)
        loc = actor.get_actor_location()
        rot = actor.get_actor_rotation()
        if (math.dist([loc.x,loc.y,loc.z],spec['position_cm'])>.1
                or abs(math.remainder(rot.yaw-spec['yaw'],360))>.001
                or abs(rot.pitch-spec['pitch'])>.001
                or abs(cam.get_editor_property('ortho_width')-spec['ortho_width_cm'])>.1
                or cam.get_editor_property('projection_mode')!=u.CameraProjectionMode.ORTHOGRAPHIC):
            raise ValueError((key, 'camera', spec['label'], loc, rot))
    note('checked',key,n,'max cm / quaternion / scale',worst)
    return dict(actors=n,max_deltas=worst,level=name_for(key))


def run():
    note('version',u.SystemLibrary.get_engine_version(),mode,ids)
    if mode not in ('build','review'):
        raise ValueError('unknown mode '+mode)
    if not ids or len(set(ids)) != len(ids):
        raise ValueError('supply distinct map IDs')
    checks = {}
    if mode == 'build':
        tex = palette_image(read(exports/'palette.json'))
        felt, linen = textile(tex), textile(tex,True)
        note('materials',felt,linen)
    for key in ids:
        data = read(exports/(key+'.json'))
        info = read(sets/key/'set.json')
        if data['id']!=key or data['model_sha256']!=info['model_sha256'] or data['route_sha256']!=info['route_sha256']:
            raise ValueError(key)
        note('begin',key)
        if mode=='build':
            cameras = world(key,data,felt,linen)
        else:
            if not level.load_level(name_for(key)):
                raise ValueError(key)
            cameras = capture.cameras(sets/key)
        matches = [a for a in actors.get_all_level_actors() if a.get_actor_label().startswith('PS_')]
        if len(matches)!=sum(len(p['transforms']) for p in data['meshes']):
            raise ValueError((key,len(matches)))
        checks[key] = verify_level(key, data, cameras)
        capture.render(cameras, out, key)
        checks[key].update(model_sha256=data['model_sha256'],route_sha256=data['route_sha256'],
                           groups=sorted({part['group'] for part in data['meshes']}))
        (out/(job+'-levels.json')).write_text(json.dumps(checks, indent=2)+'\n', encoding='utf8')
        note('rendered',key,len(matches))
    note('END',len(ids))


if __name__=='__main__':
    try:
        run()
    except Exception:
        note(traceback.format_exc())
        raise
    finally:
        log.close()
