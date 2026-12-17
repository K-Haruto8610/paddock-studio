"""End-to-end snow checks using disposable inputs, including a scratched runner."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_prepared_race import check_race
from check_racecourse_links import check
import prepare_race
import race_pack
import race_setup

RACE_ID = "2026120607040211"


def main(root):
    options = SimpleNamespace(out=root / "out", view=None, width=300, samples=1,
                              device="CPU", colours=None)
    entry = f"data/entries/{RACE_ID}.json"
    for path in (entry, race_setup.MASTER, race_setup.CONDITIONS):
        (root / path).parent.mkdir(exist_ok=True, parents=True)
        (root / path).write_bytes((race_setup.ROOT / path).read_bytes())
    card = json.loads((root / entry).read_bytes())
    card["horses"] = [{"number": n, "gate": g, "status": "scratched" if n == 2 else "entered"}
                      for n, g in [(1, 1), (2, 1), (3, 2), (4, 2)]]
    data = json.loads((root / race_setup.CONDITIONS).read_bytes())
    for code, text, sky in [(6, "小雪", "lightsnow"), (5, "雪", "snow")]:
        card["conditions"] = {"weather": text, "going": "重"}
        data["races"][RACE_ID].update(weather=code, going=3)
        prepare_race.write(root / entry, card)
        prepare_race.write(root / race_setup.CONDITIONS, data)
        folder, binding, _ = race_pack.resolve(options.out, RACE_ID)
        race = binding["race"]
        check(race["weather_code"] == sky and race["cards"] == [[1, 1], [3, 2], [4, 2]], sky)
        check(not folder.exists(), "weather change reused old pack")
        try:
            check_race(options.out, RACE_ID)
        except ValueError as exc:
            check("run prepare_race.py" in str(exc), str(exc))
        else:
            raise ValueError("stale or missing race accepted")
        prepare_race.prepare(options, RACE_ID)
        prepare_race.prepare(options, RACE_ID)
        try:
            check_race(options.out, RACE_ID, preview=False)
        except ValueError as exc:
            check("owner approval" in str(exc), str(exc))
        else:
            raise ValueError("production accepted an unapproved preview")
        check_race(options.out, RACE_ID)
        if code == 5:
            # Only the arch gets a new version. The banner keeps its original identity.
            options.colours = root / "colours.json"
            palette = {"finish_post": {"race": "#8D2032", "venue": "#182B4C"}}
            prepare_race.write(options.colours, {RACE_ID: palette})
            prepare_race.prepare(options, RACE_ID)
            check_race(options.out, RACE_ID, colours=options.colours)
            palette["finish_post"]["race"] = "#00605D"
            prepare_race.write(options.colours, {RACE_ID: palette})
            try:
                check_race(options.out, RACE_ID, colours=options.colours)
            except ValueError as exc:
                check("current --colours" in str(exc), str(exc))
            else:
                raise ValueError("unprepared colour replaced with existing finish post")
        prepare_race.workshop.reset()


if __name__ == "__main__":
    with TemporaryDirectory() as temp, patch.object(
            race_pack, "load_race", lambda race_id: race_setup.load_race(race_id, root=temp)):
        main(Path(temp))
