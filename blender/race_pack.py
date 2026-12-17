"""Resolve and verify race-specific collections without importing any modelling code."""
import json
from pathlib import Path
import re

import asset_catalog as catalog
from race_setup import load_race
from racecourse_views import STUDIES

NUMBERS = ("11", "12", "13", "16", "22")
KEYS = {n: STUDIES[n][0] + "@v1" for n in NUMBERS}
TINTABLE = {KEYS[n].split("@")[0]: KEYS[n] for n in ("13", "22")}


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate colour setting: {key}")
        result[key] = value
    return result


def read_colours(path, race_id):
    """A selected file must explicitly cover this race. Never silently drop a typo."""
    rows = json.loads(Path(path).read_bytes(), object_pairs_hook=_unique)
    if not isinstance(rows, dict) or race_id not in rows:
        raise ValueError(f"{path}: missing colours for {race_id}")
    for number, row in rows.items():
        if not re.fullmatch(r"[0-9]{16}", number) or not isinstance(row, dict) or not row:
            raise ValueError(f"{number}: expected a race ID and one or both signs")
        for name, palette in row.items():
            if name not in TINTABLE or not isinstance(palette, dict) or set(palette) != {"race", "venue"}:
                raise ValueError(f"{number} {name}: use finish_post or banners with race and venue")
            for part, colour in palette.items():
                if not isinstance(colour, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", colour):
                    raise ValueError(f"{number} {name}.{part}: expected #RRGGBB")
                palette[part] = colour.upper()
    return {TINTABLE[name]: palette for name, palette in rows[race_id].items()}


def colour_versions(folder, binding, path):
    """Keep a separate identity per dyed sign. The original five releases stay intact."""
    if path is None:
        return {}
    palettes = read_colours(path, binding["race"]["race_id"])
    versions = {}
    for key, palette in palettes.items():
        version = {**binding, "colours": {key: palette}, "colour_recipe": 1}
        versions[key] = (folder.parent / catalog.approval_id(version), version)
    return versions


def resolve(base, race_id):
    return resolve_saved(base, load_race(race_id))


def resolve_saved(base, race):
    """Resolve approved instances against the checked card captured for this shoot."""
    race_id = race["race_id"]
    releases = catalog.ready(catalog.LIBRARY, list(KEYS.values()))
    # Capture provenance in race.json. A refresh timestamp alone (including
    # a refresh of a different race) must not invalidate unchanged models.
    binding = {
        "recipe": 1,
        "race": {k: v for k, v in race.items() if k != "sources"},
        "templates": {k: catalog.approval_id(v) for k, v in releases.items()},
    }
    digest = catalog.approval_id(binding)
    return Path(base).resolve() / race_id / digest, binding, race["sources"]


def verify(folder, binding, required=()):
    digest = catalog.approval_id(binding)
    manifest = catalog.read(folder / "race.json")
    if manifest["binding"] != binding or manifest["digest"] != digest:
        raise ValueError(f"{folder}: race data or template changed")
    approved, held = catalog.decisions(folder)
    keys = binding.get("colours", KEYS.values())
    if set(manifest["assets"]) != set(keys):
        raise ValueError(f"{folder}: unexpected list of race props")
    for key in keys:
        item = catalog.check_asset(folder, key)
        if (item.get("race_digest") != digest or
                item.get("colours") != binding.get("colours", {}).get(key) or
                catalog.approval_id(item) != manifest["assets"][key]):
            raise ValueError(f"{key}: different race or changed asset")
        if key in held:
            raise ValueError(f"{key}: on hold")
        if key in required:
            catalog.check_approval(item, approved)
    return manifest


def display(race):
    return (f"{race['surface']} {race['metres']}m / "
            f"{race['weather'] or '未定'}  {race['going'] or '未定'}")
