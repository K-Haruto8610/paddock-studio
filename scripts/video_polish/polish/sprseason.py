"""Load the exported seasonal attributes and cloudy race lighting in UE 5.9."""
exec(open('D:/PaddockTests/SPR1200/ue/base.py').read())
import struct
def read(path):return json.loads((W/path).read_text(encoding='utf8'))
def go():
 if not lev.load_level('/Game/Tracks/Nakayama1200'):raise RuntimeError('load')
 actors={a.get_actor_label():a for a in act.get_all_level_actors()}
 plans=[read(f+'/complete-plan.json') for f in ('normal','A','B','C')]
 x,y,z=plans[0]['sun']
 for plan in plans:
  if plan['conditions']['weather']!='cloudy' or plan['sun']!=[x,y,z]:raise ValueError('lighting')
 b=(W/'scene/prototypes.glb').read_bytes()
 end=20+struct.unpack_from('<I',b,12)[0]
 g=json.loads(b[20:end])
 nodes={n['name']:n for n in g['nodes'] if 'mesh' in n}
 count=0
 for group in read('scene/instances.json'):
  if '-leaves-' not in group['name']:continue
  key=group['proto']
  attrs=g['meshes'][nodes[key]['mesh']]['primitives'][0]['attributes']
  c=actors[key.replace(':','_')].get_component_by_class(u.InstancedStaticMeshComponent)
  n=c.get_instance_count()
  if n!=group['count']:raise ValueError(key)
  c.modify()
  c.set_num_custom_data_floats(13)
  slot=0
  for field,size in [('_AMAIN',3),('_APATCH',3),('_ASTATE',4),('_ABLOSSOM',3)]:
   a=g['accessors'][attrs[field]]
   if (a['count'],a['componentType'],a['type'])!=(n,5126,'VEC'+str(size)):raise ValueError(field)
   v=g['bufferViews'][a['bufferView']]
   start=end+8+v.get('byteOffset',0)+a.get('byteOffset',0)
   for i in range(n):
    for j,val in enumerate(struct.unpack_from('<'+'f'*size,b,start+i*v.get('byteStride',4*size))):
     if not c.set_custom_data_value(i,slot+j,val,False):raise RuntimeError((key,i,j))
   slot+=size
  count+=n
 p('foliage',count)
 if count==0:raise RuntimeError('empty')
 def light(cls,name):
  return actors[name] if name in actors else spawn(cls,name)
 sun=light(u.DirectionalLight,'SPR_Sun')
 sun.set_actor_rotation(u.MathLibrary.make_rot_from_x(V(-x,-z,-y)),False)
 a,beta=map(lambda deg:math.sin(math.radians(deg)),(6,25))
 t=max(0,min(1,(y-a)/(beta-a)))
 low=1-t*t*(3-2*t)
 power=3.1*.34*(1-.25*low)
 sun.light_component.set_intensity(power)
 sky=light(u.SkyLight,'SPR_Sky')
 sky.light_component.set_mobility(u.ComponentMobility.MOVABLE)
 sky.light_component.set_intensity(1.22)
 light(u.SkyAtmosphere,'SPR_Atmosphere')
 p('sun',power,sun.get_actor_forward_vector(),'sky',sky.light_component.get_editor_property('intensity'))
 if not lev.save_current_level():raise RuntimeError('save')
run(go)
