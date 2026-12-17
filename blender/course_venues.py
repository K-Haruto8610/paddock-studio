"""Facility layout for the five course miniatures, in Blender metres.

Use the approved parts as links. In overhead views the solid bodies suffice;
the removable lettering, long fibres and studio pads are omitted. The anchor
empties on the course can be exchanged for the complete race-specific sets.
"""
from math import sin, cos, atan2, tau, pi
from pathlib import Path
import random
import sys

import bpy
import numpy as np

import asset_library
sys.path.insert(0, str(Path(__file__).resolve().parent / "library_src"))
from grandstands import _cushion, _led_row, _mesh
from wool import _felt


# app/raceStands.ts STANDS. Distance along the turf from the line, setback,
# range along running direction and depth in metres. Heights are model heights.
_STANDS = {
    "tokyo":    (-70, 40, -177, 177, 64),
    "nakayama": (-40, 30, -166, 172, 50),
    "chukyo":   (-20, 34, -115, 145, 44),
    "kyoto":    (-30, 32, -144, 144, 48),
    "hanshin":  (-30, 30, -134, 134, 46),
}


def _column(track, metres):
    pts = track["points"]
    return pts[round(metres * len(pts) / track["lap"]) % len(pts)]


def _local(x, y, yaw, dx, dy):
    return (x + dx*cos(yaw) - dy*sin(yaw), y + dx*sin(yaw) + dy*cos(yaw))


def _furthest_rail(data, origin, yaw, half_width):
    # Model space, in the stand's frame. Kyoto's outer turf reaches almost
    # a course width beyond the inner straight at the end of the apron.
    c,s = cos(yaw), sin(yaw)
    pieces = [*data["tracks"].values()]
    if data["chute"]:
        pieces.append(data["chute"])
    limit = -float("inf")
    for course in pieces:
        cols = np.array(course["points"])
        edge = cols[:, :2] + cols[:, 3:] * course["width"]
        local = (edge-origin) @ [[c,-s],[s,c]]
        span = local[np.abs(local[:,0]) < half_width+3,1]
        if span.size:
            limit = max(limit, float(span.max()))
    if not np.isfinite(limit):
        raise ValueError(f"{data['id']}: cannot locate the rail along the stand")
    return limit


def _stand(data):
    track = data["tracks"]["turf"]
    distance, gap, lo, hi, depth = _STANDS[data["slug"]]
    x, y, z, nx, ny = _column(track, distance)
    yaw = atan2(-nx, ny)
    middle = (lo+hi)*.5 * (-1 if data["left"] else 1)
    front = _local(x,y,yaw,middle,0)
    edge = _furthest_rail(data,front,yaw,(hi-lo)*.5+6)
    xy = _local(*front, yaw, 0, edge + gap + depth/2)
    return (*xy, yaw, hi-lo, depth, gap, z)


def base_extent(data):
    """Counterclockwise corners of the apron / main stand plinth (XY)."""
    x, y, yaw, w, d, gap, _ = _stand(data)
    a, b, c = w*.5+6, -d*.5-gap+6, d*.5+5
    return [_local(x, y, yaw, i, j) for i,j in ((-a,b), (a,b), (a,c), (-a,c))]


def _parts(keys):
    keys = [name+"@v1" for name in keys]
    catalog = asset_library.catalog
    records = catalog.ready(catalog.LIBRARY, keys)
    out = {}
    for key, rec in records.items():
        folder = catalog.LIBRARY.joinpath(*catalog.split_key(key))
        match = next((col for col in bpy.data.collections
                      if col.name == rec["collection"] and col.library
                      and Path(bpy.path.abspath(col.library.filepath)).resolve()
                      == (folder / "model.blend").resolve()), None)
        out[key[:-3]] = match or asset_library._link(folder, rec["collection"])
    return out


def _subset(root, label, groups, exclude):
    """Select linked mesh objects without changing their source coordinates."""
    col = bpy.data.collections.new(label)
    for group in groups:
        source = root.children[group] if group else root
        for obj in source.objects:
            if obj.type == 'MESH' and not obj.name.startswith(exclude):
                col.objects.link(obj)
    if not col.objects:
        raise ValueError(f"{root.name}: no parts for {label}")
    col["source"] = root.name
    return col


def _place(parent, name, collection, xy, z, yaw, scale):
    inst = asset_library._instance(parent, collection, (*xy,z), yaw, 1)
    inst.name = name
    inst.scale = scale
    return inst


def _object(parent, name, mesh, material, xy, z, yaw):
    mesh.materials.append(material)
    ob = bpy.data.objects.new(name, mesh)
    ob.location = (*xy, z)
    ob.rotation_euler.z = yaw
    parent.objects.link(ob)
    return ob


def _height(data, xy, track):
    if "ground" in data:
        return float(data["ground"](*xy))
    # Allows isolated facility layout inspection before the ground is meshed.
    return min(track["points"], key=lambda p: (p[0]-xy[0])**2+(p[1]-xy[1])**2)[2]


def _main_stand(parent, data, parts):
    slug = data["slug"]
    x, y, yaw, w, d, gap, _ = _stand(data)
    if slug == "hanshin":
        groups = ["Hanshin."+k for k in ("Base", "Clubhouse", "Tower.L", "Tower.R",
                                         "Terraces", "Canopy")]
        model = _subset(parts["hanshin_stand"], "Stand.Hanshin", groups, ("Visitor.", "Lawn"))
        offset = (0,0,1.17)
        scale = w/96.7, d/20., 1.65
    else:
        key = "Venues."+slug.title()
        source = parts["venue_stands"]
        model = _subset(source, "Stand."+slug.title(), [key], ("Lawn",))
        offset = (*source.children[key].instance_offset[:2], source.children[key].instance_offset.z+1.221)
        scale = w/74.56, d/19.832, 1.8
    model.instance_offset = offset
    # The course profile has the same exaggerated relief as the replay.
    # Sink a shaped footing into its slope rather than float the rigid building.
    track = data["tracks"]["turf"]
    zz = [_height(data,_local(x,y,yaw,i,j),track) for i in np.linspace(-w/2,w/2,11)
          for j in (-d*.5-gap+6, 0, d*.5)]
    floor = max(zz)+.5
    h = floor-min(zz)+3.5
    mat = _felt("Facilities.Linen", (.58,.44,.30))
    pad = _cushion("Apron", (w+12,d+gap-1,h), 6., min(.85,h*.22), True, 7)
    _object(parent, "Stand.Apron", pad, mat, _local(x,y,yaw,0,5.5-gap/2), floor-h/2, yaw)
    _place(parent, "Stand."+slug.title(), model, (x,y), floor, yaw, scale)
    # The standing and seated wooden pawns from 15, at their own local origins.
    people = parts["spectators"]
    seat_types = [people.children["Visitors."+s] for s in ("Ochre", "Linden")]
    stand_types = [people.children["Visitors."+s] for s in ("Marine", "Rosewood")]
    rng = random.Random(33970 + int(data["code"]))
    for obj in sorted(model.objects, key=lambda o:o.name):
        if not obj.name.startswith("Seat.Cushion") or rng.random() > .64:
            continue
        u,v,t = obj.location
        peak = max(p[2] for p in obj.bound_box)
        xy = _local(x,y,yaw, (u-offset[0])*scale[0],(v-offset[1])*scale[1])
        _place(parent, "Crowd.Seated", rng.choice(seat_types), xy,
               floor+(t+peak-offset[2])*scale[2], yaw, (2.,2.,1.8))
    for j in range(2):
        for i in np.arange(-w/2+3,w/2-3,2.3):
            if rng.random() > (.87-.25*j):
                continue
            xy = _local(x,y,yaw, i, -d/2-gap+10+j*2.3+rng.random())
            _place(parent,"Crowd.Standing",rng.choice(stand_types), xy, floor, yaw, (1.4,1.4,1.36))


def _board(parts, data):
    src = parts["infield_board"]
    board = _subset(src,"Slot.16",["Infield."+name for name in ("Board","Pavilion","Planter")],("LED.",))
    board.instance_offset = (0,0,.196)
    # Use 16's actual lenses and colours. Do not invent a race day / going.
    class Lamps:
        def part(self, name, pigment, xyz, make, *args):
            material = src.children["Infield.Board"].objects["LED.1."+pigment].data.materials[0]
            _object(board, name, make(name,*args), material, xyz[:2],xyz[2],0)
    first = ("ダ" if data["kind"] == "dirt" else "芝") + " " + str(data["distance"]) + "m"
    _led_row(Lamps(), "1",2.471,.020,3.515, first,.06225)
    _led_row(Lamps(), "2",2.471,.020,2.581, "未定  未定",.06225)
    board["display"] = first + " / 未定  未定"
    return board


def _footing(parent, name, data, track, xy, yaw, size, mat):
    """Give the flat props small sewn plinths on the sloping infield."""
    w, d = size
    sample = [_height(data, _local(*xy,yaw,i,j), track)
              for i in np.linspace(-w/2,w/2,13) for j in (-d/2, 0, d/2)]
    top = max(sample) + .32
    h = top - min(sample) + 1.25
    pad = _cushion(name,(w,d,h),d*.18,.34,True,5)
    _object(parent,name,pad,mat,xy,top-h/2,yaw)
    return top


def _equipment(parent,data,parts):
    moss = _felt("Facilities.Moss",(.186,.28,.072))
    goal = _subset(parts["finish_post"], "Slot.13",
                   ["Post","Bunting","Flowers","Hedge","Shoe","Fan","Crest"], ())
    flags = _subset(parts["banners"], "Slot.22",
                    ["Rail","Venue","Race","Hedge","Flowers"], ())
    x,y,_,nx,ny = data["route"][-1]
    yaw = atan2(nx,-ny)
    xy = x-3*nx,y-3*ny
    z = _footing(parent,"Finish.Footing",data,data["tracks"][data["kind"]],xy,yaw,(15.,5.6),moss)
    post = _place(parent,"Finish.Post",goal,xy,z,yaw,(1.,1.,1.))
    post["replace_with"] = "finish_post@v1"
    # The banners face the racing strip from the outer apron. The embroidery
    # and the tiny Japanese name plaque on 13 are both deferred until race day.
    turf = data["tracks"]["turf"]
    for i in (-42,-23,22,41):
        px,py,_,nx,ny = _column(turf,i)
        yaw = atan2(-nx,ny)
        distance = _furthest_rail(data,(px,py),yaw,8)+3.7
        xy = px+nx*distance,py+ny*distance
        z = _footing(parent,"Bunting.Footing",data,turf,xy,yaw,(16.,5.),moss)
        flag = _place(parent,"Banners",flags,xy,z,yaw,(3.,2.,2.))
        flag["replace_with"] = "banners@v1"
    inner = data["tracks"].get("dirt",turf)
    px,py,_,nx,ny = _column(inner,-103)
    xy = px-31*nx,py-31*ny
    yaw = atan2(nx,-ny)
    z = _footing(parent,"LED.Footing",data,inner,xy,yaw,(79.,17.),moss)
    display = _place(parent,"LED",_board(parts,data),xy,z,yaw,(7.,5.,5.))
    display["replace_with"] = "infield_board@v1"


def _stitch(parent, name, path, material, radius, cyclic):
    strand = bpy.data.curves.new(name, "CURVE")
    strand.dimensions = '3D'
    strand.bevel_depth = radius
    strand.bevel_resolution = 2
    line = strand.splines.new("POLY")
    line.points.add(len(path)-1)
    for point,p in zip(line.points, path):
        point.co = (*p, 1)
    line.use_cyclic_u = cyclic
    _object(parent, name, strand, material, (0,0),0,0)


def _pond(parent, data, track):
    # Kyoto infield pond and fountain, stylized from the venue's visitor map.
    # Keep the same XY placement on all five runs, including the 1600m chute.
    cyan = _felt("Lake.DuckEgg", (.18,.50,.55))
    border = _felt("Lake.Linen", (.65,.67,.42))
    splash = _felt("Lake.Foam", (.77,.89,.86))
    centre = (35, 3)
    rim = []
    for i in range(96):
        a = tau*i/96
        x = 164*cos(a)*(1.+.044*cos(3*a))
        y = 55*sin(a)*(1.-.19*cos(2*a+.4)) + 9*cos(3*a)
        rim.append(_local(*centre,.115,x,y))
    # A flat pool on a low moss bank. Adapt the skirt to the terrain.
    level = max(_height(data,p,track) for p in [centre]+rim)+.6
    count = len(rim)
    pts = [(*p, level) for p in rim]
    mesh = _mesh("Lake.Water", pts, [tuple(range(count))])
    _object(parent, "Lake.Water",mesh,cyan,(0,0),0,0)
    skirt = [(x+(.036*(x-centre[0])),y+(.11*(y-centre[1]))) for x,y in rim]
    edges = [(*p, _height(data,p,track)-1.1) for p in skirt]
    mesh = _mesh("Lake.Moss",pts+edges,
                 [(i,i+count,(i+1)%count+count,(i+1)%count) for i in range(count)])
    _object(parent,"Lake.Moss",mesh,_felt("Lake.Moss", (.21,.34,.08)),(0,0),0,0)
    _stitch(parent,"Lake.Trim",pts,border,1.5,True)
    for i in (12,18,24):
        p = [(35+i*cos(a),3+i*.8*sin(a),level+.21) for a in np.arange(0,tau,.15)]
        _stitch(parent,"Lake.Ripples",p,splash,.35,True)
    for a in np.arange(0,tau,pi/5):
        jet = [(35+t*13*cos(a),3+t*13*sin(a),level+(33+9*sin(a*5))*t*(1-t))
               for t in np.linspace(0,1,16)]
        _stitch(parent,"Lake.Fountain",jet,splash,.43,False)


def _garden(parent,data,parts):
    turf = data["tracks"]["turf"]
    inner = data["tracks"].get("dirt",turf)
    flowers = _subset(parts["flowers"], "Pompoms", [None], ())
    topiary = {}
    for name in ("Azalea.Rose","Azalea.Ivory","Azalea.Coral","Hedge.Enkianthus","Hedge.Ilex"):
        hedge = _subset(parts["shrubs"], "Garden."+name, [name], ())
        hedge.instance_offset = parts["shrubs"].children[name].instance_offset
        topiary[name] = hedge
    rng = random.Random(33850+int(data["code"]))
    # Flowerbeds stay in the infield, clear of the race line and gear.
    for centre,count in ((-193,5),(-147,3),(-59,4),(25,4),(65,3)):
        for i in range(count):
            q = i-(count-1)/2
            px,py,_,nx,ny = _column(inner,centre+q*9)
            yaw = atan2(nx,-ny)
            depth = 8.+.73*q*q
            xy = px-depth*nx,py-depth*ny
            _place(parent,"Bed",flowers,xy,_height(data,xy,inner)-.45,yaw,(3.,2.5,2.4))
            # A rounded hedge and drifts of rose, ivory and vermilion. Use
            # the stitched bodies of model 20 on the scale of a clump.
            for k in range(2):
                scale = rng.uniform(4.5,5.8)
                step = (6.4 if k==0 else 13.3) + rng.uniform(-.8,.8)
                spot = _local(*xy, yaw, (-1)**k*1.6, step)
                if k == 1 and -148 < centre+q*9 < -58:
                    continue  # leave the infield pavilion's footing clear
                if k == 0:
                    plant = ("Hedge.Ilex","Hedge.Enkianthus")[i%2]
                else:
                    plant = ("Azalea.Rose","Azalea.Ivory","Azalea.Coral")[(centre+i)%3]
                _place(parent,"Garden."+plant,topiary[plant],spot,_height(data,spot,inner)-.55,
                       yaw+rng.uniform(-.22,.22),(scale,scale,scale*rng.uniform(.86,1.16)))
    if data["slug"] == "tokyo":
        tree = _subset(parts["landmark"], "Fuchu.GreatTree", ["Landmark.GreatTree"], ())
        # The infield side of the bend midway between turns three and four.
        px,py,_,nx,ny = min(inner["points"],key=lambda p:p[0])
        xy = px-40*nx,py-40*ny
        _place(parent,"Fuchu.GreatTree",tree,xy,_height(data,xy,inner),.36,(4.,4.,4.))
    if data["slug"] == "kyoto":
        _pond(parent,data,inner)


def build(parent, data):
    """Assemble the reusable facilities into one course collection."""
    keys = ["hanshin_stand" if data["slug"] == "hanshin" else "venue_stands",
            "spectators","infield_board","finish_post","banners","flowers","shrubs"]
    if data["slug"] == "tokyo":
        keys.append("landmark")
    parts = _parts(keys)
    stage = bpy.data.collections.new("Facilities."+data["slug"].title())
    parent.children.link(stage)
    _main_stand(stage,data,parts)
    equipment = bpy.data.collections.new("Course.Equipment")
    parent.children.link(equipment)
    _equipment(equipment,data,parts)
    _garden(stage,data,parts)
    return stage
