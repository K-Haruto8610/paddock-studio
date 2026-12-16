"""Run via SPR1200/run.ps1 sprplates. Only the two outside stalls move their signs."""
exec(open('D:/PaddockTests/SPR1200/ue/base.py').read())
def go():
 path='/Game/Tracks/Nakayama1200'
 r=json.loads((W/'normal/route.json').read_text())[0]
 outward=V(r[3]-r[0],r[5]-r[2],0)/math.hypot(r[3]-r[0],r[5]-r[2])
 for check in (False,True):
  if not lev.load_level(path):raise RuntimeError(path)
  actors={a.get_actor_label():a for a in act.get_all_level_actors()}
  for i in range(191):
   name='Stall_'+str(i)
   a=actors[name]
   if a.static_mesh_component.static_mesh.get_name()!=name:raise RuntimeError(name)
   delta=-6.8 if 85<=i<91 else 6.8 if 175<=i<181 else 0
   target=outward*delta
   pos=a.get_actor_location()
   if delta:p(check,name,pos,a.get_actor_bounds(False)[0])
   if math.dist(pos.to_tuple(),target.to_tuple())>0.0001:
    if check or math.dist(pos.to_tuple(),(0,0,0))>0.0001:raise RuntimeError(name)
    a.modify()
    a.set_actor_location(target,False,True)
  if not check:
   if not lev.save_current_level():raise RuntimeError('save')
   if not lev.load_level('/Engine/Maps/Entry'):raise RuntimeError('unload')
run(go)
