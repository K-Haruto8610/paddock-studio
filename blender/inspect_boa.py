"""Compare the saved v5 and v6 sakura at the cloth, fibre roots and appliqués."""
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_asset import catalog, verify_link


def points(items, attribute):
    data = np.empty((len(items), 3), dtype=np.float32)
    items.foreach_get(attribute, data.ravel())
    return data


def snapshot(name, version):
    key = f"{name}@{version}"
    info = catalog.check_asset(catalog.LIBRARY, key)
    col = verify_link(catalog.LIBRARY / name / version, info)
    fixed, petals, total = {}, {}, 0
    for i in range(6):
        panel = f"Cherry.Panel{i}"
        fixed[panel] = points(col.objects[panel].data.vertices, "co")
        for layer in ("Curl", "Down", "Base", "Nap"):
            part = f"{panel}.{layer}"
            hair = col.objects[part].data
            offsets = np.empty(len(hair.curves) + 1, dtype=np.int32)
            hair.curve_offset_data.foreach_get("value", offsets)
            fixed[part] = points(hair.position_data, "vector")[offsets[:-1]]
            total += len(hair.curves)
    for obj in col.objects:
        if obj.get("blossom_petal") or obj.get("petal"):
            vertices = points(obj.data.vertices, "co")
            fixed[obj.name] = vertices[:, [0, 2]]
            petals[obj.name] = vertices[:, 1]
    if len(petals) != 7 or col.instance_offset.length != 0:
        raise ValueError(f"{key}: unexpected petal count or collection origin")
    for part in fixed:
        if not col.objects[part].matrix_world.is_identity:
            raise ValueError(f"{key}: expected common model coordinates for {part}")
    return fixed, petals, total


def compare(name):
    previous, before, count = snapshot(name, "v5")
    current, after, total = snapshot(name, "v6")
    if previous.keys() != current.keys() or count != total:
        raise ValueError(f"{name}: pieces or fibre counts changed")
    for part, values in previous.items():
        if not np.array_equal(values, current[part]):
            raise ValueError(f"{name}: changed panel, roots or frontal outline on {part}")
    for part, depth in before.items():
        if np.array_equal(depth, after[part]):
            raise ValueError(f"{name}: no change in depth on {part}")
    print(name, total, "unchanged roots, 7 petals shaped in depth", flush=True)


if __name__ == "__main__":
    for variant in ("cherry", "cherry_b", "cherry_c"):
        compare(variant)
