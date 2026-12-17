"""A more open boa pile on the same six panels and embroidered sakura."""
from cherry_blossom_v4 import scatter_v5
from cherry_v3 import profile_a, profile_b, profile_c
from cherry_v4 import Pile, make_tree


# Fewer, slightly wider arcs with fine, longer tips above the curl.
# The short pile underneath keeps the cloth covered at the seams.
BOA_V5 = Pile(
    pitch=.204, radius=(.036, .061), turns=(.47, .94), loft=(.095, .150),
    spread=.020, flyaway=.036,
    layers=(("Curl", 34, 11, .0045, .00260),
            ("Down", 21, 8, .0096, .00133),
            ("Base", 15, 6, .010, .0024)),
    nap=2930., transmission=.57,
)


def build_cherry():
    return make_tree(*profile_a(), BOA_V5, scatter_v5, None)


def build_cherry_b():
    return make_tree(*profile_b(), BOA_V5, scatter_v5, None)


def build_cherry_c():
    return make_tree(*profile_c(), BOA_V5, scatter_v5, None)
