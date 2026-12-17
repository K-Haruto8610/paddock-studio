"""Resolve and verify race-specific collections without importing any modelling code."""
from pathlib import Path

import asset_catalog as catalog
from race_setup import load_race
from racecourse_views import STUDIES

NUMBERS = ("11", "12", "13", "16", "22")
KEYS = {n: STUDIES[n][0] + "@v1" for n in NUMBERS}


def resolve(base, race_id):
    race = load_race(race_id)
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
    for key in KEYS.values():
        item = catalog.check_asset(folder, key)
        if (item.get("race_digest") != digest or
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
