"""Offline checks for the selection and identity of coloured race props."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

import asset_catalog as catalog
sys.path.insert(0, str(catalog.LIBRARY.parent))
try:
    import race_pack
finally:
    sys.path.pop(0)


class SignColours(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "colours.json"
        self.race_id = "2026120607040211"
        self.binding = {"race": {"race_id": self.race_id}, "recipe": 1}
        self.folder = self.path.parent / self.race_id / catalog.approval_id(self.binding)
        self.signs = {"finish_post": {"race": "#ab2345", "venue": "#012354"},
                      "banners": {"race": "#102034", "venue": "#912353"}}

    def versions(self):
        self.path.write_text(json.dumps({self.race_id: self.signs}), encoding="utf8")
        return race_pack.colour_versions(self.folder, self.binding, self.path)

    def test_only_selected_sign_changes(self):
        self.assertEqual(race_pack.colour_versions(self.folder, self.binding, None), {})
        old = self.versions()
        self.signs["finish_post"]["race"] = "#AB2345"
        self.assertEqual(self.versions(), old)
        self.signs["banners"]["venue"] = "#980000"
        new = self.versions()
        self.assertEqual(new["finish_post@v1"], old["finish_post@v1"])
        self.assertNotEqual(new["banners@v1"][0], old["banners@v1"][0])
        del self.signs["finish_post"]
        self.assertEqual(self.versions(), {"banners@v1": new["banners@v1"]})
        self.assertNotIn("colours", self.binding)

    def test_malformed_never_falls_back_to_original(self):
        for invalid in ("#123", "001122", "#aabbccff", 123, None, "#11111g"):
            with self.subTest(colour=invalid), self.assertRaises(ValueError):
                self.signs["finish_post"]["race"] = invalid
                self.versions()
        for row in ({}, {"finish_post": {"race": "#112233"}},
                    {"bannners": self.signs["banners"]}, {"banners": None}):
            with self.subTest(row=row), self.assertRaises(ValueError):
                self.signs = row
                self.versions()
        self.path.write_text('{"other": {}}', encoding="utf8")
        with self.assertRaisesRegex(ValueError, "missing colours"):
            race_pack.read_colours(self.path, self.race_id)
        self.path.write_text('{"race": 1, "race": 2}', encoding="utf8")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            race_pack.read_colours(self.path, self.race_id)

    def test_reviewed_and_experimental_releases_are_separate(self):
        review = catalog.LIBRARY.parent / "race_review"
        accepted = catalog.read(review / "approvals.json")
        records = catalog.read(review / "colours" / "variants.json")
        self.assertEqual(set(records), set(accepted["races"]))
        for rid, decision in accepted["races"].items():
            original = catalog.read(review / "races" / rid / "race.json")
            self.assertEqual(decision["digest"], catalog.approval_id(original["binding"]))
            self.assertEqual(decision["assets"], original["assets"])
            versions = race_pack.colour_versions(self.folder, original["binding"], review / "colours.json")
            self.assertEqual(records[rid].keys(), versions.keys())
            for number in ("13", "22"):
                key = race_pack.KEYS[number]
                record = records[rid][key]
                self.assertEqual(record["digest"], versions[key][0].name)
                self.assertNotEqual(record["asset"], decision["assets"][key])
                self.assertEqual(record["preview"], catalog.digest(review / "colours" / rid / (number + ".jpg")))
        for item in accepted["snow"].values():
            manifest = catalog.read(review / item["manifest"])
            self.assertEqual(catalog.approval_id(manifest), item["digest"])
        for item in accepted["linked_displays"].values():
            self.assertEqual(catalog.digest(review / item["file"]), item["sha256"])


if __name__ == "__main__":
    unittest.main()
