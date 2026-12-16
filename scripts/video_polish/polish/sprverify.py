exec(open('D:/PaddockTests/SPR1200/ue/base.py').read())
def go():
 if not lev.load_level('/Game/Tracks/Nakayama1200'):raise RuntimeError('load')
 actors={a.get_actor_label():a for a in act.get_all_level_actors()}
 p('sun',actors['SPR_Sun'].get_actor_forward_vector(),actors['SPR_Sun'].light_component.get_editor_property('intensity'))
 p('sky',actors['SPR_Sky'].light_component.get_editor_property('intensity'))
 for group in json.loads((W/'scene/instances.json').read_text(encoding='utf8')):
  key=group['proto'].replace(':','_')
  c=actors[key].get_component_by_class(u.InstancedStaticMeshComponent)
  n=c.get_instance_count()
  m=c.static_mesh
  p(key,n,c.get_editor_property('num_custom_data_floats'),m.get_num_triangles(0),m.get_editor_property('nanite_settings').get_editor_property('enabled'),m.get_num_nanite_triangles(),m.has_valid_nanite_data())
  if n!=group['count']:raise RuntimeError(key)
run(go)
