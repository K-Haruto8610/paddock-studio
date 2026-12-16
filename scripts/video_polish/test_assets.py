"""Offline tests. No Blender, database or production approval edits."""
import json
import tempfile
import unittest
from pathlib import Path

import asset_catalog as catalog
import check_framing


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


class CatalogTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.folder = self.root / "rail" / "v1"
        self.folder.mkdir(parents=True)
        self.key = "rail@v1"
        self.manifest = self.folder / "asset.json"
        self.approvals = self.root / "approvals.json"
        self.item = dict(key=self.key, renderer=catalog.RENDERER, collection="PS." + self.key,
                         objects=1, dimensions_m=[8, 0.5, 1], pitch_m=8, materials=["Test"])
        for name in ("model.blend", "preview.jpg"):
            path = self.folder / name
            path.write_bytes(name.encode())
            self.item[name] = catalog.digest(path)
        write_json(self.manifest, self.item)
        self.decision = dict(digest=catalog.approval_id(self.item), date="2026-01-01", record="mock")
        write_json(self.approvals, {self.key: self.decision})

    def test_exact_release(self):
        write_json(self.manifest, dict(reversed(list(self.item.items()))))
        self.assertEqual(catalog.ready(self.root, [self.key]), {self.key: self.item})

    def test_candidate_is_not_ready(self):
        write_json(self.approvals, {})
        self.assertEqual(catalog.check_asset(self.root, self.key), self.item)
        with self.assertRaisesRegex(ValueError, "approval"):
            catalog.ready(self.root, [self.key])

    def test_hold_is_explicit_and_conflicts_are_rejected(self):
        write_json(self.root / "holds.json", {self.key: self.decision})
        with self.assertRaisesRegex(ValueError, "both"):
            catalog.ready(self.root, [self.key])
        write_json(self.approvals, {})
        with self.assertRaisesRegex(ValueError, "on hold"):
            catalog.ready(self.root, [self.key])

    def test_weather_binding(self):
        root = self.root / "weather_data"
        (root / "inspection").mkdir(parents=True)
        write_json(root / "looks.json", {"clear": {"wet": 0}})
        for path in (root / "inspection/clear.jpg", root / "rain.f32", root / "snow.f32",
                     root.parent / "course_weather.py"):
            path.write_bytes(b"test")
        item = catalog.weather_item(root)
        record = dict(self.decision, digest=catalog.approval_id(item))
        write_json(root / "approval.json", {item["key"]: record})
        self.assertEqual(catalog.check_weather(root, "clear"), item)
        with self.assertRaisesRegex(ValueError, "unknown weather"):
            catalog.check_weather(root, "rain")
        (root / "snow.f32").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "approval"):
            catalog.check_weather(root, "clear")

    def test_missing_or_invalid_request(self):
        for key in ("rail", "rail@latest", "../rail@v1", "rail@v0", "rail@v1/.."):
            with self.subTest(key=key), self.assertRaises(ValueError):
                catalog.split_key(key)
        for keys in ([], [self.key, self.key], [self.key, "rail@v2"]):
            with self.subTest(keys=keys), self.assertRaises((ValueError, FileNotFoundError)):
                catalog.ready(self.root, keys)

    def test_incomplete_decision(self):
        for changes in (dict(digest=""), dict(record=" "), dict(date="2026-02-30")):
            write_json(self.approvals, {self.key: self.decision | changes})
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                catalog.ready(self.root, [self.key])
        write_json(self.approvals, {"rail@v2": self.decision})
        with self.assertRaises(ValueError):
            catalog.check(self.root)

    def test_unbound_horse_cannot_start_a_shoot(self):
        for key in ("horse@v999", "hooded@v999"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "HorseActor"):
                catalog.ready(self.root, [self.key, key])

    def test_tampering_and_replacement(self):
        for name in ("model.blend", "preview.jpg"):
            path = self.folder / name
            with self.subTest(name=name):
                path.write_bytes(b"replacement")
                with self.assertRaisesRegex(ValueError, "changed"):
                    catalog.ready(self.root, [self.key])
                write_json(self.manifest, self.item | {name: catalog.digest(path)})
                with self.assertRaisesRegex(ValueError, "approval"):
                    catalog.ready(self.root, [self.key])
                path.write_bytes(name.encode())
                write_json(self.manifest, self.item)
        write_json(self.manifest, self.item | dict(pitch_m=4))
        with self.assertRaisesRegex(ValueError, "approval"):
            catalog.ready(self.root, [self.key])

    def test_invalid_metadata(self):
        for changes in (dict(key="rail@v2"), dict(collection="PS.other"), dict(renderer="UE"),
                        dict(dimensions_m=[0, 1, 2]), dict(pitch_m=float("inf")),
                        dict(materials=[""]), dict(objects=True)):
            write_json(self.manifest, self.item | changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                catalog.check_asset(self.root, self.key)
        for name in self.item:
            write_json(self.manifest, {k: v for k, v in self.item.items() if k != name})
            with self.subTest(missing=name), self.assertRaises(ValueError):
                catalog.check_asset(self.root, self.key)


class FramingTests(unittest.TestCase):
    def test_leader_changes_and_bounds(self):
        rows = [
            dict(k=0, leader=1, xy=[[0, 0], [-1, 0]]),
            dict(k=1, leader=2, xy=[[1, 1], [1920, 20]]),
            dict(k=2, leader=2, xy=[[0, 0], [1919.9, 1079.9]]),
            dict(k=3, leader=1, xy=[[0, 1080], [5, 1]]),
            dict(k=4, leader=1, xy=[[-.1, 0], [5, 1]]),
        ]
        self.assertEqual(check_framing.check(rows, 1920, 1080, 5), [1, 3, 4])

    def test_corrupt_records(self):
        row = dict(k=0, leader=1, xy=[[1, 2]])
        for change in (dict(k=2), dict(k=False), dict(leader=0), dict(leader=2),
                       dict(xy=[[0]]), dict(xy=[[0, 0], [1, 2]]), dict(xy=[[float("nan"), 1]])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                check_framing.check([row, dict(row, k=1) | change], 1920, 1080, 2)
        with self.assertRaises(ValueError):
            check_framing.check([row], 1920, 1080, 2)


if __name__ == "__main__":
    unittest.main()
