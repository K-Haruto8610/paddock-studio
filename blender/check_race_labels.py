"""Exercise race-dependent embroidery and scoreboard lenses without changing any assets."""
import json
from itertools import product
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build_asset
import grandstands
import trackside
from check_trackside import demand


def signs(races):
    for race in races:
        build_asset.reset()
        title = race["name"]
        # Exercise the actual type setters without regenerating the hedge, flags or base.
        post = trackside._kit("Post", .01, 202613)
        trackside._finish_name(post, trackside.group(post.root, "Title"), title)
        build_asset.describe(post.root)
        letters = [obj["text"] for obj in post.root.all_objects if "text" in obj]
        demand("".join(letters) == title, f"Wrong finish sign {title}")
        cloth = trackside._kit("Banners", .0032, 202622)
        trackside._flag(cloth, trackside.group(cloth.root, "Race"), 306, 205, cloth.navy, title, 1)
        build_asset.describe(cloth.root)
        label, = [obj for obj in cloth.root.all_objects if "text" in obj]
        lines = label.get("lines", label["text"]).splitlines()
        demand(label["text"] == title and "".join(lines) == title, f"Wrong banner {title}")
        print("TITLE", title, " / ".join(lines), flush=True)


def board(races):
    build_asset.reset()
    looks = json.loads((HERE / "weather_data" / "looks.json").read_bytes())
    layout = {(race["surface"], race["distance"]) for race in races}
    weather = [look["label"] for look in looks.values()]
    going = ["良", "稍重", "重", "不良"]
    # Test both rows individually, including every weather/going combination.
    top = [f"{s} {d}m" for s, d in sorted(layout)]
    bottom = [f"{w}  {g}" for w, g in product(weather, going)]
    kit = grandstands.Kit("LED", 1.)
    for i, text in enumerate(top + bottom):
        grp = kit.group("Row." + str(i))
        grandstands._led_row(kit, str(i), 0., 0., 0., text, .06225)
        lit, off = grp.objects
        demand(lit.active_material != off.active_material, f"No contrast on {text}")
        demand(len(lit.data.vertices) + len(off.data.vertices) == 63*15*17, f"Missing bulbs on {text}")
    build_asset.describe(kit.finish())
    print("LED", len(top), "course/distance rows,", len(bottom), "weather/going rows", flush=True)


if __name__ == "__main__":
    races = json.loads((HERE.parent / "data" / "g1_races.json").read_bytes())["races"]
    demand(bool(races), "No races")
    board(races)
    signs(races)
    print("VERIFIED", len(races), "race titles")
