"""Project saved crowns with no materials, hair, shadows or camera.

blender -b --factory-startup --python-exit-code 1 -P blender/inspect_crowns.py -- --out outputs/crowns
"""
import argparse
import base64
import json
import struct
import sys
import zlib
from pathlib import Path

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from asset_library import catalog
from build_asset import TEXTILE_VERSIONS, verify_link

SPECIES = {"cherry": "桜", "ginkgo": "イチョウ", "maple": "モミジ"}
SIZE = 1536


def textile_checks(col, key, meshes):
    """Check the actual stored applique pieces and both straight side limbs."""
    objects = [o for o in col.all_objects if o.type == 'MESH']
    cherry = key.startswith("cherry")
    petals = [o for o in objects if o.get("petal")]
    if cherry:
        blossom = [o for o in objects if o.get("blossom_petal")]
        if len(blossom) != 5 or col["blossoms"] != 1 or set(blossom) & set(petals):
            raise ValueError(f"{key}: expected a separate five-petal blossom")
        if len(petals) not in (2, 3) or len(petals) != col["petals"]:
            raise ValueError(f"{key}: expected 2 or 3 felt petals")
        print(key, "blossom petals:", len(blossom), "individual petals:", len(petals))
    elif not any(o.name.endswith(".Fans") and o.get("crown_group") for o in objects):
        raise ValueError(f"{key}: missing felt leaves")
    cores = [o for o in objects if o.get("crown_group") and o.get("crown_core")]
    if len(cores) != (6 if cherry else 1):
        raise ValueError(f"{key}: missing crown support")
    deps = bpy.context.evaluated_depsgraph_get()
    shells = [BVHTree.FromObject(o, deps) for o in cores]
    width = np.ptp(np.vstack([p[:, :2] for p, _ in meshes]), axis=0).max()
    limbs = [o for o in objects if ".Limb." in o.name]
    if len(limbs) != 2 or any(not o.matrix_world.is_identity for o in limbs + cores):
        raise ValueError(f"{key}: expected two limbs and shared model coordinates")
    for limb in limbs:
        # Count the whole centre line up to the cloth, even its part in the trunk.
        base = limb.data.vertices[0].co
        delta = limb.data.vertices[-1].co - base
        hits = [shell.ray_cast(base, delta) for shell in shells]
        covered = [d for shell, (_, n, _, d) in zip(shells, hits)
                   if d is not None and d < delta.length and n.dot(delta) < 0
                   and shell.ray_cast(base + delta.normalized() * (d + 1e-5),
                                      delta, delta.length - d)[0] is None]
        if not covered or min(covered) > .15 * width:
            raise ValueError(f"{key}: {limb.name} not embedded within {width*.15:.4f} m")
        print(limb.name, f"{min(covered):.4f} m / {width:.4f} m")


def crown(library, species, suffix, version):
    key = species + suffix + "@" + version
    info = catalog.check_asset(library, key)
    col = verify_link(library.joinpath(*catalog.split_key(key)), info)
    meshes, parts = [], {}
    for obj in col.all_objects:
        if obj.type != "MESH":
            continue
        name = obj.name.split(".")
        if name[-1] == "Stem" and (species != "maple" or name[1] == "Shelf1"):
            if (obj.matrix_world @ obj.data.vertices[0].co).length > 1e-6:
                raise ValueError(f"{key}: expected common root centre at origin")
        if version != "v1":
            if not obj.get("crown_group"):
                continue
            label = obj["crown_group"]
        elif species == "maple" and name[1].startswith("Shelf") and name[-1] in {
                "Carmine", "Vermilion", "Persimmon", "Orange", "Amber"}:
            label = name[1]  # combine all the dye batches on this shelf
        elif species == "cherry" and name[-1] in {"Crown", "Arch", "Shoulder", "Hem", "Left", "Right"}:
            label = name[-1]
        elif species == "ginkgo" and name[-1] == "Crown":
            label = "Crown"
        else:
            continue
        data = obj.data
        data.calc_loop_triangles()
        points = np.empty((len(data.vertices), 3), np.float32)
        faces = np.empty((len(data.loop_triangles), 3), np.int32)
        data.vertices.foreach_get("co", points.ravel())
        data.loop_triangles.foreach_get("vertices", faces.ravel())
        mat = np.array(obj.matrix_world, dtype=float)
        points = points @ mat[:3, :3].T + mat[:3, 3]
        meshes.append((points, faces))
        if version != "v1" and species == "cherry":
            if obj.get("crown_core"):
                parts[obj.name] = [points.min(axis=0), points.max(axis=0)]
        else:
            parts.setdefault(label, []).extend([points.min(axis=0), points.max(axis=0)])
    if species == "ginkgo":  # original pads under a single lofted shell
        centres = np.array(col["pad_centres"])
    else:
        centres = np.array([(np.min(p, axis=0) + np.max(p, axis=0)) / 2
                            for _, p in sorted(parts.items())])
    groups = 4 if species == "ginkgo" and version == "v1" else 3
    if species == "cherry" and version != "v1":
        groups = 6
    if len(meshes) == 0 or centres.shape != (groups, 3):
        raise ValueError(f"{key}: missing shell or unrecognised crown groups")
    if version != "v1":
        textile_checks(col, key, meshes)
    return key, info["model.blend"], meshes, centres


def fill(mask, triangles):
    """Union of projected faces. Scan each triangle at pixel centres. Half-open
    intervals include shared edges once, including at horizontal boundaries."""
    order = triangles[:, :, 1].argsort(axis=1)
    a, b, c = np.take_along_axis(triangles, order[..., None], axis=1).transpose(1, 0, 2)
    start, stop = np.ceil(a[:, 1]).astype(int), np.ceil(c[:, 1]).astype(int)
    count = stop - start
    rows = np.arange(count.sum()) + np.repeat(start - np.cumsum(count) + count, count)
    idx = np.repeat(np.arange(len(a)), count)
    a, b, c = a[idx], b[idx], c[idx]

    def cross(p, q):
        return p[:, 0] + (q[:, 0] - p[:, 0]) * (rows - p[:, 1]) / (q[:, 1] - p[:, 1])

    left = cross(a, c)
    right = cross(b, np.where((rows < b[:, 1])[:, None], a, c))
    np.add.at(mask, (rows, np.ceil(np.minimum(left, right)).astype(int)), 1)
    np.add.at(mask, (rows, np.ceil(np.maximum(left, right)).astype(int)), -1)


def project(meshes, axis, scale, mid):
    """The front looks along +Y, the side along -X. Root is at horizontal zero."""
    diff = np.zeros((SIZE, SIZE + 1), np.int32)
    for points, faces in meshes:
        uv = (points[:, [axis, 2]] - [0, mid]) * [scale, -scale] + (SIZE - 1) / 2
        for start in range(0, len(faces), 8192):
            fill(diff, uv[faces[start:start+8192]])
    np.cumsum(diff, axis=1, out=diff)
    if diff.min() < 0 or diff[:, -1].any() or not diff.any():
        raise ValueError("invalid projection")
    return diff[:, :-1] > 0


def axis_foot(meshes, axis):
    """A half-crown minimum can also lie on an edge crossing the root axis."""
    lowest = np.inf
    for points, faces in meshes:
        x, z = points[:, axis], points[:, 2]
        for i in range(3):
            a, b = faces[:, i], faces[:, (i+1) % 3]
            cross = (x[a] < 0) != (x[b] < 0)
            if cross.any():
                a, b = a[cross], b[cross]
                lowest = min(lowest, (z[a] - x[a]*(z[b]-z[a])/(x[b]-x[a])).min())
    return lowest


def measure(points, mask, scale, mid, cut):
    """Extrema use mesh vertices, with the midpoint for ties. Only the union
    centroid and the plotted outline are raster estimates."""
    x, z = points.T
    width, height = np.ptp(x), np.ptp(z)
    left, right = -x.min(), x.max()

    def middle(a):
        return (a.min() + a.max()) / 2

    peak = middle(x[z == z.max()])
    edge = [middle(z[x == v]) for v in (-left, right)]
    hem = [min(cut, z[x <= 0].min()), min(cut, z[x >= 0].min())]
    grid = (np.arange(SIZE) - (SIZE - 1) / 2) / scale
    cx = np.average(grid, weights=mask.sum(axis=0))
    cz = mid - np.average(grid, weights=mask.sum(axis=1))
    return dict(width_m=width, height_m=height, left_m=left, right_m=right,
                edge_z_m=edge, hem_z_m=hem, centre_m=[cx, cz], peak_m=[peak, z.max()],
                centre_offset=cx/width, peak_offset=peak/width,
                peak_from_box=(peak - middle(x))/width, overhang=(right-left)/width,
                edge_delta=(edge[1]-edge[0])/height, hem_delta=(hem[1]-hem[0])/height)


def bitmap(mask, colour="275C5A"):
    """1-bit transparent PNG, embedded for offline viewing in a single file."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    raw = np.pad(np.packbits(mask, axis=1), ((0, 0), (1, 0))).tobytes()
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", SIZE, SIZE, 1, 3, 0, 0, 0))
           + chunk(b"PLTE", bytes.fromhex("FFFFFF " + colour)) + chunk(b"tRNS", bytes([0, 255]))
           + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))
    return base64.b64encode(png).decode("ascii")


def figure(mask, centres, values, scale, mid):
    def pos(x, z):
        return f"translate({SIZE/2+x*scale:.1f} {SIZE/2+(mid-z)*scale:.1f})"

    # Trace the reflected rim, retaining gaps between tiers and between leaves.
    mirror = mask[:, ::-1]
    edge = np.zeros_like(mask)
    for axis in (0, 1):
        edge |= mirror ^ np.roll(mirror, 1, axis)
    # Disjoint shelves can have jumps in the bottom edge. Mark the lowest
    # projected sample per occupied column without bridging the empty air.
    hem = np.zeros_like(mask)
    xs = np.flatnonzero(mask.any(axis=0))
    hem[SIZE - 1 - mask[::-1].argmax(axis=0)[xs], xs] = True

    def stroke(bits, colour):
        for axis in (0, 1):
            bits = np.logical_or.reduce([np.roll(bits, d, axis) for d in range(-3, 4)])
        return f'<image width="{SIZE}" height="{SIZE}" href="data:image/png;base64,{bitmap(bits, colour)}"/>'

    # Separate badges from one another and from the centroid in the side view.
    taken = [np.array(values["centre_m"])]
    angles = np.arange(8) * np.pi / 4
    directions = np.column_stack([np.cos(angles), np.sin(angles)])
    offsets = np.vstack([np.zeros(2), directions * 85, directions * 165]) / scale
    labels = []
    for i, point in enumerate(centres):
        place = next(p for p in point + offsets if all(np.linalg.norm(p-q)*scale > 78 for q in taken))
        taken.append(place)
        dx, dy = (point - place) * [scale, -scale]
        labels.append(f'<g transform="{pos(*place)}">'
                      f'<line x2="{dx:.1f}" y2="{dy:.1f}" stroke="white" stroke-width="4"/>'
                      f'<circle r="35" fill="white" stroke="#275c5a" stroke-width="2"/>'
                      f'<text y="21" text-anchor="middle" font-size="58">{i+1}</text></g>')
    return f"""<svg viewBox="0 0 {SIZE} {SIZE}">
<image width="{SIZE}" height="{SIZE}" href="data:image/png;base64,{bitmap(mask)}"/>
<g class="notes">{stroke(edge, "f5a745")}
<path d="M{SIZE/2} 0V{SIZE}" stroke="#b5c5c7" stroke-width="6" stroke-dasharray="15 10"/>
{stroke(hem, "df6151")}
{''.join(labels)}
<path transform="{pos(*values['peak_m'])}" d="M-25 -38H25L0 0Z" fill="#d94e39"/>
<circle transform="{pos(*values['centre_m'])}" r="17" fill="#54ddcb" stroke="#163231" stroke-width="6"/>
</g></svg>"""


def report(species, assets):
    # Equal scale and axis across all three variants and both projections.
    bounds = np.vstack([p for _, _, meshes, _ in assets for p, _ in meshes])
    mid = (bounds[:, 2].max() + bounds[:, 2].min()) / 2
    extent = max(2 * np.abs(bounds[:, :2]).max(), np.ptp(bounds[:, 2]))
    scale = SIZE / (1.14 * extent)
    results = {}
    blocks = [f"<h2>{SPECIES[species]}</h2>"]
    for axis, view in enumerate(("front", "side")):
        blocks.append(f'<h3>{("正面　−Y から", "側面　＋X から")[axis]}</h3><section>')
        for key, digest, meshes, centres in assets:
            mask = project(meshes, axis, scale, mid)
            points = np.vstack([p[:, [axis, 2]] for p, _ in meshes])
            values = measure(points, mask, scale, mid, axis_foot(meshes, axis))
            item = results.setdefault(key, dict(sha256=digest, centres_m=centres.tolist(), m_per_px=1/scale))
            item[view] = values
            text = figure(mask, centres[:, [axis, 2]], values, scale, mid)
            rows = "".join(f'<tr><td>{label}</td><td>{values[field]:+.2%}</td></tr>'
                           for label, field in (("重心", "centre_offset"), ("頂と幹軸", "peak_offset"),
                                                ("頂と枠中央", "peak_from_box"), ("張り出し差", "overhang"),
                                                ("端の高さ差", "edge_delta"), ("裾の高さ差", "hem_delta")))
            blocks.append(f'<article><b>{key}</b>{text}<table><caption>{values["width_m"]:.3f} × '
                          f'{values["height_m"]:.3f} m</caption>{rows}</table></article>')
        blocks.append("</section>")
    return results, "".join(blocks)


HEADER = """<!doctype html><html lang="ja"><meta charset="utf-8"><title>樹冠の正投影</title>
<style>
body{margin:2rem auto;background:#f6f4ef;color:#203937;font:16px/1.65 system-ui,sans-serif;width:94%;max-width:1170px}
h1,h2,h3{line-height:1.4}h2{border-top:1px solid #b8c6be;padding-top:1em;margin-top:1.5em}
section{display:grid;grid-template-columns:repeat(3,1fr);gap:1%}article{background:white;padding:3%;text-align:center}
svg{display:block;width:100%}table{width:95%;margin:auto;border-collapse:collapse;font-variant-numeric:tabular-nums}
td:first-child{text-align:left}td:last-child{text-align:right}td{border-top:1px solid #e3e8e6}
caption{padding-bottom:8px}#plain:checked~section .notes,#plain:checked~section table{display:none}
@media print{h2{break-before:page}section{break-inside:avoid}}
</style><h1>樹冠の正投影</h1><p>各樹種の左から A・B・C。木ごとの保存版を原寸で測り、同じ樹種は同縮尺で表示。
幹・枝・毛羽・縫い糸・影は除外。点線は幹軸、橙は反転した輪郭、赤線は下端、▼は頂、水色の点は面積重心。
番号は各型の両面で共通。桜は房、イチョウは結合前の塊、モミジは葉の棚を示す。</p>
<p>右向きと上向きを正とし、差は右から左を引く。上の4項目は幅、下の2項目は高さに対する比率。
重心は重なりを一度だけ数えた1536×1536の画素から近似。寸法と端点はメッシュの頂点と幹軸との交点から算出。</p>
<input type="checkbox" id="plain"><label for="plain">注釈を隠して単色の輪郭を並べる</label>
"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, default=catalog.LIBRARY)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--textiles", action="store_true", help="compare the current textile studies")
    parser.add_argument("--species", nargs="+", choices=SPECIES)
    args = parser.parse_args(sys.argv[sys.argv.index("--")+1:])
    data, pages = {}, [HEADER]
    versions = TEXTILE_VERSIONS if args.textiles else dict.fromkeys(SPECIES, "v1")
    for species in args.species or versions:
        if species not in versions:
            parser.error(f"no {species} in the textile study")
        assets = [crown(args.library.resolve(), species, suffix, versions[species]) for suffix in ("", "_b", "_c")]
        values, page = report(species, assets)
        data.update(values)
        pages.append(page)
        print("MEASURED", species, flush=True)
    args.out.mkdir(parents=True, exist_ok=False)
    (args.out / "crowns.html").write_text("\n".join(pages) + "</html>", encoding="utf-8")
    (args.out / "crowns.json").write_text(json.dumps(data, indent=2, allow_nan=False, default=float) + "\n", encoding="utf-8")
