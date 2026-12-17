"""Offline checks for all 24 approved GⅠ colour pairs."""
import json
import unittest

import asset_catalog as catalog
from race_setup import MASTER, ROOT


REVIEW = catalog.LIBRARY.parent / "race_review"
APPROVED = REVIEW / "colours"
STUDIES = REVIEW / "g1"
SIGNS = {"13": "finish_post", "22": "banners"}


class G1Signs(unittest.TestCase):
    def test_master_coverage(self):
        master = catalog.read(ROOT / MASTER)["races"]
        self.assertEqual(len(master), 24)
        races = {r["id"]: r for r in master}
        self.assertEqual(len(races), len(master))
        previous = catalog.read(APPROVED / "variants.json")
        approved_ids = []
        for race_id in previous:
            race = catalog.read(REVIEW / "races" / race_id / "race.json")["binding"]["race"]
            self.assertEqual(race["race_id"], race_id)
            spec = races[race["master_id"]]
            self.assertEqual((race["race"], race["venue"]), (spec["name"], spec["venue"]))
            approved_ids.append(race["master_id"])
        studies = catalog.read(STUDIES / "studies.json")
        self.assertEqual(catalog.read(STUDIES / "approvals.json")["studies"], studies)
        self.assertEqual((len(approved_ids), len(studies)), (5, 19))
        self.assertCountEqual(approved_ids + list(studies), list(races))
        for mid, study in studies.items():
            with self.subTest(master_id=mid):
                self.assertEqual(study["name"], races[mid]["name"])
                self.assertEqual(study["venue"], races[mid]["venue"])

    def test_approved_pairs(self):
        variants = catalog.read(APPROVED / "variants.json")
        self.assertEqual(catalog.read(APPROVED / "approvals.json")["variants"], variants)
        for race_id, pair in variants.items():
            self.assertEqual(set(pair), {name + "@v1" for name in SIGNS.values()})
            for code, name in SIGNS.items():
                with self.subTest(race_id=race_id, sign=code):
                    path = APPROVED / race_id / (code + ".jpg")
                    self.assertEqual(catalog.digest(path), pair[name + "@v1"]["preview"])

    def test_offline_gallery(self):
        html = (STUDIES / "index.html").read_text(encoding="utf8")
        rows = json.loads(html.split('<script id="signs" type="application/json">')[1].split('</script>')[0])
        master = catalog.read(ROOT / MASTER)["races"]
        self.assertEqual([r["name"] for r in rows], [r["name"] for r in master])
        old = catalog.read(REVIEW / "colours.json")
        new = catalog.read(STUDIES / "palettes.json")
        self.assertEqual([r["number"] for r in rows if r["number"]], [f"{i:02}" for i in range(1, 20)])
        for row, race in zip(rows, master, strict=True):
            rid = row["id"]
            self.assertEqual(row["venue"], race["venue"])
            if row["number"]:
                self.assertEqual(rid, race["id"])
                self.assertEqual(row["title"], new[rid]["title"])
                palette = new[rid]
            else:
                original = catalog.read(REVIEW / "races" / rid / "race.json")
                self.assertEqual(original["binding"]["race"]["master_id"], race["id"])
                palette = old[rid]
            self.assertEqual({"race": row["arch"], "venue": row["badge"]}, palette["finish_post"])
            self.assertEqual({"race": row["flag"], "venue": row["home"]}, palette["banners"])

    def test_study_pairs(self):
        palettes = catalog.read(STUDIES / "palettes.json")
        studies = catalog.read(STUDIES / "studies.json")
        self.assertEqual(palettes.keys(), studies.keys())
        for mid, study in studies.items():
            palette = palettes[mid]
            self.assertTrue(palette["title"].strip(), mid)
            self.assertEqual(study["signs"].keys(), SIGNS.keys(), mid)
            for code, name in SIGNS.items():
                with self.subTest(master_id=mid, sign=code):
                    sign = study["signs"][code]
                    self.assertEqual(sign["colours"], palette[name])
                    self.assertEqual(set(sign["colours"]), {"race", "venue"})
                    for colour in sign["colours"].values():
                        self.assertRegex(colour, r"^#[0-9a-fA-F]{6}\Z")
                    for field in ("asset", "model"):
                        self.assertRegex(sign[field], r"^[0-9a-f]{64}\Z")
                    path = STUDIES / mid / (code + ".jpg")
                    self.assertEqual(catalog.digest(path), sign["preview"])


if __name__ == "__main__":
    unittest.main()
