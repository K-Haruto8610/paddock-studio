"""Padded grandstands, turned wooden spectators and a programmable LED board.

The Y axis points away from the track. Geometry, lights in the LED panel,
threads and free fibres are local to the collection. No texture files or fonts.
"""
from functools import lru_cache
from math import pi, sin, cos, tau, sqrt

import bpy
import numpy as np


from wool import _collection, _felt, _fibres, _surface


def _rgb(s):
    values = np.array(tuple(bytes.fromhex(s))) / 255.
    return tuple(np.where(values < .04045, values / 12.92, ((values + .055) / 1.055)**2.4))


# Material names identify separately editable regions. Pigments in sRGB.
COLOURS = dict(Stone="c8af97", StoneDark="a3897e", Concrete="b19683",
               Linen="e3cdb3", Cream="f5e7d0", Pearl="fff2dc", Thread="f7d5a6",
               Ecru="fde3b7", Flax="beb09e", Sand="baa182", Rail="f7eace",
               Leaf="849459", Turf="a6b64a", DarkLeaf="546333", Sage="84956c",
               Olive="657849", Seat="425637", Blue="4369a2", Ocher="d99537",
               Yellow="ecc54a", Red="c0443c", Emerald="649842", Ivory="e5dbc8",
               Bark="83532b", Moss="7f9834", Lime="a2bc42", Fir="325545",
               Soil="67412b", Dark="514d4b", Honey="cf8c48", Glass="435465",
               GreenGlass="364e47", Sky="467393", Dim="293839", Pewter="897d76",
               Rosewood="973329", Marine="27466d", Ochre="cc8c19", Linden="6a843e",
               Forest="04522b", Screen="040509", Frame="11151a", Milk="fff1cd",
               Bulb="ff7301", Off="15171a", YellowThread="e6b03a", Snow="fffceb")


def _paint(name):
    colour = _rgb(COLOURS[name])
    mat = bpy.data.materials.new("Stand." + name)
    mat.diffuse_color = (*colour, 1.)
    nodes = mat.node_tree.nodes
    shader = nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (*colour, 1.)
    shader.inputs["Roughness"].default_value = .28 if name == "Forest" else .49
    if name == "Bulb":
        # The emitting face needs no diffuse response to the studio lights.
        # Keep the orange below the highlight shoulder of the view transform.
        output = nodes.get("Material Output")
        led = nodes.new("ShaderNodeEmission")
        led.inputs["Color"].default_value = (1., .24, .0001, 1.)
        led.inputs["Strength"].default_value = 1.67
        mat.node_tree.links.new(led.outputs[0], output.inputs["Surface"])
    if name in ("Screen", "Off"):
        shader.inputs["Specular IOR Level"].default_value = .035
        shader.inputs["Roughness"].default_value = .68
    if name in ("Rosewood", "Marine", "Ochre", "Linden"):
        # Fine lacquer grain runs up the length of the turned piece.
        link = mat.node_tree.links.new
        coord = nodes.new("ShaderNodeTexCoord")
        stretch = nodes.new("ShaderNodeVectorMath")
        stretch.operation = 'MULTIPLY'
        stretch.inputs[1].default_value = (1., 1., .28)
        noise = nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 83.
        noise.inputs["Detail"].default_value = 3.
        bump = nodes.new("ShaderNodeBump")
        bump.inputs["Distance"].default_value = .002
        bump.inputs["Strength"].default_value = .3
        link(coord.outputs["Object"], stretch.inputs[0])
        link(stretch.outputs[0], noise.inputs["Vector"])
        link(noise.outputs["Fac"], bump.inputs["Height"])
        link(bump.outputs["Normal"], shader.inputs["Normal"])
        shader.inputs["Roughness"].default_value = .29
        shader.inputs["Specular IOR Level"].default_value = .18
        shader.inputs["Coat Weight"].default_value = .06
        bump.inputs["Strength"].default_value = .48
        bump.inputs["Distance"].default_value = .004
        tint = nodes.new("ShaderNodeValToRGB")
        for stop, weight in zip(tint.color_ramp.elements, (.61, 1.2)):
            stop.color = (*(np.array(colour)*weight), 1.)
        link(noise.outputs["Fac"], tint.inputs[0])
        link(tint.outputs[0], shader.inputs["Base Color"])
    return mat


def _mesh(name, points, faces):
    geo = bpy.data.meshes.new(name)
    geo.from_pydata(points, [], faces)
    geo.update()
    geo.polygons.foreach_set("use_smooth", np.ones(len(geo.polygons), bool))
    return geo


@lru_cache(maxsize=1024)
def _corners(w, h, radius, steps):
    # Counterclockwise rounded contour. Keep straight segments at each side.
    rad = min(radius, min(w, h) * .499)
    return [(u * (w/2 - rad) + rad*cos(a), v * (h/2 - rad) + rad*sin(a))
            for q, (u, v) in enumerate(((1, 1), (-1, 1), (-1, -1), (1, -1)))
            for a in ((q + k/steps) * pi/2 for k in range(steps+1))]


def _rings(name, rows):
    count, last = len(rows[0]), len(rows) - 1
    faces = [(j*count + i, j*count + (i+1)%count,
              (j+1)*count + (i+1)%count, (j+1)*count + i)
             for j in range(last) for i in range(count)]
    faces.extend((tuple(reversed(range(count))), tuple(range(last*count, (last+1)*count))))
    return _mesh(name, [v for row in rows for v in row], faces)


def _cushion(name, size, radius, rim, horizontal, steps):
    w, d, h = size
    if horizontal:
        d, h = h, d
    r = min(radius, .499*min(w, h))
    edge = min(r, .498*d, rim)
    rings = []
    # Sweep an inset, round edge around the front, then the back. Normals
    # in the large flat areas therefore do not get smoothed across the corners.
    for sign in (-1, 1):
        for k in range(steps+1):
            a = (k if sign == -1 else steps-k)*pi/(2*steps)
            inset = edge * (1-sin(a))
            z = sign * (d/2-edge + edge*cos(a))
            c = _corners(w-2*inset, h-2*inset, max(.001*r, r-inset), steps)
            rings.append([(x, y, z) if horizontal else (x, -z, y) for x, y in c])
    return _rings(name, rings)


def _turned(name, profile, sides):
    return _rings(name, [[(r*cos(tau*i/sides), r*sin(tau*i/sides), z)
                          for i in range(sides)] for r, z in profile])


def _ellipsoid(name, rx, ry, rz, steps):
    rows = []
    for angle in np.linspace(.025, pi-.025, steps):
        rows.append([(rx*sin(angle)*cos(i*pi/steps), ry*sin(angle)*sin(i*pi/steps),
                      -rz*cos(angle)) for i in range(steps*2)])
    return _rings(name, rows)


def _child(parent, name, base=(0, 0, 0)):
    col = bpy.data.collections.new(name)
    col.instance_offset = base
    parent.children.link(col)
    col.asset_mark()
    return col


class Kit:
    """Reuse mesh datablocks for repeated parts; batch cotton stitches by colour."""

    def __init__(self, prefix, scale, *, create_base=True):
        self.root = _collection(prefix)
        self.prefix, self.scale = prefix, scale
        self.rng = np.random.default_rng(41102)
        self.meshes, self.materials, self.sewn = {}, {}, {}
        if create_base:
            self.group("Base")

    def group(self, tag, base=(0, 0, 0)):
        self.col = _child(self.root, self.prefix + "." + tag, base)
        self.offset = np.zeros(3)
        return self.col

    def material(self, colour):
        if colour not in self.materials:
            if colour in ("Forest", "Screen", "Frame", "Milk", "Off", "Bulb",
                          "Marine", "Rosewood", "Linden", "Ochre"):
                m = _paint(colour)
            else:
                m = _felt("Stand." + colour, _rgb(COLOURS[colour]))
                for node in m.node_tree.nodes:
                    if node.type == 'TEX_NOISE':
                        node.inputs["Scale"].default_value /= self.scale
                        if node.inputs["Scale"].default_value < 5/self.scale:
                            node.inputs["Scale"].default_value *= 4.
                    elif node.type == 'BUMP':
                        node.inputs["Distance"].default_value *= self.scale
                        node.inputs["Strength"].default_value = .42
            self.materials[colour] = m
        return self.materials[colour]

    def part(self, name, colour, xyz, create, *args, rot=(0, 0, 0)):
        key = (create, colour, args)
        if key not in self.meshes:
            mesh = create(name, *args)
            mesh.materials.append(self.material(colour))
            self.meshes[key] = mesh
        obj = bpy.data.objects.new(name, self.meshes[key])
        self.col.objects.link(obj)
        obj.location = self.offset + xyz
        obj.rotation_euler = rot
        return obj

    def box(self, name, colour, xyz, size, radius, rim=None, *, flat=False, rot=(0, 0, 0), n=4):
        return self.part(name, colour, xyz, _cushion, size, radius,
                         .90*radius if rim is None else rim, flat, n, rot=rot)

    def ball(self, name, colour, xyz, radii, steps=10):
        return self.part(name, colour, xyz, _ellipsoid, *radii, steps)

    def pole(self, name, colour, xyz, radius, length, *, horiz=False):
        e = min(.38*radius, .4*length)
        profile = ((radius-e, -length/2), (radius-e*.25, -length/2+.25*e),
                   (radius, -length/2+e), (radius, length/2-e),
                   (radius-e*.25, length/2-.25*e), (radius-e, length/2))
        return self.part(name, colour, xyz, _turned, profile, 24,
                         rot=(0, pi/2 if horiz else 0, 0))

    def stitch(self, path, normal, pitch, width, colour="Thread"):
        # Uniform arc length along the piping, with each needle diving under the cloth.
        xyz = np.array(path)
        dist = np.r_[0., np.cumsum(np.linalg.norm(np.diff(xyz, axis=0), axis=1))]
        n = max(1, round(dist[-1] / pitch))
        t = np.arange(n, dtype=float)
        t += self.rng.uniform(-.025, .025, n)
        at = (t[:, None]+np.array([.10, .21, .5, .79, .90])) * dist[-1]/n
        line = np.stack([np.interp(at, dist, row) for row in xyz.T], axis=2)
        line += width * np.array([-1.55, .32, .66, .32, -1.55])[None, :, None] * normal
        self.sewn.setdefault((self.col, colour, width), []).append(line+self.offset)

    def border(self, x, y, z, w, h, r, pitch, width, colour="Thread"):
        c = _corners(w, h, r, 8)
        self.stitch([(x+u, y, z+v) for u, v in c+[c[0]]], (0,-1,0), pitch, width, colour)

    def nap(self, obj, density, length, width, *, limit=20000, front=False):
        root, normal = _surface(obj.data, self.rng, density)
        if front:
            keep = normal[:, 1] < .15
            root, normal = root[keep], normal[keep]
        if len(root) > limit:
            keep = self.rng.choice(len(root), limit, replace=False)
            root, normal = root[keep], normal[keep]
        if not len(root):
            return
        jitter = self.rng.normal(0., 1., root.shape)
        delta = normal*self.rng.uniform(.35, 1.2, (len(root), 1)) + jitter*.64
        pts = root[:, None] + length * (np.array([-.20, .2, .56, 1.])[None,:,None] *
                                        delta[:, None] + self.rng.normal(0, .10, (len(root), 4, 3)))
        pts[:, 0] = root - .10*length*normal
        local = np.array(obj.rotation_euler.to_matrix())
        pts = pts @ local.T + np.array(obj.location)
        pts[:, :, 2] = np.maximum(pts[:, :, 2], self.offset[2])
        _fibres(self.col, obj.name+".Fluff", obj.data.materials[0], pts,
                width*np.array([1., .86, .54, .08]))

    def finish(self):
        for (col, shade, radius), seq in self.sewn.items():
            _fibres(col, col.name+".Sew", self.material(shade), np.concatenate(seq),
                    radius*np.array([.6, .94, 1., .94, .6]))
        return self.root


def _grass(k, width, depth, height):
    turf = k.box("Lawn", "Turf", (0,0,height/2), (width,depth,height),
                 .055*width, .43*height, flat=True, n=8)
    k.nap(turf, 1800/k.scale**2, .031*k.scale, .0035*k.scale, limit=64000)
    k.stitch([(-width*.435,-depth/2,.55*height),(width*.435,-depth/2,.55*height)],
             (0,-1,0), .076*k.scale, .0057*k.scale, "Ecru")


def _pawn(k, centre, foot, height, colour, sides=48):
    neck = .645
    # Swollen base and tangent neck lead into the integrated spherical head.
    lower = [(r*height,z*height) for r,z in (
        (.208,0),(.224,.003),(.231,.012),(.233,.025),(.231,.066),(.226,.125),
        (.219,.185),(.196,.301),(.158,.454),(.128,.552),(.117,.601),(.114,.628),
        (.116,neck),(.122,.663),(.135,.684))]
    if height < 1.5:
        lower = [(r * (1 + .22*max(0., 1-(z/height/.66)**3)), z) for r, z in lower]
    head = [(.18*height*sin(t),height*(.82-.18*cos(t)))
            for t in np.linspace(.86,pi-.024, max(12, sides//2))]
    return k.part("Pawn."+colour,colour,(*centre,foot),_turned,tuple(lower+head),sides)


def _chair(k, centre, scale, colour, plush):
    x, y, z = centre
    # Seat and back wrapped independently, including stitching into the front lip.
    b = k.box("Seat.Back",colour,(x,y+.315*scale,z+.60*scale),
              (1.0*scale,.225*scale,1.20*scale), .21*scale, .074*scale, n=7 if plush else 3)
    s = k.box("Seat.Cushion",colour,(x,y-.055*scale,z+.118*scale),
              (.98*scale,.84*scale,.236*scale), .126*scale, .070*scale, flat=True, n=6 if plush else 3)
    if plush:
        k.nap(b,4500,.028,.00145)
        k.nap(s,4600,.026,.00145)
        k.border(x,y+.202*scale,z+.60*scale,.88*scale,1.077*scale,.171*scale,.083*scale,.006*scale)
        k.stitch([(x-.37*scale,y-.475*scale,z+.186*scale),(x+.37*scale,y-.475*scale,z+.186*scale)],
                 (0,-1,0),.08*scale,.006*scale)


def build_spectators():
    k = Kit("Visitors", 1.)
    _grass(k,6.52,2.18,.156)
    k.group("Fence",(-1.72,.27,.156))
    for x in (-3.064,-.421):
        post=k.pole("Post","Rail",(x,.27,.838),.073,1.364)
        k.nap(post,1900,.023,.0021)
    for z in (.535,1.251):
        bar=k.pole("Tube","Rail",(-1.743,.27,z),.074,2.645,horiz=True)
        k.nap(bar,2050,.020,.0018)
    k.group("Terrace",(1.426,0,.156))
    pedestal=k.box("Step","Linen",(1.426,-.082,.318),(3.365,1.555,.324),.087,.051,flat=True)
    k.border(1.426,-.860,.318,3.20,.202,.042,.068,.008,"Stone")
    k.nap(pedestal,2150,.022,.0016)
    for i in range(3):
        x=.357+1.063*i
        k.group("Seat%d" % (i+1),(x,-.012,.48))
        _chair(k,(x,-.012,.48),.985,"Seat",True)
    k.group("Arms",(1.426,0,.48))
    for x in (-.17,.889,1.952,3.015):
        arm=k.box("Arm","Seat",(x,-.012,.775),(.875,.107,.59),.125,.034,
                  rot=(0,0,pi/2),n=7)
        k.nap(arm,4600,.023,.0015)
        p=_corners(.788,.506,.09,7)
        k.stitch([(x-.0535,-.012+u,.775+v) for u,v in p+[p[0]]],(-1,0,0),.075,.0068)
        k.stitch([(x,-.45,.606),(x,-.45,.933)],(0,-1,0),.073,.0068)
    for x,y,z,h,colour in ((-2.222,-.130,.156,1.87,"Rosewood"),(-1.068,-.130,.156,1.87,"Marine"),
                           (.357,-.119,.71242,1.077,"Ochre"),(1.420,-.119,.71242,1.077,"Linden")):
        k.group(colour,(x,y,z))
        _pawn(k,(x,y),z,h,colour,64)
    return k.finish()


# Dot-matrix alphabet for changing race and track conditions. A slash is a row.
_SIGNS = {
    '未': '.....#...../.....#...../.#########./.....#...../.....#...../###########/....###..../...#.#.#.../..#..#..#../##...#...##/.....#.....',
    '定': '.....#...../###########/#.........#/#.#######.#/.....#...../.....#...../..#..#####./..#..#...../..##.#...../.#..##...../#.....#####',
    '小': '.....#...../.....#...../.....#...../..#..#..#../..#..#..#../.#...#...#./.#...#...#./#....#....#/.....#...../.....#...../...###.....',
    '雪': '.#########./.....#...../###########/#....#....#/#.##.#.##.#/..##.#.##../.#########./.........#./.#########./.........#./.#########.',
    '芝': '...#...#.../###########/...#...#.../....#....../.....#...../.########../.......#.../......#..../..#..#...../.#.##....../#....######',
    '晴': '.......#.../....#######/###....#.../#.#..#####./#.#....#.../#.#.#######/###......../#.#..#####./#.#..#...#./#.#..#####./###..#...#./.....#..##.',
    '良': '....#....../.....#...../.########../.#......#../.########../.#......#../.########.#/.#...#..##./.#....##.../.#.##...##./###.......#',
    'ダ': '..#..#.#/..#..#.#/.#####../.#...#../#....#../..#.#.../...##.../...#.#../..#...../.#....../#.......',
    'ー': '......../......../......../......../......../########/......../......../......../......../........',
    'ト': '.#....../.#....../.#....../.#....../.###..../.#..##../.#....#./.#....../.#....../.#....../.#......',
    '雨': '###########/.....#...../.....#...../###########/#....#....#/#.##.#.##.#/#....#....#/#.##.#.##.#/#....#....#/#....#....#/#....#...##',
    '曇': '..#######../..#.....#../..#######../.....#...../.#########./.#...#...#./#..#.#.#..#/..#######../###########/...#...#.../..#######..',
    '重': '..#######../.....#...../###########/.....#...../.#########./.#...#...#./.#########./.#...#...#./.#########./.....#...../###########',
    '稍': '..#...#.#.#/##....#.#.#/.#...#..#../####..####./.#.#..#..#./.#.##.####./#..#..#..#./#..##.####./...#..#..#./...#..#..#./...#..#..##',
    '不': '.........../###########/......#..../.....#...../....##...../...#.#.#.../..#..#..#../.#...#...#./#....#....#/.....#...../.....#.....',
    'm': '......./......./......./......./#.#..#./##.##.#/#..#..#/#..#..#/#..#..#/#..#..#/.......',
    ' ': '/'.join(['...'] * 11),
}


def _glyph(ch):
    if ch.isdigit():
        # 7 segment numerals with softened corners, 5 x 9 plus top/bottom gap.
        rows = np.zeros((11, 5), bool)
        mask = ("abcdef", "bc", "abged", "abgcd", "fgbc", "afgcd",
                "afgcde", "abc", "abcdefg", "abfgcd")[int(ch)]
        for i, key in enumerate('agd'):
            rows[1+i*4, 1:4] = key in mask
        for i, key in enumerate('bfce'):
            y, x = 2+(i//2)*4, 4-4*(i%2)
            rows[y:y+3, x] = key in mask
        rows[5, 0 if ch!='1' else 4] = ch in "0168"
        rows[5, 4] = ch in "013489"
        if ch == '1':
            rows[1, 2] = rows[2, 1] = True
            rows[1:9, 2] = True
            rows[1:9, 4] = False
            rows[9, 1:4] = True
        return rows
    return np.array([[c == "#" for c in line] for line in _SIGNS[ch].split('/')])


def _led_mesh(name, dots, r):
    # All lenses are modelled as individual caps. Two materials for two states.
    theta = np.arange(8) * (pi/4)
    rim = np.column_stack((np.cos(theta), np.zeros_like(theta), np.sin(theta)))
    lens = np.vstack((rim, .72*rim+(0, -.48, 0), (0., -.68, 0.)))
    verts = (np.array(dots)[:, None] + r*lens[None]).reshape(-1, 3).tolist()
    tris = np.array([face for i in range(8) for j in [(i+1)%8] for face in (
        (i,j,i+8),(j,j+8,i+8),(i+8,j+8,16))] + [(j+1,j,0) for j in range(1,7)])
    faces = (np.arange(len(dots))[:,None,None]*17+tris[None]).reshape(-1,3)
    return _mesh(name, verts, faces.tolist())


def _led_row(k, tag, x, y, z, text, pitch):
    parts = []
    for ch in text:
        if parts:
            parts.append(np.zeros((15,1),bool))
        glyph = _glyph(ch)
        pad = 15-len(glyph)
        parts.append(np.pad(glyph,((pad//2,pad-pad//2),(0,0))))
    data = np.hstack(parts)
    cols = 63
    if data.shape[1] > cols:
        raise ValueError("Condition too long for board")
    matrix = np.zeros((15, cols),bool)
    start = (cols-data.shape[1])//2
    matrix[:, start:start+data.shape[1]] = data
    for on, shade, size in ((True,'Bulb',.495),(False,'Off',.287)):
        rows, columns = np.where(matrix==on)
        loc = tuple(zip((columns-cols//2)*pitch,np.zeros(len(rows)),(7-rows)*pitch))
        k.part("LED."+tag+"."+shade, shade,(x,y,z),_led_mesh,loc,size*pitch)


def _daisy(k, pos, radius, tilt):
    x,y,z = pos
    for t in np.arange(5)*tau/5 + tilt:
        bud = k.ball("Petal","Snow",(x+.6*radius*cos(t),y,z+.6*radius*sin(t)),
                     (.485*radius,.28*radius,.307*radius),6)
        bud.rotation_euler.y = -t
    k.ball("Heart","YellowThread",(x,y-radius*.21,z),(.35*radius,)*3,6)


def _planter(k, cx):
    k.group("Planter",(cx,0,.196))
    rim = k.box("Rim","Stone",(cx,0,.416),(5.18,1.478,.442),.288,.124,flat=True,n=7)
    k.nap(rim,2100,.025,.0019)
    for h in (.342,.531):
        k.stitch([(cx-2.3,-.739,h),(cx+2.3,-.739,h)],(0,-1,0),.084,.009,"Ecru")
    k.box("Earth","Soil",(cx,0,.618),(4.94,1.246,.10),.218,.04,flat=True)
    for side in (-1,1):
        tree = k.box("Boxwood","DarkLeaf",(cx+side*2.09,-.153,.965),(.547,.702,.677),.143)
        k.nap(tree,6500,.048,.0023)
    for i in range(-2,3):
        x = cx+.732*i
        puff = k.ball("Moss","Moss" if i%2 else "Lime",(x,-.206,.911),(.39,.373,.355))
        k.nap(puff,7250,.046,.0024)
        for u,v in ((-.170,.057),(.052,.206),(.225,.067)):
            u,v = k.rng.uniform(-.054,.054,2)+(u,v)
            _daisy(k,(x+u,-.215-.37*sqrt(1-(u/.39)**2-(v/.355)**2),.911+v),
                   .073,k.rng.uniform(-.25,.25))
        if i < 2:
            for u,v in ((.3,.75),(.433,.718)):
                _daisy(k,(x+u,-.534,v),.085,k.rng.uniform(.2,.37))


def _cheek(name):
    rings = []
    for x, d in ((-.083,.045),(-.080,.018),(-.067,.006),(-.044,0),
                 (.044,0),(.067,.006),(.080,.018),(.083,.045)):
        rings.append([(x, y, .196+d+(z+1.06)*(.903-2*d+.556*(y+1.20))/2.12)
                      for y,z in _corners(2.4-2*d,2.12,.080,4)])
    return _rings(name, rings)


def _bleachers(k, cx):
    k.group("Pavilion",(cx,0,.196))
    wall = k.box("Back","Linen",(cx,1.052,1.96),(3.99,.32,3.519),.105)
    k.nap(wall,1460,.023,.00175)
    for i in range(3):
        top, y = .526+.56*i, -.827+.731*i
        piece = k.box("Terrace","Stone",(cx,y,(top+.196)/2),(3.66,.754,top-.196),.084)
        k.nap(piece,1740,.024,.0017,front=True)
        k.stitch([(cx-1.73,y-.377,top-.109),(cx+1.73,y-.377,top-.109)],
                 (0,-1,0),.086,.0065)
        for j in range(6):
            x = cx + .545*(j-2.5) + (.06 if j>=3 else -.06)
            _chair(k,(x,y,top),.482,"Olive",True)
    for side in (-1,1):
        x = cx+side*1.914
        cheek = k.part("Cheek","Linen",(x,0,0),_cheek)
        k.nap(cheek,1370,.026,.0018)
        rake = k.box("Binding","Cream",(x,-.05,1.675),(2.734,.18,.195),.086,
                     rot=(0,-.508,pi/2))
        k.nap(rake,1880,.03,.0019)
        k.stitch([(x+.09*side,-1.197,1.032),(x+.09*side,1.11,2.317)],
                 (side,0,0),.086,.008,"Stone")

    for u in (-1.744,0,1.744):
        for z,r,h in ((2.708,.122,2.193),(3.672,.195,.125)):
            post = k.pole("Pillar","Cream",(cx+u,.349,z),r,h)
            k.nap(post,1660,.025,.0016)
    roof = k.box("Canopy","Cream",(cx,0,3.817),(4.685,2.687,.282),.247,.13,flat=True,n=7)
    k.nap(roof,1900,.031,.0021)
    k.stitch([(cx-2.115,-1.344,3.808),(cx+2.115,-1.344,3.808)],
             (0,-1,0),.139,.012,"Sand")


def infield_for_race(surface, metres, weather, going):
    k = Kit("Infield",1.)
    _grass(k,10.978,3.755,.196)
    _bleachers(k,-2.85)
    x, z = 2.471, 3.048
    _planter(k,x)
    k.group("Board",(x,.34,.597))
    for dx in (-1.641,1.641):
        k.pole("Stem","Milk",(x+dx,.34,1.252),.142,1.33)
    k.box("ABS.Housing","Forest",(x,.34,z),(4.786,.438,2.592),.371,.155,n=9)
    k.box("ABS.Bezel","Frame",(x,.109,z),(4.283,.13,2.164),.192,.054,n=7)
    k.box("Mask","Screen",(x,.045,z),(4.139,.046,2.044),.121,.018,n=8)
    text = f"{surface} {metres}m", f"{weather}  {going}"
    for i, label in enumerate(text):
        _led_row(k,str(i+1),x,.020,z+(.467 if i==0 else -.467),label,.06225)
    k.root["display"] = " / ".join(text)
    return k.finish()


def build_infield_board():
    return infield_for_race("芝",1600,"晴","良")


# Grandstand modules. Dimensions are for the miniature proportions of the
# approved objects. Y in these helpers denotes a facade's front surface.
def _hem(k,x,y,z,w,colour,thread):
    bar = k.box("Valance",colour,(x,y+.95,z),(w,1.9,1.04),.247)
    k.border(x,y,z,w-.58,.43,.115,.50,.055,thread)
    k.nap(bar,16,.094,.011,front=True)


def _windows(k,x,y,z,w,h,count,pigment,frame,*,embroider=True):
    step = w/count
    body = k.box("Window",pigment,(x,y-.071,z),(w,.16,h),.135,.05,n=3)
    if embroider:
        k.nap(body,18,.081,.009,front=True)
    for i in range(count+1):
        sx = x+(i-count/2)*step
        k.box("Mullion",frame,(sx,y-.181,z),(.135 if i not in (0,count) else .255,
              .198,h+.227),.054,n=2)
        if i and embroider:
            k.border(sx-step/2,y-.15,z,step-.331,h-.4,.103,.428,.0375,"Linen")
    for side in (-1,1):
        k.box("Sill",frame,(x,y-.161,z+side*h/2),(w+.287,.32,.185),.072,n=3)


def _floodlight(k,x,y,z,cols,rows):
    w,h = cols*1.06+.438, rows*.942+.464
    for sx in (-1,1):
        k.pole("Light.Standard","Pewter",(x+sx*w*.27,y,z+.74),.145,1.573)
    case = k.box("Light.Box","Stone",(x,y,z+1.361+h/2),(w,.746,h),.246,n=4)
    k.nap(case,38,.113,.012)
    k.border(x,y-.374,z+1.361+h/2,w-.307,h-.291,.152,.37,.035,"Ecru")
    for i in range(cols):
        for j in range(rows):
            u,v = x+(i-(cols-1)/2)*1.06,z+2.067+j*.942
            k.ball("Light.Gasket","Pewter",(u,y-.384,v),(.505,.264,.46),8)
            k.ball("Light.Diffuser","Snow",(u,y-.562,v),(.422,.281,.397),9)


def _steps(k,x,front,floor,width,rise,depth,count,colour):
    for i in range(count):
        h = rise*(i+1)/count
        k.box("Tread",colour,(x,front+depth*(i+.5)/count,floor+.5*h),
              (width,depth/count+.055,h),.079,n=3)


def _audience(k,x,y,z,coat):
    k.ball("Visitor.Coat",coat,(x,y-.195,z+.625),(.503,.423,.71),8)
    for side in (-1,1):
        k.ball("Visitor.Sleeve",coat,(x+.422*side,y-.245,z+.516),(.145,.31,.373),6)
    k.ball("Visitor.Head","Honey",(x,y-.235,z+1.595),(.398,.391,.418),9)


def _hanshin_terrace(k):
    k.group("Terraces",(0,-3.5,2.336))
    coats = ("Marine","Ochre","Rosewood","Fir","Blue","Cream")
    spots = [
        {(2,1),(3,1),(8,1),(9,1),(5,4),(6,4)},
        {(11,1),(12,1),(2,2),(3,2),(4,2),(9,4),(10,4)},
        {(6,1),(7,1),(11,1),(12,1),(1,3),(2,3),(9,3),(10,3)},
        {(2,1),(3,1),(10,1),(11,1),(6,2),(7,2),(2,3),(3,3),(9,3),(10,3)}
    ]
    spacing, span, floor = 18.46, 15.565, 2.336
    for b in range(4):
        cx = (b-1.5)*spacing
        for j in range(5):
            z = floor+(j+1)*1.003
            y = -7.615+j*1.457
            k.box("Terrace","Stone",(cx,y,(floor+z)/2),(span,1.51,z-floor),.122,n=3)
            for i in range(14):
                p = cx+(i-6.5)*(span/14)
                _chair(k,(p,y,z),1.091,"Olive" if (i+2*j)%3 else "Sage",False)
                if (i,j) in spots[b]:
                    _audience(k,p,y,z,coats[k.rng.integers(0,len(coats))])
    for i in range(5):
        x = (i-2)*spacing
        _steps(k,x,-8.32,floor,spacing-span,5.007,7.28,10,"Linen")
        if i in (0,4):
            wallx = x + (-1.64 if not i else 1.64)
            k.box("Banister","Cream",(wallx,-4.642,5.543),(8.97,.55,.625),.195,
                  rot=(0,-.6,pi/2))
            _steps(k,wallx,-8.33,floor,.46,5.111,7.34,9,"Stone")


def _eave(obj):
    # Trim the parapet below the back of the sloping roof. The two tower
    # objects share a datablock and must get this adjustment only once.
    if obj.data.users == 1:
        top = obj.location.z + max(v.co.z for v in obj.data.vertices)
        for vert in obj.data.vertices:
            if vert.co.z > 0:
                y = max(0., vert.co.y + obj.location.y)
                vert.co.z += 29.823 - top - y*.353
        obj.data.update()


def _wings(k,side):
    sx = side*36.4
    k.group("Tower.L" if side<0 else "Tower.R",(sx,0,2.336))
    tower = k.box("Tower","StoneDark",(sx,2.385,15.435),(5.57,11.61,26.406),.561,.41,n=6)
    _eave(tower)
    k.nap(tower,21,.128,.012)
    k.border(sx,-3.42,15.435,4.74,25.637,.326,.472,.055,"Linen")
    for z in (12.535,18.107,23.684):
        _windows(k,sx,-3.42,z,2.221,2.704,2,"Glass","Stone")
    k.stitch([(sx+side*2.785,-2.703,2.891),(sx+side*2.785,-2.703,28.032)],
             (side,0,0),.421,.059,"Ecru")
    b = k.box("Pavilion","Linen",(43.194*side,2.006,5.687),(8.68,10.73,6.782),.244)
    k.nap(b,22,.135,.0125,front=True)
    _windows(k,43.135*side,-3.364,6.69,7.601,3.21,4,"Glass","Stone")
    k.box("Gable","Linen",(43.056*side,2.07,9.105),(8.824,10.573,.993),.125,
          rot=(0,side*.217,0))
    r = k.box("Hip","Linen",(43.196*side,1.55,10.052),(10.219,13.533,.937),.308,
              rot=(0,side*.227,0))
    k.nap(r,32,.125,.011)
    k.stitch([(38.96*side,-5.216,11.05),(47.7*side,-5.216,9.011)],
             (0,-1,0),.452,.049,"Ecru")
    for j in range(3):
        k.box("Side.Window","Glass",(47.539*side,-.88+2.724*j,6.627),
              (.234,2.503,3.10),.093)
    planter = k.box("Planter","Stone",(43.384*side,-6.79,2.363),(10.302,8.993,1.627),.732,
                    .222,flat=True)
    k.nap(planter,36,.095,.011)
    k.stitch([(38.844*side,-11.29,2.399),(47.66*side,-11.29,2.399)],
             (0,-1,0),.46,.061,"Ecru")
    for x,y,rad,col in ((39.976,-5.125,1.705,"DarkLeaf"),(43.085,-5.535,1.985,"Leaf"),
                        (46.29,-5.06,2.459,"Seat"),(42.014,-7.896,1.889,"Moss"),
                        (45.044,-7.882,2.065,"DarkLeaf"),(47.08,-8.94,1.711,"Fir"),
                        (43.743,-9.655,1.657,"Seat")):
        bush = k.ball("Shrub",col,(x*side,y,3+rad*.254),(rad,rad*.867,rad))
        k.nap(bush,258,.143,.0115,front=True)


def _hanshin_roof(k):
    k.group("Canopy",(0,0,28.19))
    angle, depth, mid = .337, 23.348, 30.396
    canopy = k.box("Canopy","Linen",(0,0,mid),(87.8,depth,1.488),.472,
                   flat=True,n=6,rot=(-angle,0,0))
    k.nap(canopy,19.2,.129,.014,limit=49000)
    edge = -depth/2*cos(angle)
    height = mid+depth/2*sin(angle)
    for dy,dz,shade in ((0,0,"Sand"),(-.154,-.361,"Cream")):
        k.stitch([(-43.395,edge+dy,height+dz),(43.395,edge+dy,height+dz)],
                 (0,-cos(angle),sin(angle)),.571,.072,shade)
    for u in np.linspace(-40,40,13):
        k.stitch([(u,v*cos(angle)-.744*sin(angle),mid-v*sin(angle)-.744*cos(angle))
                  for v in (-11.181,8.)],(0,-sin(angle),-cos(angle)),.578,.056,"Sand")
    for x in np.linspace(-36,36,7):
        _floodlight(k,x,-9.82,height+.166,4,1)


def build_hanshin_stand(*, display=True):
    k = Kit("Hanshin",6.2)
    if display:
        k.offset = np.array([0.,-10.,0.])
        _grass(k,99.984,54.195,1.176)
        k.offset = np.zeros(3)
    plinth = k.box("Base","Stone",(0,-.312,1.751),(96.708,18.531,1.17),.352,.274,flat=True)
    k.nap(plinth,14,.129,.015)
    k.stitch([(-47.65,-9.578,1.813),(47.65,-9.578,1.813)],(0,-1,0),.464,.061)
    k.group("Clubhouse",(0,3.,2.336))
    front = -.145
    block = k.box("Grandstand","Stone",(0,4.61,15.85),(68.,9.51,27.086),.374)
    _eave(block)
    k.nap(block,15.8,.123,.010)
    for j in range(5):
        z = 10.731+3.967*j
        for i in range(9):
            x = (i-4)*7.444
            _windows(k,x,front,z,6.946,2.425,4,"Glass","Pewter")
            if i<8:
                k.box("Pier","Linen",(x+3.722,front-.222,z),(.686,.587,3.242),.112,n=3)
        _hem(k,0,-2.654,z+1.996,68.957,"Linen","Sand")
    _hem(k,0,-.76,8.641,68.72,"Linen","Sand")
    k.stitch([(-33.661,9.365,25.352),(33.661,9.365,25.352)],(0,1,0),.406,.056)
    for side in (-1,1):
        _wings(k,side)
    _hanshin_terrace(k)
    _hanshin_roof(k)
    if not display:
        return k.finish()
    k.group("Paddock.Rail",(0,-13.324,1.176))
    rail = k.pole("Rail","Rail",(0,-13.324,3.254),.438,94.198,horiz=True)
    k.nap(rail,52,.101,.012)
    for x in np.linspace(-46.612,46.612,14):
        post = k.pole("Rail.Stay","Rail",(x,-13.324,2.18),.414,2.052)
        k.nap(post,73,.101,.011)
    return k.finish()


# Venue supplements ----------------------------------------------------------
def _commons(k, extent, glass, stone, bays, front):
    """Open colonnade around an independently modelled foyer."""
    k.box("Foyer",stone,(0,3.04,3.464),(extent+1.1,9.627,4.589),.391)
    unit = extent/bays
    for i in range(bays):
        x = (i-.5*(bays-1))*unit
        _windows(k,x,-1.79,3.466,unit-.533,2.751,3,glass,stone,embroider=False)
    _windows(k,0,-2.16,2.845,4.331,3.34,4,"Dim","Linen",embroider=False)
    for i in range(bays+1):
        x=(i-.5*bays)*unit
        k.box("Column",stone,(x,front+1.25,3.386),(1.412,1.673,4.411),.192,n=3)
        k.stitch([(x-.443,front+.413,1.464),(x-.443,front+.413,5.204)],
                 (0,-1,0),.442,.053,"Sand")


def _veranda(k,x,z,front,span,colour,rail):
    floor = k.box("Balcony",colour,(x,front/2+2,z-.664),(span,4-front,1.328),.262)
    k.nap(floor,14,.135,.013)
    k.border(x,front,z-.664,span-.513,.811,.185,.486,.056,"Sand")
    if rail:
        k.box("Guard.Rail",colour,(x,front+.248,z+1.059),(span-.485,.239,.208),.083,n=2)
        for u in np.linspace(x-span/2+.291,x+span/2-.291,int(span/2)+1):
            k.box("Guard.Post",colour,(u,front+.246,z+.508),(.175,.239,1.12),.062,n=2)


def _section(k,x,front,z,w,rows,depth,rise,seat,stair):
    """Banks are separated by usable steps. Seat backs follow each rake."""
    gutter = min(2.434,.146*w)
    gap = (w-gutter)/max(1,round((w-gutter)/1.415))
    for j in range(rows):
        y = front + depth*(j+.5)/rows
        top = z+(j+.29)*rise/rows
        k.box("Raked.Tier",stair,(x-.5*gutter,y,.5*(z+top)),(w-gutter,depth/rows+.067,top-z),
              .088,n=2)
        n = round((w-gutter)/gap)
        for i in range(n):
            xx = x - .5*gutter + gap*(i-.5*(n-1))
            _chair(k,(xx,y,top),min(1.144 if rows==3 else 1.304,gap*.943),seat,False)
    _steps(k,x+.5*(w-gutter),front,z,gutter,rise,depth,2*rows,stair)


def _stair_beam(k,x,y,z,depth,rise,shade):
    slope = np.arctan2(rise,depth)
    k.box("Stair.Rail",shade,(x,y+depth/2,z+rise/2+.917),
          (np.hypot(rise,depth)+.7,.629,1.835),.167,rot=(0,-slope,pi/2))
    k.stitch([(x,y-.269,z+1.512),(x,y+depth-.269,z+rise+1.512)],
             (0,-sin(slope),cos(slope)),.471,.042,"Flax")


def _fire_escape(k,x,side,front,top,run,rise,colour):
    # At each landing the next flight leads into the stair tower.
    a = np.arctan2(rise,run)*side
    for i in range(7):
        d = ((i+.5)/7-.5)*run
        k.box("Landing.Step",colour,(x+side*d,front+1.205,top-rise+(i+.5)*rise/7),
              (run/7+.073,2.018,rise/7+.571),.111,n=2)
    k.box("Escape.Rake",colour,(x,front,top-rise/2+.31),
          (np.hypot(rise,run)+.35,.771,1.876),.184,rot=(0,-a,0))
    k.stitch([(x-.48*run*side,front-.386,top-rise+.98),
              (x+.48*run*side,front-.386,top+.89)],(0,-1,0),.394,.055,"Ecru")
    for s in (-1,1):
        k.box("Landing",colour,(x+s*side*(.5*run+1.102),front+.835,
              top-(rise if s<0 else 0)+.369),(2.635,2.46,1.663),.187,n=3)


def _tokyo(k):
    _commons(k,53.33,"GreenGlass","Stone",7,-6.812)
    k.box("Backstage","StoneDark",(0,6.,13.796),(62.865,3.474,25.117),.378)
    for storey in range(4):
        z = 5.736+4.539*storey
        front = -6.82+storey*1.19
        _veranda(k,0,z,front,54.14,"Concrete" if storey<2 else "Stone",False)
        _windows(k,0,4.235,z+1.525,52.969,2.658,27,"GreenGlass","Pewter",embroider=False)
        for i in range(6):
            x = (i-2.5)*8.891
            _section(k,x,front+.2,z,8.891,3,4.372,2.249,"Ocher","Stone")
            if i<5:
                k.box("Tribune.Pier","Stone",(x+4.445,front+4.124,z+1.75),(.879,1.164,3.611),.119)
    _veranda(k,0,23.993,-1.922,53.72,"Stone",True)
    k.box("Mezzanine","Stone",(0,2.998,26.357),(59.82,6.213,5.102),.331)
    _windows(k,0,-.126,26.369,57.113,3.758,28,"GreenGlass","Pewter")
    for side in (-1,1):
        x=30.968*side
        core = k.box("Stair.Tower","Concrete",(x,1.825,13.787),(9.326,11.215,25.287),.335)
        k.nap(core,21,.128,.012)
        k.border(x,-3.783,13.787,8.72,24.747,.186,.523,.052,"Ecru")
        for i in range(5):
            _windows(k,x+side*2.865,-3.796,4.98+4.725*i,1.847,3.28,1,
                     "GreenGlass","Stone",embroider=False)
            _windows(k,x-side*1.913,-3.796,4.98+4.725*i,2.63,3.28,2,
                     "GreenGlass","Stone",embroider=False)
            k.box("Stair.Side.Window","GreenGlass",(x+side*4.724,1.886,4.779+4.691*i),
                  (.148,8.399,2.466),.074,n=3)
        for j in range(4):
            _fire_escape(k,x,-side,-6.31+.267*j,5.736+j*5.283,4.143,4.411,"Stone")
            if j<3:
                _fire_escape(k,x,side,-5.051+.267*j,10.182+j*5.283,4.143,4.411,"Pewter")
        k.box("End.Pier","Concrete",(x-.652*side,3.73,27.112),(1.349,1.765,2.635),.178)
    # Dark triangular ribs, skylight sandwiches and roof-edge piping.
    slope = .342
    for x in np.linspace(-33.48,33.48,9):
        rib = k.box("Skylight.Beam","Dark",(x,-.521,30.466),(1.987,17.321,2.011),.282,
                    rot=(-slope,0,0))
        k.nap(rib,16,.154,.0137)
        k.box("Skylight.Post","Dark",(x,1.745,27.588),(1.163,1.559,3.139),.191)
    for i in range(8):
        x = 8.37*(i-3.5)
        k.box("Rooflight","Snow",(x,-.521,30.837),(7.778,17.362,.885),.196,rot=(-slope,0,0))
        for y in (-6.347,-3.764,-1.182,1.401,3.984,6.566):
            k.box("Purlin","Pewter",(x,y,30.218-(y+.521)*np.tan(slope)),
                  (7.588,.225,.485),.092,rot=(-slope,0,0),n=3)
        k.box("Rooflight.Divider","Pewter",(x,-.52,30.331),(.205,16.718,.433),.084,
              rot=(-slope,0,0))
    lintel = k.box("Skylight.Edge","Dark",(0,-8.728,33.591),(72.348,1.395,1.834),.384)
    k.nap(lintel,33,.168,.017)
    k.border(0,-9.425,33.591,71.41,1.059,.181,.555,.064,"Flax")


def _nakayama(k):
    _commons(k,66.781,"GreenGlass","Linen",9,-7.023)
    _veranda(k,0,7.266,-7.023,67.834,"Cream",True)
    for j,w in enumerate((6.,18.121,18.121,18.121,6.)):
        x=(-30.231,-18.158,0,18.158,30.231)[j]
        _section(k,x,-6.596,7.266,w,6,9.104,6.281,"Blue","Ivory")
        _stair_beam(k,x-.5*w+.185,-6.597,7.266,9.104,6.12,"Cream")
    _stair_beam(k,33.251,-6.597,7.266,9.104,6.12,"Cream")
    for side in (-1,1):
        _fire_escape(k,29.568*side,-side,-7.335,6.419,4.756,4.674,"Linen")
    k.box("Clubhouse","Linen",(0,5.17,14.352),(67.881,5.51,26.469),.481)
    for level in range(2):
        z = 17.592+6.438*level
        _windows(k,0,2.393,z,65.907,3.779,25,"GreenGlass","Flax")
        _hem(k,0,-.191,z+3.176,69.319,"Cream","Sand")
        floor = k.box("Upper.Soffit","Ivory",(0,3.321,z+2.948),(68.781,7.138,1.803),.286)
        k.nap(floor,15,.15,.015)
        for side in (-1,1):
            x=31.481*side
            k.box("Colonnade.End","Linen",(x,1.724,z),(2.27,1.851,5.225),.216)
            for dx in (-.701,.701):
                k.stitch([(x+dx,.797,z-2.178),(x+dx,.797,z+2.178)],
                         (0,-1,0),.44,.053,"Sand")
    for side in (-1,1):
        k.box("Wing","Cream",(33.439*side,1.322,14.333),(1.291,11.105,26.32),.318)
        for j in range(4):
            k.box("Wing.Shadow","GreenGlass",(34.105*side,1.172,4.239+6.516*j),
                  (.242,9.331,3.197),.089,n=3)
            k.box("Wing.Sill","Ivory",(34.203*side,1.172,6.944+6.516*j),
                  (1.336,11.021,.87),.285,n=4)
    for x in np.linspace(-26.398,26.398,5):
        _floodlight(k,x,1.165,27.804,5,2)


def _vault(name,width,rise):
    # A shallow curved vault, swept with a round lip and real thickness.
    section = _corners(17.762,1.298,.41,6)
    u = np.linspace(-1.,1.,37)
    return _rings(name,[[(t*width/2,y,z+rise*(1-t*t)-.305*y) for y,z in section] for t in u])


def _chukyo(k):
    _commons(k,59.63,"GreenGlass","Stone",9,-6.741)
    _veranda(k,0,5.982,-6.934,62.234,"Linen",True)
    for i,shade in enumerate(("Red","Yellow","Yellow","Emerald","Blue")):
        x = (i-2)*10.972+.441
        _section(k,x,-6.63,5.982,10.973,6,9.633,5.962,shade,"Linen")
        _stair_beam(k,x-5.352,-6.175,5.982,9.184,5.962,"Linen")
    _stair_beam(k,27.919,-6.175,5.982,9.184,5.962,"Linen")
    k.box("Concourse","Stone",(0,5.346,6.418),(61.835,4.873,10.567),.216)
    k.box("Clubhouse","Linen",(-13.214,5.254,14.616),(29.219,5.139,7.951),.214)
    for level in (0,1):
        z = 13.537+level*3.451
        _windows(k,-13.193,2.671,z,28.77,2.661,13,"GreenGlass","Stone")
        _hem(k,-13.193,1.551,z-1.533,29.518,"Linen","Sand")
    for level in (0,1):
        k.box("Back.Row","Pewter",(14.881,4.11+1.712*level,12.362+.983*level),
              (26.487,1.826,.83),.139,n=3)
        for i in range(18):
            _chair(k,(2.776+i*1.433,4.12+1.712*level,12.661+.983*level),1.392,"Dark",False)
    for i in range(6):
        x = -35.247+i*14.097
        k.box("Truss","Stone",(x,1.696,15.331),(1.107,1.244,10.212),.16)
        k.box("Truss.Foot","Ivory",(x,1.696,19.314),(1.403,1.508,1.108),.261)
    left = k.box("Atrium","GreenGlass",(-31.223,.493,10.251),(7.541,14.073,18.284),.306)
    k.nap(left,14,.123,.012)
    for q in range(4):
        x = -34.751+q*2.405
        k.box("Atrium.Upright","Stone",(x,-6.637,10.251),(.271,.339,18.284),.086,n=3)
    for i in range(6):
        k.box("Atrium.Side","Stone",(-35.049,-6.44+2.667*i,10.251),(.34,.26,18.284),.081,n=3)
    for z in np.linspace(1.804,19.161,7):
        k.box("Atrium.Transom","Stone",(-31.167,-6.586,z),(7.94,.381,.242),.083,n=3)
        k.box("Atrium.Transom","Stone",(-35.048,.461,z),(.292,14.264,.246),.084,n=3)
    core = k.box("Service.Tower","Pewter",(31.637,2.615,9.693),(7.091,9.686,17.026),.463)
    k.nap(core,21,.167,.013)
    k.box("Service","StoneDark",(31.947,-3.427,8.293),(7.662,4.944,14.19),.233)
    for z in (3.216,7.899,12.005):
        _windows(k,31.941,-5.924,z,5.509,2.114,4,"GreenGlass","Flax")
    k.border(31.947,-5.9,8.293,7.071,13.634,.141,.446,.057,"Flax")
    for i,rise in enumerate((2.213,3.876,3.079,2.93,2.481)):
        x=-28.34+14.17*i
        z=20.581
        roof=k.part("Scallop","Linen",(x,.07,z),_vault,14.317,rise)
        k.nap(roof,21,.141,.014)
        for dy in (-8.813,8.813):
            contour=[(x+t*7.1585,dy+.07,z+rise*(1-t*t)-.305*dy) for t in np.linspace(-.988,.988,47)]
            k.stitch(contour,(0,1 if dy>0 else -1,0),.526,.103,"Cream")
        for dx in (-6.614,0):
            k.stitch([(x+dx,y+.07,z+rise*(1-(dx/7.1585)**2)-.65-.305*y)
                      for y in (-8.413,8.413)],(0,-.305,-1),.578,.068,"Sand")


def _kyoto(k):
    _commons(k,66.184,"Sky","Linen",9,-7.12)
    k.box("Lounge","Stone",(0,5.388,11.319),(67.374,4.391,20.427),.318)
    k.box("Link","Stone",(0,1.794,12.611),(8.491,4.272,13.813),.293)
    _windows(k,0,-.345,12.547,7.716,11.135,3,"Glass","Stone")
    for z in (7.058,10.797,14.536,18.275):
        k.box("Bridge.Beam","Concrete",(0,-.572,z),(7.714,.339,.242),.084,n=3)
    _hem(k,0,-1.776,6.932,8.718,"Linen","Sand")
    for side in (-1,1):
        x = 19.018*side
        _veranda(k,x,5.874,-7.075,29.868,"Ivory",True)
        for j in range(4):
            u = x+(j-1.5)*7.36
            _section(k,u,-6.702,5.874,7.347,4,6.413,4.57,"Linen","Pewter")
        for dx in (-14.918,14.918):
            _stair_beam(k,x+dx,-6.717,5.844,6.663,4.662,"Cream")
        k.box("Lower.Gallery","Linen",(x,3.624,11.53),(29.707,6.447,4.857),.238)
        k.box("Upper.Gallery","Linen",(x,3.023,18.353),(29.806,9.483,7.221),.283)
        _hem(k,x,-2.77,14.592,30.405,"Ivory","Sand")
        _hem(k,x,-2.095,21.629,30.321,"Ivory","Sand")
        _windows(k,x,.39,11.982,29.514,2.706,14,"Sky","Stone")
        _windows(k,x,-1.745,18.003,29.514,3.986,14,"Sky","Linen")
        for s in range(6):
            k.box("Pier","Stone",(x+(s-2.5)*5.004,-.066,12.159),(.578,.953,3.861),.113,n=3)
            k.box("Window.Side","Sky",(x+14.9*side,-1.053+s*1.497,17.971),
                  (.269,1.353,3.996),.108,n=3)
    # Projecting copper-gold underside, stitched linen edge and individually
    # padded battens, including the return over the entrance.
    alpha=.266
    for i in range(61):
        x=(i-30)*1.138
        k.box("Timber","Honey" if i%3 else "Ocher",(x,-.654,23.145),
              (1.128,17.682,.593),.137,rot=(-alpha,0,0),n=3)
    roof=k.box("Canopy","Cream",(0,-.537,23.814),(71.383,18.546,1.167),.473,rot=(-alpha,0,0))
    k.nap(roof,24,.154,.016)
    k.stitch([(-35.036,-9.49,26.268),(35.036,-9.49,26.268)],
             (0,-1,0),.526,.066,"Sand")


def build_venue_stands():
    k = Kit("Venues",7.,create_base=False)
    # The display stand belongs to the studio; four standalone child assets
    # keep a local ground-plane origin when instanced into another scene.
    k.root["shelf_y"] = 0.
    k.root["shelf_z"] = 36.692
    for tag,fn,side,top in (("Tokyo",_tokyo,-1,True),("Nakayama",_nakayama,1,True),
                            ("Chukyo",_chukyo,-1,False),("Kyoto",_kyoto,1,False)):
        position = (38.19*side,11.507 if top else -11.507,k.root["shelf_z"] if top else 0.)
        k.group(tag,position)
        k.offset=np.array(position)
        _grass(k,74.559,19.832,1.221)
        fn(k)
    return k.finish()
