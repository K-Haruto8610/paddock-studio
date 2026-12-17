"""Offline race setup checks using disposable snapshots, never edited production data."""
import json
import tempfile
import unittest
from pathlib import Path

from race_setup import CONDITIONS, MASTER, load_race


RACE_ID = "2026120607040211"


class RaceSetupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.race = dict(name="チャンピオンズカップ", date="20261206", venueCode="07", venue="中京",
                         distance=1800, surface="ダート", trackCode=23, kai=4, nichi=2,
                         raceNumber=11, idProvisional=False)
        self.horses = [dict(number=n, gate=g, status="entered") for n, g in ((3, 2), (1, 1), (2, 1))]
        self.card = dict(raceId=RACE_ID, masterId="champions-cup", status="declared", race=self.race,
                         horses=self.horses, source="snapshot", fetchedAt="2026-12-05T10:22:00+09:00")
        self.master = dict(races=[dict(id="champions-cup", name="チャンピオンズカップ",
                                       aliases=["チャンピオンズC"], venueCode="07", venue="中京",
                                       distance=1800, surface="ダート", trackCodes=[23])])
        self.row = dict(weather=2, going=3, meeting=dict(kai=4, day=2, course="A", courseDay=2),
                        postTime="15:40")
        self.conditions = dict(source="JV-Data", generatedAt="2026-12-06T14:21:00", races={RACE_ID: self.row})

    def write(self, relative, obj):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj), encoding="utf-8")

    def resolve(self):
        self.write(f"data/entries/{RACE_ID}.json", self.card)
        self.write(MASTER, self.master)
        self.write(CONDITIONS, self.conditions)
        return load_race(RACE_ID, root=self.root)

    def test_race_and_frame_order(self):
        self.race["name"] = "チャンピオンズＣ"
        result = self.resolve()
        self.assertEqual(result["race_id"], RACE_ID)
        self.assertEqual(result["race"], "チャンピオンズカップ")
        self.assertEqual((result["venue"], result["surface"], result["metres"]), ("中京", "ダート", 1800))
        self.assertEqual(result["cards"], [[1, 1], [2, 1], [3, 2]])
        self.assertEqual((result["weather"], result["weather_code"], result["going"]), ("曇", "cloudy", "重"))
        self.assertEqual(result["meeting"], self.row["meeting"])
        self.assertEqual(result["post_time"], "15:40")
        self.assertEqual(result, json.loads(json.dumps(result)))
        self.conditions["races"]["2026111508050411"] = {"weather": -1}
        self.assertEqual(result, self.resolve())

    def test_scratches_leave_numbers_and_frames_unchanged(self):
        self.horses[2]["status"] = "scratched"
        result = self.resolve()
        self.assertEqual(result["cards"], [[1, 1], [3, 2]])
        self.assertEqual(result["scratched"], [2])
        for horse in self.horses:
            horse["status"] = "scratched"
        with self.assertRaisesRegex(ValueError, "no active"):
            self.resolve()

    def test_provisional_or_broken_fields(self):
        for target, key, bad in [
            (self.card, "status", "registered"), (self.race, "idProvisional", True),
            (self.horses[0], "status", "registered"), (self.horses[0], "number", 2),
            (self.horses[0], "number", 19), (self.horses[0], "gate", 0),
            (self.horses[0], "gate", 9), (self.horses[0], "gate", True),
        ]:
            with self.subTest(key=key, bad=bad):
                old = target[key]
                target[key] = bad
                with self.assertRaisesRegex(ValueError, key):
                    self.resolve()
                target[key] = old

    def test_no_fallback_to_another_race_or_forecast(self):
        self.write("public/data/forecasts.json", {"races": [dict(id=RACE_ID, horses=self.horses)]})
        with self.assertRaises(FileNotFoundError):
            load_race(RACE_ID, root=self.root)
        self.conditions["races"] = {"2026120607040212": self.row}
        with self.assertRaisesRegex(ValueError, RACE_ID):
            self.resolve()

    def test_ids_and_cross_checks(self):
        for value in (None, int(RACE_ID), "../" + RACE_ID, RACE_ID[:-1], "２" + RACE_ID[1:]):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "race_id"):
                load_race(value, root=self.root)
        for target, key, bad in [
            (self.card, "raceId", "2026111508050411"), (self.card, "masterId", "japan-cup"),
            (self.race, "name", "ジャパンカップ"), (self.race, "venue", "東京"),
            (self.race, "date", "20261207"), (self.race, "venueCode", "05"),
            (self.race, "kai", 2), (self.race, "nichi", 1), (self.race, "raceNumber", 12),
            (self.race, "surface", "芝"), (self.race, "distance", 1600), (self.race, "trackCode", 18),
            (self.row["meeting"], "day", 3), (self.row, "postTime", "24:02"),
        ]:
            with self.subTest(key=key):
                old = target[key]
                target[key] = bad
                with self.assertRaisesRegex(ValueError, key):
                    self.resolve()
                target[key] = old

    def test_annual_venue_and_track_override(self):
        self.master["races"][0].update(venueCode="05", venue="東京", trackCodes=[24])
        self.master["races"].append(dict(id="other", venueCode="07", venue="中京"))
        self.master["venueOverrides"] = [dict(id="champions-cup", year=2026, venueCode="07", trackCodes=[23])]
        self.assertEqual(self.resolve()["venue"], "中京")
        self.master["venueOverrides"][0]["year"] = 2025
        with self.assertRaisesRegex(ValueError, "07.*05"):
            self.resolve()

    def test_weather_and_going_independent(self):
        del self.row["weather"]
        result = self.resolve()
        self.assertIsNone(result["weather_code"])
        self.assertEqual(result["going"], "重")
        del self.row["going"]
        result = self.resolve()
        for key in ("weather", "weather_code", "going"):
            self.assertIsNone(result[key])
        self.card["conditions"] = {"weather": "小雪"}
        result = self.resolve()
        self.assertEqual(result["weather_code"], "lightsnow")
        self.assertIsNone(result["going"])
        self.card["conditions"] = {"going": "不良"}
        self.row["weather"] = 5
        self.assertEqual(self.resolve()["going"], "不良")

    def test_estimates_and_input_times_keep_their_provenance(self):
        self.row["meeting"]["estimated"] = True
        self.row["postTimeEstimated"] = True
        result = self.resolve()
        self.assertIs(result["post_time_estimated"], True)
        self.assertIs(result["meeting"]["estimated"], True)
        self.assertEqual(result["sources"]["entries"]["fetchedAt"], self.card["fetchedAt"])
        self.assertEqual(result["sources"]["conditions"]["generatedAt"], self.conditions["generatedAt"])
        self.row["postTimeEstimated"] = "false"
        with self.assertRaisesRegex(ValueError, "postTimeEstimated"):
            self.resolve()

    def test_look_names_and_labels(self):
        looks = [("晴", "clear"), ("曇", "cloudy"), ("雨", "rain"),
                 ("小雨", "drizzle"), ("雪", "snow"), ("小雪", "lightsnow")]
        for code, pair in enumerate(looks, 1):
            self.row["weather"] = code
            result = self.resolve()
            self.assertEqual((result["weather"], result["weather_code"]), pair)
        for code, label in enumerate(("良", "稍重", "重", "不良"), 1):
            self.row["going"] = code
            self.assertEqual(self.resolve()["going"], label)

    def test_conflicting_reports_name_both_values(self):
        self.row["weather"] = 4
        self.card["conditions"] = {"weather": "雨"}
        with self.assertRaisesRegex(ValueError, "entries.*雨.*race_conditions.*4.*小雨"):
            self.resolve()
        self.card["conditions"] = {"weather": "小雨", "going": "良"}
        with self.assertRaisesRegex(ValueError, "entries.*良.*race_conditions.*3.*重"):
            self.resolve()

    def test_invalid_is_not_undecided(self):
        for key, bad in (("weather", 7), ("weather", True), ("weather", None),
                         ("going", 0), ("going", 5), ("going", "3")):
            with self.subTest(key=key, bad=bad):
                old = self.row[key]
                self.row[key] = bad
                with self.assertRaisesRegex(ValueError, key):
                    self.resolve()
                self.row[key] = old


if __name__ == "__main__":
    unittest.main()
