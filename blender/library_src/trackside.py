"""Sewn racecourse furniture. build_* reconstruct the illustrated examples.

For another race, pass explicit identifiers and lettering to make_*.
The sample frame numbers and names do not participate in race data lookup.
For banners and finish posts, colours is a validated mapping of race and
venue to #RRGGBB. Omit it to reproduce the original fabric swatches.

Each top level collection has a detachable DisplayBase. The top of the grass
is the datum z=0 for reuse on the main course. The show side faces -Y.
"""

from math import cos, pi, sin, tau

import bpy
import numpy as np

from trackside_fabric import Fabric, group, rectangle, front, resample


_CREST_GROUND = "0c2d1e"


def _kit(name, scale, seed, *, dyes=None):
    if dyes is None:
        dyes = {}
    f = Fabric(name, scale, seed)
    f.ivory = f.dye("Cream", "f2d8ad")
    f.red = f.dye("Carmine", "a30e16")
    f.green = f.dye("Pine", dyes.get("Pine", "12381e"))
    f.gold = f.dye("Gold", "f8bd4e", True)
    f.thread = f.dye("Pearl", "fff2d7", True)
    f.line = f.dye("Butterscotch", "c09a4d", True)
    f.mint = f.dye("Seafoam", "368a71")
    f.navy = f.dye("Navy", dyes.get("Navy", "122343"))
    return f


def _turf(f, width, depth, height, radius=74, y=0, double=False):
    base = group(f.root, "DisplayBase")
    base['removable'] = True
    green = f.dye("Spring", "95a243")
    gold = f.dye("Turf edging", "ced46a", True)
    if double:
        f.panel(base, "Backing", f.dye("Field", "394e15"), (0, y, -height*.62),
                (width, depth, height*.76), radius, 12, .006, 'XY')
        side = rectangle(width, depth, radius)
        f.hem(base, "Backing stitch", f.thread,
              np.column_stack((side, np.full(len(side), -34)))+(0, y, 0),
              22, 2.45, (0, -1, 0))
        height *= .35
    f.panel(base, "Turf", green, (0, y, -height/2),
            (width, depth, height), radius, 13, .013, 'XY')
    rim = rectangle(width, depth, radius)
    if not double:
        f.hem(base, "Edging", gold, np.column_stack((rim, np.full(len(rim), -15)))+
              (0, y, 0), 20, 2.4, (0, -1, 0))
    return base


def _ring(x, y, z, r, n=64):
    t = np.linspace(0., tau, n, endpoint=False)
    return np.stack((r*np.cos(t)+x, r*np.sin(t)+y, np.full(n, z)), axis=1)


def _sign(f, col, shape, ink, trim, text, ctr, size, letter_size,
          *, radius, edge, inset, pitch, seam, font='arialbd.ttf'):
    x, y, z = ctr
    w, d, h = size
    f.panel(col, "Pad", shape, ctr, size, radius, edge, .047)
    border = rectangle(w-2*inset, h-2*inset, radius-inset)
    for face in (-1, 1):
        a = y+face*d/2
        f.hem(col, "Running stitch", trim, front(border, a)+(x, 0, z),
              seam, seam*.095, (0, face, 0))
        f.satin_label(col, ink, text, (x, a, z), *letter_size, font=font, pitch=pitch,
                      loft=7 if h > 210 else 4.5, back=face > 0)


def build_distance_signs():
    return distance_signs_for_race(1600)


def distance_signs_for_race(metres):
    # Remaining-distance markers are independent of the length of the race.
    return make_distance_signs(distances=("2", "4"), start=f"START {metres}m")


def make_distance_signs(*, distances, start):
    """Two removable banded distance markers and a separate, two-sided sign."""
    f = _kit("DistanceSigns", .0069, 202612)
    _turf(f, 1390, 460, 38, 88)
    red = f.dye("Vermilion", "c21817", True)
    for x, number in zip((-480, -105), distances, strict=True):
        post = group(f.root, "Distance."+str(number))
        for i in range(8):
            a = 0 if i == 0 else 22+i*66
            b = 22+(i+1)*66
            f.rod(post, "Stripe", f.red if i%2 else f.ivory, (x, 0, a),
                  (x, 0, b+.6), 39.5+(i+1)%2, .046, 4.5)
            if i:
                f.hem(post, "Join", f.thread, _ring(x, 0, a, 39.4),
                      19, 2.25, (0, 0, 1))
        _sign(f, post, f.ivory, f.green, red, str(number), (x, 0, 657), (230, 90, 226),
              (110 if str(number) == "2" else 118, 145), radius=41, edge=15, inset=15,
              pitch=1.68, seam=28)
    sign = group(f.root, "Start")
    for x in (168, 522):
        f.rod(sign, "Leg", f.ivory, (x, 0, 0), (x, 0, 185), 27, .04, 4)
    _sign(f, sign, f.green, f.thread, f.thread, start, (345, 0, 255),
          (570, 64, 187), (478, 74), radius=39, edge=15, inset=15, pitch=1.41, seam=28)
    return f.root


def _gate_leaf(f, stall, x, side, face):
    """Hinged front grilles and padded rear gates rotate about their own pins."""
    leaf = group(stall, ("Front" if face < 0 else "Back")+(".L" if side < 0 else ".R"))
    pilot = x+118*side
    cx = x+61*side
    y = face*253
    if face < 0:
        pad = f.dye("Kick", "284727")
        honey = f.dye("Linen", "e4bf89")
        # Rolled binding, with continuous round corners.
        rim = rectangle(107, 334, 12)
        f.hem(leaf, "Edge stitch", f.line, front(rim, y-10)+(cx, 0, 204), 19, 1.5)
        for dx in (-17, 17):
            f.rod(leaf, "Grille", f.ivory, (cx+dx, y, 203), (cx+dx, y, 370), 8.8, .023, 4)
        for z in (38, 206, 370):
            f.rod(leaf, "Reinforced bar", f.ivory, (cx-55, y, z),
                  (cx+55, y, z), 11, .023)
        for dx in (-53, 53):
            f.rod(leaf, "Vertical rim", f.ivory, (cx+dx, y, 29),
                  (cx+dx, y, 379), 9.6, .023)
        f.panel(leaf, "Apron", honey, (cx, y, 122), (99, 21, 166), 10, 5)
        f.hem(leaf, "Top hem", f.thread, [(cx-47, y-10, 198), (cx+47, y-10, 198)],
              18, 1.8, closed=False)
        f.panel(leaf, "Knee pad", pad, (cx, y-11, 106), (101, 18, 113), 11, 6)
        f.hem(leaf, "Saddle stitch", f.thread, front(rectangle(88, 100, 7), y-20)
              + (cx, 0, 106), 20, 1.76)
    else:
        f.panel(leaf, "Back pad", f.dye("Backing", "395226"),
                (cx, y, 229), (118, 27, 398), 17, 9, .013)
        for sign in (-1, 1):
            f.hem(leaf, "Join", f.line, front(rectangle(97, 374, 13), y+sign*13.5)
                  + (cx, 0, 229), 18, 1.46, (0, sign, 0))
    for z in (115, 326):
        f.rod(leaf, "Hinge", f.ivory, (pilot, y+face*11, z-27), (pilot, y+face*11, z+27),
              11.8, .022, 5)
        for dz in (-17, 17):
            f.yarn(leaf, "Wrap", f.line, _ring(pilot, y+face*11, z+dz, 11.55), 1.3, True)
    pivot = bpy.data.objects.new("Pin."+leaf.name, None)
    pivot.empty_display_type = 'CIRCLE'
    pivot.empty_display_size = 14*f.scale
    pivot.location = np.asarray((pilot, y+face*11, 0))*f.scale
    pivot['outward_degrees'] = -87*side*face
    for ob in leaf.objects:
        ob.parent = pivot
        ob.location = -pivot.location
    leaf.objects.link(pivot)


def _outrigger(f, col, side, limit):
    rim = f.dye("Ash", "403633")
    rubber = f.dye("Tyre", "423939")
    x = side*(limit+73)
    end = side*limit
    for y in (-243, 243):
        f.rod(col, "Axle", f.green, (end, y, 76), (x, y, 76), 22)
        f.rod(col, "Upright", f.green, (x, y, 81), (x, y, 320), 19)
        f.rod(col, "Diagonal", f.green, (x, y, 304), (end, y, 638), 16)
        sign = 1 if y > 0 else -1
        face = y+49*sign
        f.rod(col, "Tyre", rubber, (x, y-46*sign, 78), (x, face, 78), 78, .025, 18)
        f.rod(col, "Hub", rim, (x, face-8*sign, 78), (x, face+10*sign, 78), 47, .025, 7)
        f.bead(col, "Cap", rubber, (x, face+10*sign, 78), (24, 12, 24), fuzz=.035)
        t = np.linspace(0., tau, 64, endpoint=False)
        ring = front(np.stack((np.cos(t), np.sin(t)), axis=1)*49, face)+(x, 0, 78)
        f.hem(col, "Wheel stitch", f.thread, ring, 19, 1.7, (0, sign, 0))
    for z in (145, 308):
        f.rod(col, "Beam", f.green, (x, -250, z), (x, 250, z), 20)
        f.hem(col, "Long seam", f.line, [(x+19*side, -235, z), (x+19*side, 235, z)],
              19, 1.2, (side, 0, 0), False)
    f.rod(col, "Spine", f.green, (end, -250, 711), (end, 250, 711), 23)
    f.hem(col, "Spine seam", f.line, [(end+23*side, -252, 711), (end+23*side, 252, 711)],
          19, 1.3, (side, 0, 0), False)


def build_start_gate():
    return make_start_gate(cards=((1, 1), (2, 2), (3, 3), (4, 4)))


def make_start_gate(*, cards):
    """Sequence of (horse number, frame colour index) pairs, one per bay.

    Card order is independent from frame colour. Change the cards to match
    the race. Swing each Pin.* empty out around local Z for a start.
    """
    if not cards:
        raise ValueError("At least one stall is required")
    f = _kit("StartGate", .005, 202611)
    pitch = 288
    limit = pitch*len(cards)/2
    _turf(f, 2*limit+370, 795, 35, 102)
    frame = group(f.root, "Carriage")
    truss = f.dye("Spruce", "1a3922")
    wall = f.dye("Olive", "495e2c")
    cream = f.dye("Card.White", "fff8e8")
    dark = f.dye("Card.Black", "171416")
    colors = (cream, dark, f.red, f.dye("Card.Blue", "123879"),
              f.dye("Card.Yellow", "feda32"), f.dye("Card.Green", "108544"),
              f.dye("Card.Orange", "ef8122"), f.dye("Card.Pink", "ed87ae"))
    for side in (-1, 1):
        _outrigger(f, frame, side, limit)
        y = side*243
        for z in (578, 711):
            f.rod(frame, "Truss", truss, (-limit-20, y, z), (limit+20, y, z),
                  24, .025, 10)
            f.hem(frame, "Seam", f.thread, [(-limit, y+side*24, z+5),
                  (limit, y+side*24, z+5)], 18, 1.25, (0, side, 0), False)
    for i in range(len(cards)+1):
        x = -limit+pitch*i
        for side in (-1, 1):
            y = side*243
            f.rod(frame, "Stanchion", truss, (x, y, 0), (x, y, 588), 24, .023, 9)
            f.rod(frame, "Post", truss, (x, y, 576), (x, y, 729), 17, .022, 7)
            if i == 0 or i == len(cards):
                for z in (578, 711):
                    f.panel(frame, "Corner binding", truss, (x, y, z), (55, 59, 58), 13, 11)
                    for dx in (-12, 12):
                        f.hem(frame, "Tack", f.thread, [(x+dx, y+side*30, z-16),
                              (x+dx, y+side*30, z+16)], 19, 1.7, (0, side, 0), False)
        f.panel(frame, "Divider", wall, (x, 0, 233), (40, 475, 382), 18, 15,
                .012, 'YZ')
        for side in (-1, 1):
            f.hem(frame, "Top binding", f.thread, [(x+20*side, -229, 407),
                  (x+20*side, 229, 407)], 20, 1.27, (side, 0, 0), False)
    for i, (number, frame_no) in enumerate(cards):
        if frame_no not in range(1, 9):
            raise ValueError("A frame index must be 1 through 8")
        x = -limit+(i+.5)*pitch
        bay = group(f.root, "Stall."+str(i+1))
        bay["horse_no"] = str(number)
        bay["frame_no"] = int(frame_no)
        patch = colors[frame_no-1]
        ink = dark if frame_no in (1, 5) else f.thread
        for sign in (-1, 1):
            y = 243*sign
            for side in (-1, 1):
                f.rod(frame, "V brace", truss, (x+side*pitch/2, y, 711), (x, y, 577),
                      14, .014)
                _gate_leaf(f, bay, x, side, sign)
            card = group(bay, "Bib."+("Front" if sign < 0 else "Back"))
            f.panel(card, "Backing", truss, (x, sign*258, 645), (142, 20, 139), 28, 9, .008)
            f.panel(card, "Patch", patch, (x, sign*279, 645), (144, 35, 140), 28, 13,
                    .043)
            f.hem(card, "Running stitch", f.line if frame_no == 1 else f.thread,
                  front(rectangle(126, 122, 20), sign*296)+(x, 0, 645), 16,
                  1.7 if frame_no == 1 else 1.32, (0, sign, 0))
            f.satin_label(card, ink, str(number), (x, sign*296.5, 645),
                          (50 if str(number) == '1' else 69) if len(str(number)) == 1 else 108,
                          95, font="arialbd.ttf", pitch=1.58, loft=5., back=sign > 0)
    return f.root


def _fan(f, col, origin, direction, span, radius, flowers=False, warp=None):
    """Pleated silk sector with exposed bamboo ribs and a tied pivot."""
    x, y, z = origin
    tan = f.dye("Fan.Ivory", "e6bd84", True)
    ribs = np.linspace(direction-span/2, direction+span/2, 8)

    def fold(point):
        return warp(point) if warp else point

    def point(a, t, depth=0):
        return np.array([x+radius*t*cos(a), y-depth, z+radius*t*sin(a)])

    for i, (a, b) in enumerate(zip(ribs[:-1], ribs[1:])):
        fan = []
        for u in np.linspace(0, 1, 9):
            angle = a+(b-a)*u
            profile = rectangle(6, radius*.49, 2, 4)
            fan.append([point(angle, .75+dr/radius, 2-d+sin(pi*u)*2)
                        for d, dr in profile])
        f.grid(col, "Pleat", tan if i%2 == 0 else f.ivory, fold(np.asarray(fan)), .025)
    for a in ribs:
        f.yarn(col, "Fan stay", f.gold, fold(np.array([point(a, t, 7) for t in
               np.linspace(-.09, 1, 21)])), 1.57)
    trim = fold(np.array([point(a, .96, 7) for a in np.linspace(ribs[0], ribs[-1], 55)]))
    f.hem(col, "Brocade", f.line, trim, 10, 1.05, closed=False)
    f.bead(col, "Fan knot", f.gold, fold(point(direction, .035, 9)), (8, 4, 5), direction-pi/2)
    if flowers:
        silk = f.dye("Blush", "ef9381", True)
        for i, offset in enumerate((-.37, 0, .37)):
            a = direction+offset
            stem = fold(np.array([point(a, s, 9) for s in np.linspace(.47, .73, 9)]))
            f.yarn(col, "Twig", f.dye("Sage", "708a41"), stem, 1.68)
            f.bead(col, "Leaf", f.materials["Sage"], fold(point(a+.056, .58, 9)),
                   (7, 2.5, 3.8), a+.85)
            _daisy(f, col, fold(point(a, .73, 12)), silk, 16 if i == 1 else 13, 5)


def _daisy(f, col, origin, mat, size, n):
    x, y, z = origin
    for a in np.linspace(.14, tau+.14, n, endpoint=False):
        p = (x+size*.53*cos(a), y, z+size*.53*sin(a))
        f.bead(col, "Petal", mat, p, (size*.47, 3.7, size*.225), a, .018)
    f.bead(col, "Heart", f.gold, (x, y-3, z), (size*.2, 4, size*.2))


def _hedge(f, w, y, depth, h):
    """Wound tufts across the crown, front and back of the clipped hedge."""
    col = group(f.root, "Hedge")
    dyes = (f.dye("Boxwood", "425215"), f.dye("Moss", "5b661a"), f.dye("Lime", "657421"))
    f.panel(col, "Clipped hedge", dyes[0], (0, y, h/2), (w, depth, h),
            min(49, h*.4), 30, .023)
    n = int(w/16)
    centres = []
    for a in np.linspace(0., pi, 14):
        # A rounded crown with an irregular fringe round the shoulders.
        for i in range(n):
            centres.append((w*((i+.5)/n-.5)*.98, y+depth*.49*np.sign(cos(a))*abs(cos(a))**.55,
                            h*(.1+.88*sin(a))))
    means = np.array(centres)+f.rng.normal(0, 6, (len(centres), 3))
    t = np.linspace(-.26, tau+.26, 11)
    for i, mat in enumerate(dyes):
        pos = np.repeat(means[i::3], 16, axis=0)
        d = f.rng.normal(size=pos.shape)
        d /= np.linalg.norm(d, axis=1)[:, None]
        v = np.cross(d, f.rng.normal(size=d.shape))
        v /= np.linalg.norm(v, axis=1)[:, None]
        curl = d[:, None]*np.cos(t)[:, None] + v[:, None]*np.sin(t)[:, None]
        nap = (pos+f.rng.normal(0, 5, pos.shape))[:, None] + curl*11
        nap[..., 2] = np.maximum(nap[..., 2], 3)
        f.threads(col, "Topiary", mat, nap, 3.5)


def _bouquet(f, col, x, y, z, r, white):
    """Pompom chrysanthemum. Continuously wound loops over a padded core."""
    leaf = f.dye("Bottle leaf", "3a531e")
    ruby = f.dye("Ruby", "a60b29")
    cream = f.dye("Vanilla", "f7dc99")
    dye = cream if white else ruby
    for a in np.linspace(.2, tau+.2, 5, endpoint=False):
        bud = (x+cos(a)*r*.85, y+r*.69, max(z+sin(a)*r*.88, r*.7))
        f.bead(col, "Foliage", leaf, bud, (r*.84, r*.46, r*.42), a, .013)
    f.bead(col, "Pom", dye, (x, y, z), (r*.9, r*.74, r*.85), fuzz=.06)
    loops = []
    a = np.linspace(-.7, pi+.7, 25)
    for k in np.linspace(0., tau, 16, endpoint=False):
        loops.append(np.stack((x+r*cos(k)*.83*np.sin(a), y-r*.86*np.cos(a),
                                z+r*sin(k)*.83*np.sin(a)), axis=1))
    f.threads(col, "Winding", dye, loops, r*(.118+.077*np.abs(np.sin(a))))
    f.bead(col, "French knot", f.gold, (x, y-r, z), (r*.14, r*.12, r*.14))


_SMALL = "ァィゥェォッャュョヮぁぃぅぇぉっゃゅょゎ"


def _banner_lines(title):
    """Set short names in one line. Keep common race suffixes together."""
    if not title.strip():
        raise ValueError("The banner name cannot be empty")
    if len(title) <= 6:
        return (title,)
    for suffix in ("ステークス", "フィリーズ", "チャンピオンシップ", "マイル", "女王杯", "カップ"):
        if title.endswith(suffix):
            left = title[:-len(suffix)]
            if len(left) > 8 and "杯" in left[:-1]:
                i = left.index("杯")+1
                return left[:i], left[i:], suffix
            return left, suffix
    cuts = [i for i in range(1, len(title))
            if title[i] not in _SMALL+"ー）" and title[i-1] != "（"]
    cut = min(cuts, key=lambda i: abs(2*i-len(title)))
    return title[:cut], title[cut:]


def _flag(f, col, x, z, color, title, side):
    """Two-sided fabric with a real rippled hem. Map all embroidery identically."""
    w, h, depth = 580., 211., 12.
    y = -19
    gold = f.dye("Gold floss", "e4a533", True)

    def wave(xyz):
        out = np.array(xyz, dtype=float)
        s = (out[..., 0]-x)/w
        q = (out[..., 2]-z)/h+.5
        fold = sin(.2*side)+np.cos(s*tau*3.45+.5*side)
        out[..., 1] += (1.-q)*(17*fold + 3.*np.sin(tau*s*6))
        out[..., 0] += 20*(1.-q)*s
        out[..., 2] += (1.-q)*8*fold-q*(4+4*np.cos(s*tau*2.3+pi))
        return out

    # Sweep a rounded side profile along the rail, allowing the scallops
    # to reach the very edge. Both faces and the bottom fold are continuous.
    rings = []
    for dx in np.linspace(-w/2, w/2, 201):
        inset = min(8, max(0, abs(dx)-w/2+8))
        dh = 8-(64-inset**2)**.5
        profile = rectangle(depth, h-2*dh, 5, 6)
        rings.append(np.column_stack((np.full(len(profile), dx+x), profile+(y, z))))
    f.grid(col, "Felt", color, wave(np.array(rings)), .044)
    seam = resample(front(rectangle(w-29, h-30, 10), y-depth/2)+(x, 0, z), 3.5)[:-1]
    f.hem(col, "Gold hem", gold, wave(seam), 17, 2.7)
    home = side < 0
    lines = _banner_lines(title)
    if len(lines) == 1:
        f.satin_label(col, f.thread, title, (x-side*64, y-depth/2, z+6),
                      min(395 if home else 347, 98*len(title)),
                      81 if home else min(91, 425/len(title)), font='yumindb.ttf',
                      pitch=1.13, loft=3.8, warp=wave)
    else:
        # One embroidered object. Centre each line before draping the fabric.
        cx = x-side*64
        line_height = 148/len(lines)
        width = min(347, line_height*max(map(len, lines)))
        def drape(points):
            rows = np.floor((z+74-points[..., 2].mean(axis=1))/line_height)
            for i in range(len(lines)):
                mask = rows == i
                xs = points[mask, :, 0]
                points[mask, :, 0] += cx - (xs.min()+xs.max())/2
            return wave(points)
        text = f.satin_label(col, f.thread, "\n".join(lines), (cx, y-depth/2, z),
                             width, 138, font='yumindb.ttf', pitch=.89, loft=3.8, warp=drape)
        text.name = text.data.name = "Satin."+title
        text["text"] = title
        text["lines"] = "\n".join(lines)
    _fan(f, col, (x+side*181, y-depth/2, z-55), pi/2-side*.37, 1.51, 96, True, wave)
    for dx in (-241, 0, 241):
        # The tabs wrap over and round the entire rail before being tacked
        # onto both sides of the cloth.
        tab = []
        for a in np.linspace(0, pi, 25):
            edge = rectangle(33, 9, 4, 5)
            tab.append([(x+dx+u, (23+v)*cos(a), 345+(23+v)*sin(a)) for u, v in edge])
        f.grid(col, "Hanger", color, tab, .038)
        f.panel(col, "Fastener", color, (x+dx, -24, 315), (34, 15, 71), 6, 4, .041)
        def turn_under(points):
            p = np.array(points)
            u = np.clip((p[..., 2]-287)/54, 0, 1)
            p[..., 1] += 33*(.5-.5*np.cos(pi*u))
            return p
        bands = []
        for z_row in np.linspace(280, 350, 33):
            outline = rectangle(32, 11, 4)
            bands.append(np.column_stack((outline+(x+dx, -11), np.full(len(outline), z_row))))
        f.grid(col, "Turnunder", color, turn_under(bands), .022)
        f.hem(col, "Loop tack", f.thread,
              front(rectangle(22, 19, 4), -32)+(x+dx, 0, 299), 10, 1.55)


def build_banners():
    return make_banners(venue="阪神競馬場", race="桜花賞")


def make_banners(*, venue, race, colours=None):
    """Independent slings on a freestanding padded rail."""
    dyes = {} if colours is None else {"Pine": colours["venue"][1:], "Navy": colours["race"][1:]}
    f = _kit("Banners", .0032, 202622, dyes=dyes)
    _turf(f, 1560, 1100, 47, 120, y=-163)
    rail = group(f.root, "Rail")
    f.rod(rail, "Crossbar", f.ivory, (-723, 0, 345), (723, 0, 345), 22, .042, 11)
    sea = f.dye("Sage cloth", "719d70")
    for side in (-1, 1):
        for sign in (-1, 1):
            f.rod(rail, "Strut", sea, (side*675, sign*99, 0),
                  (side*640, 0, 338), 20, .038, 5)
        for dy in (-1, 1):
            f.yarn(rail, "Saddle tack", f.thread, [(side*669, 66*dy, 149),
                   (side*658, 72*dy, 170), (side*646, 66*dy, 149)], 1.75)
    _flag(f, group(f.root, "Venue"), -306, 205, f.green, venue, -1)
    _flag(f, group(f.root, "Race"), 306, 205, f.navy, race, 1)
    _hedge(f, 1505, 250, 175, 195)
    blooms = group(f.root, "Flowers")
    for side in (-1, 1):
        for x, z, white in ((701, 79, True), (744, 111, False), (749, 53, False)):
            _bouquet(f, blooms, side*x, 138, z, 26, white)
    return f.root


def _cord(f, col, points, radius=5, closed=False):
    """Three spun strands follow the edge of the shoe and medallion."""
    path = resample(points, 2.1, closed)
    tangent = np.gradient(path, axis=0)
    transverse = np.cross(tangent, (0, -1, 0))
    transverse /= np.linalg.norm(transverse, axis=1)[:, None]
    phase = np.linspace(0., tau*round(len(path)/10), len(path))[:, None]
    for i, dye in enumerate((f.gold, f.line, f.dye("Gold light", "fbb845", True))):
        theta = phase+tau*i/3
        offset = np.cos(theta)*transverse + np.sin(theta)*(0, -1, 0)
        f.yarn(col, "Twisted cord", dye, path+radius*.48*offset, radius*.62)


def _shoe(f, col, fabric):
    """Tapered legs, rounded cross section, continuous arch and clear opening."""
    step = np.linspace(0, 1, 64, endpoint=False)
    legs = np.column_stack((140+58*(.5-.5*np.cos(step*pi)), 78+step*375))
    half = np.column_stack((69+step*12, np.zeros_like(step)))
    theta = np.linspace(pi, 0., 104)
    top = np.stack((np.cos(theta), np.sin(theta)), axis=1)
    inner = np.concatenate(((legs-half)*(-1, 1), top*117+(0, 453), (legs-half)[::-1]))
    outer = np.concatenate(((legs+half)*(-1, 1), top*279+(0, 453), (legs+half)[::-1]))
    rings = []
    unit = (outer-inner)/np.linalg.norm(outer-inner, axis=1)[:, None]
    for a, b, d in zip(inner, outer, unit):
        profile = rectangle(np.linalg.norm(b-a), 99, 15, 8)
        rings.append(front((a+b)/2+profile[:, 0, None]*d, -profile[:, 1]))
    f.grid(col, "Horseshoe", f.dye("Forest", fabric), rings, .047)
    for contour in (inner+unit*10, outer-unit*10):
        _cord(f, col, front(contour, -49.5), 5.9)
        f.hem(col, "Reverse", f.line, front(contour, 49.5), 21, 1.85, (0, 1, 0), False)
    f.hem(col, "Couching", f.gold, front(outer-unit*18, -49.5), 13, 1.13, closed=False)


def _ellipse(x, z, w, h):
    a = np.linspace(0., tau, 96, endpoint=False)
    return np.stack((x+w*np.cos(a)/2, z+h*np.sin(a)/2), axis=1)


def _horse(f, col, fabric):
    """Raised galloping horse crest. The silk profile is drawn in local XZ."""
    from trackside_fabric import satin
    body = f.dye("Medallion", fabric)
    gold = f.dye("Champagne", "f3b85a", True)
    rings = []
    for y, pad in ((-41, 6), (-44, 1), (-50, 0), (-65, 0), (-72, 2), (-76, 6)):
        rings.append(front(_ellipse(0, 650, 190-pad*2, 132-pad*2), y))
    f.grid(col, "Badge", body, rings, .032)
    _cord(f, col, front(_ellipse(0, 650, 179, 121), -76), 5.65, True)
    # Body, neck and muzzle form one stitched silhouette, with separate
    # angled fill for the leg muscles. Strokes are embroidered over it.
    shape = [
        (-50, 31), (-52, 39), (-48, 36), (-45, 33), (-44, 40), (-41, 33),
        (-29, 28), (-18, 20), (-9, 13), (-2, 12), (10, 12), (22, 16),
        (32, 16), (39, 12), (42, 5), (40, -3), (33, -11), (25, -13),
        (10, -11), (1, -14), (-8, -16), (-19, -16), (-26, -12),
        (-29, -6), (-28, 1), (-26, 7), (-30, 14), (-34, 18), (-38, 15),
        (-44, 14), (-48, 10), (-53, 9), (-57, 12), (-55, 17), (-51, 22)]
    limbs = [
        [(-26,-7), (-21,-3), (-13,-10), (-18,-15), (-34,-18), (-48,-29),
         (-50,-34), (-58,-35), (-55,-30), (-51,-29), (-37,-14), (-28,-10)],
        [(-20,-8), (-14,-13), (-30,-19), (-22,-28), (-17,-29), (-14,-34),
         (-20,-35), (-26,-29), (-35,-19), (-35,-15)],
        [(20, 5), (29,10), (38,7), (37,-3), (31,-11), (26,-13), (30,-22),
         (13,-32), (10,-38), (2,-39), (4,-34), (9,-32), (21,-22), (15,-14), (15,-4)],
        [(29, 2), (39,5), (36,-9), (45,-18), (45,-22), (37,-33), (37,-37),
         (29,-38), (31,-33), (34,-31), (41,-21), (28,-16), (25,-9)]]
    for i, outline in enumerate([shape]+limbs):
        threads = satin([np.array(outline)], .85, 2.5, .67 if i%2 else 1.14, f.rng)
        f.threads(col, "Horse", gold if i != 2 else f.gold, threads+(0, -77-i*.5, 650), .594)
    for i in range(7):
        x, h = -43+i*4, 33-i*2.5
        f.yarn(col, "Mane", f.gold, front([(x,h-3), (x+6,h+2), (x+13,h+3),
               (x+18,h+5)], -79)+(0, 0, 650), (2.5, 2, 1.32, .1))
    for i in range(4):
        tip = np.array([(37,8), (44,13), (52,12), (61,5), (69,5-i*2)], float)
        tip[:, 1] += 1.8-i*2
        f.yarn(col, "Tail", gold, front(tip, -79)+(0, 0, 650), (1.2, 2, 2, 1.4, .1))
    # The approved crest shares its dark green felt with the horse's eye.
    eye = body if fabric.lower() == _CREST_GROUND else f.dye("Crest eye", _CREST_GROUND)
    f.bead(col, "Eye", eye, (-46, -80.5, 674), (1.57, 1.3, 1.75))


def _finish_name(f, col, race):
    """Use the centre line of the left pillar so the type follows its lean."""
    font = f.dye("Gold type", "f9b950", True)
    n = len(race)
    if not n:
        raise ValueError("The race name cannot be empty")
    spacing = min(126, 390/n)
    em = min(105, spacing*.85)
    for i, char in enumerate(race):
        z = 383+(n*.5-.5-i)*spacing
        x = -(140+58*(.5-.5*cos(pi*(z-78)/375))) if z < 453 else -192+(z-503)*.29
        h = em
        w = min(100, em*1.02)
        if char in _SMALL:
            x += .13*w
            z += .09*h
            w *= .68
            h *= .68
        if char == "ー":
            # Rotate the horizontal stroke after satin filling. Fitting its
            # shallow outline to a full square would turn it into a block.
            w, h = em*.88, em*.16
        elif char in "（）()":
            w, h = em*.29, em*.90
            z += em*(-.12 if char in "（(" else .12)

        def lean(points):
            if char in "ー（）()":
                points[..., 0], points[..., 2] = x+points[..., 2]-z, z+x-points[..., 0]
            t = min(.13, max(0., (390-z)*.0012))
            points[..., 0] -= (points[..., 2]-z)*t
            return points
        f.satin_label(col, font, char, (x, -49.5, z), w, h, warp=lean,
                      font="yumindb.ttf", pitch=1.32, loft=5.2)
        contours = f.shapes[("yumindb.ttf", char)]
        xy = np.vstack(contours)
        origin = (xy.max(axis=0)+xy.min(axis=0))*.5
        for ring in contours:
            border = (ring-origin)*(w, h)/np.ptp(xy, axis=0)
            f.yarn(col, "Outline", font, lean(front(border, -51)+(x, 0, z)), 1.35, True)


def _flourish(f, col):
    """Japanese fan, two gilt chrysanthemums and rising gold winds."""
    for a, b, z, h in ((121, 257, 452, 65), (86, 222, 237, 44)):
        t = np.linspace(0., 1., 44)
        for i in range(3):
            path = np.stack((a+(b-a)*t, -51+t*0,
                             z+h*(.3+t-.3*np.cos(t*1.35*pi))-i*14), axis=1)
            f.yarn(col, "Breeze", f.gold, path, 1.25+.8*np.sin(t*pi))
    _fan(f, col, (152, -50, 316), 1.013, 1.688, 101)
    for x, z in ((222, 462), (178, 223)):
        _daisy(f, col, (x, -53, z), f.ivory, 21, 9)


def _pennants(f, col, sign):
    """A catenary-like cord carries five stuffed triangular pennants."""
    def cord(t):
        return (sign*(666-440*t), 83, 251-185*t*(1-t))
    f.rod(col, "Standard", f.mint, (666*sign, 83, 0), (666*sign, 83, 255), 11, .041)
    f.bead(col, "Topknot", f.ivory, (666*sign, 83, 261), (16, 16, 17), fuzz=.042)
    f.yarn(col, "Line", f.ivory, [cord(s) for s in np.linspace(0., 1., 64)], 3)
    for i in range(5):
        u = (i+.84)/5.7
        anchor = np.array(cord(u))
        slope = sign*(1-2*u)*185./440
        vertices = np.array([(-29, -29*slope), (29, 29*slope), (slope*56, -57)])[::-1]
        path = np.concatenate([np.linspace(.93*a+.07*b, .93*b+.07*a, 6)
                               for a, b in zip(vertices, np.roll(vertices, -1, axis=0))])
        dye = f.navy if i%2 == 0 else f.ivory
        rings = []
        for y, scale in ((7, .88), (5, .98), (0, 1.), (-5, .98), (-7, .88)):
            rings.append(front((path+(0, 19))*scale-(0, 19), y)+anchor)
        f.grid(col, "Pennant", dye, rings, .043)
        f.hem(col, "Edge", f.line, front((path+(0, 19))*.73-(0, 19), -7)+anchor,
              11, 1.05)


def _finish_stage(f, sign):
    turf = _turf(f, 1470, 1010, 84, radius=207, y=-207, double=True)
    f.panel(turf, "Goal stripe", f.ivory, (0, -392, -.4), (36, 637, 6), 4, 2,
            .037, 'XY')
    base = group(f.root, "Post")
    f.panel(base, "Plinth", f.ivory, (0, 0, 42), (338, 155, 84), 14, 13, .032)
    f.hem(base, "Binding", f.line, front(rectangle(320, 69, 8), -77.5)+(0, 0, 42),
          21, 1.37)
    f.panel(base, "Finish mirror", f.ivory, (0, -99, 285), (70, 46, 570), 13, 10)
    f.panel(base, "Header", f.ivory, (0, -53, 567), (68, 129, 21), 9, 6, .034)
    f.panel(base, "Inset", f.dye("Celadon", "85a776"), (0, -122, 266),
            (29, 9, 532), 5, 3)
    f.hem(base, "Inset seam", f.line, front(rectangle(60, 550, 9), -121)+(0, 0, 285),
          15, 1.1)
    for side in (-1, 1):
        f.hem(base, "Mirror seam", f.thread, [(side*10, -127, 15), (side*10, -127, 526)],
              14, 1.25, closed=False)
    flags = group(f.root, "Bunting")
    rail = group(f.root, "Rail")
    for side in (-1, 1):
        _pennants(f, flags, side)
        y = -172
        x = side*694
        f.rod(rail, "Rail", f.ivory, (side*58, y, 85), (x+side*11, y, 85), 16, .045, 10)
        f.rod(rail, "Return", f.ivory, (x, y, 85), (x, -25, 85), 16, .044, 11)
        for dx, dy in ((225, y), (626, y), (694, -37)):
            f.rod(rail, "Leg", f.mint, (side*dx, dy, 0), (side*dx, dy, 83), 14, .039, 5)
    plant = group(f.root, "Flowers")
    _hedge(f, 1335, 190, 151, 91)
    for side in (-1, 1):
        y = -19
        f.bead(plant, "Leaf bed", f.dye("Leaf bed", "2a400e"), (side*381, y+8, 33),
               (132, 53, 33), fuzz=.03)
        for row, (start, stop, count, h) in enumerate(((315, 453, 4, 105), (281, 485, 6, 78),
                                                      (268, 498, 6, 43))):
            for i, dx in enumerate(np.linspace(start, stop, count)):
                _bouquet(f, plant, side*dx, y+48-row*37, h+f.rng.uniform(-7, 7),
                         24+f.rng.random()*4, (row+i)%2 == 0)
    venue = group(f.root, "Venue")
    for x in (373, 494):
        f.rod(venue, "Stake", f.mint, (x, 25, 0), (x, 25, 197), 12, .03)
    f.panel(venue, "Venue patch", f.green, (431, 25, 231), (246, 47, 115), 37, 13, .04)
    _cord(f, venue, front(rectangle(235, 104, 32), 3)+(431, 0, 231), 6.1, True)
    f.satin_label(venue, f.thread, sign, (431, 1.5, 231), 157, 70, font="yumindb.ttf",
                  pitch=1.23, loft=4.3)


def build_finish_post():
    return make_finish_post(race="桜花賞", venue="阪神")


def make_finish_post(*, race, venue, colours=None):
    """Finish marker with individually replaceable crest, title and venue."""
    # Only the venue patch uses Pine here. Keep the bunting's Navy unchanged.
    dyes = {} if colours is None else {"Pine": colours["venue"][1:]}
    arch = "16391d" if colours is None else colours["race"][1:]
    badge = dyes.get("Pine", _CREST_GROUND)
    f = _kit("FinishPost", .01, 202613, dyes=dyes)
    f.gold = f.dye("Antique", "db8c17", True)
    f.line = f.dye("Gilt shadow", "a56412", True)
    f.mint = f.dye("Reeds", "6c9363")
    _finish_stage(f, venue)
    _shoe(f, group(f.root, "Shoe"), arch)
    _finish_name(f, group(f.root, "Title"), race)
    _flourish(f, group(f.root, "Fan"))
    _horse(f, group(f.root, "Crest"), badge)
    return f.root
