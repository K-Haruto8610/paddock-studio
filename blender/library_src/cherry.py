"""Three cherry trees at full blossom. Origin at the foot, Z up, front seen from -Y."""
from math import tau

import numpy as np

from flora import _closed_shell, _fleece, _trunk, _wrapped_stem
from wool import _collection, _felt


def _mass(col, wool, rng, name, centre, radii, tip, slope, phase):
    """Softly draw each shoulder up to the crown, with the hem hanging out."""
    a = np.arange(144)[None, :] * tau / 144
    b = np.linspace(-tau / 4, tau / 4, 81)[:, None]
    t = np.sin(b)
    r = np.cos(b)
    r = r * (1 + .021 * r * np.sin(4*a + b + phase) + .014 * r * np.cos(5*a - phase))
    x = r * np.cos(a)
    y = r * np.sin(a)
    # A sheared section gives the lobes a slant without rotating the tree.
    shell = np.stack((x + tip*t, y + .078*t, t + slope*x + .05*y), -1)
    xyz = centre + shell * radii
    # The underside is pressed up locally where the branches leave the stock.
    dx = (xyz[..., 0]**2 - .19) / .18
    dz = (xyz[..., 2] - 1.6) / .47
    xyz[..., 2] += .15 * np.exp(-dx**2 - dz**2)
    mesh = _closed_shell(col, 'Cherry.' + name, xyz, wool)
    _fleece(col, mesh, wool, rng, .145)


def _tree(seed, masses, left, right):
    """The stock is shared in style, not reflected or rotated between shapes."""
    col = _collection('Cherry')
    rng = np.random.default_rng(seed)
    bark = _trunk(col, rng, .30, .82, 2.66, 2.10)
    for label, direction, (base, reach, rise) in (('Left', -1, left), ('Right', 1, right)):
        _wrapped_stem(col, bark, rng, 'Cherry.' + label + 'Branch',
                      (.368*direction, 0, base), (reach*direction, -.07, base + rise),
                      .116, .091, base + .52)
    # app/raceSeason.ts blossom #f5bccd, sRGB converted to linear RGB.
    wool = _felt('Cherry.Blossom', (.9131, .5029, .6105))
    for shape in masses:
        _mass(col, wool, rng, *shape)
    return col


def build_cherry():
    """A: a low peak on the left and a drooping right skirt."""
    return _tree(1801, (
        ('Crown', (-.08, .13, 2.90), (1.056, 1.032, .884), -.17, -.04, 3.0),
        ('Left', (-.758, -.045, 2.30), (.790, .903, .613), .27, .20, 1.6),
        ('Right', (.996, -.175, 2.065), (.870, .971, .705), -.16, -.29, 5.4),
    ), (1.415, 1.24, .785), (1.205, 1.19, .756))


def build_cherry_b():
    """B: a high rolled right shoulder, balanced by a long level left hem."""
    return _tree(1802, (
        ('Crown', (.208, -.12, 2.982), (1.114, .94, .987), .16, .09, 2.4),
        ('Left', (-.921, .120, 2.284), (1.019, 1.105, .546), .10, .02, 5.2),
        ('Right', (.82, .086, 2.518), (.777, .987, .916), -.28, .13, 2.8),
    ), (1.435, 1.28, .74), (1.265, 1.25, .84))


def build_cherry_c():
    """C: one broad arch sweeping left, with two shorter steps on the right."""
    return _tree(1803, (
        ('Arch', (-.612, .08, 2.777), (1.225, 1.185, 1.132), .135, .020, 1.1),
        ('Shoulder', (.401, -.223, 2.880), (.790, .959, .661), -.06, .08, 4.8),
        ('Hem', (.930, .06, 2.05), (.755, .958, .571), -.13, -.10, 2.5),
    ), (1.275, 1.19, .86), (1.210, 1.21, .69))
