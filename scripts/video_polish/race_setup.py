"""Resolve one declared JRA race for reusable Blender props, entirely offline."""
import json
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
try:
    import g1_master
finally:
    sys.path.pop(0)

MASTER = "data/g1_races.json"
CONDITIONS = "public/data/race_conditions.json"
# JV-Data codes and the corresponding app/raceWeather.ts and Blender look names.
WEATHER = {1: "晴", 2: "曇", 3: "雨", 4: "小雨", 5: "雪", 6: "小雪"}
LOOK = {"晴": "clear", "曇": "cloudy", "雨": "rain", "小雨": "drizzle", "雪": "snow", "小雪": "lightsnow"}
GOING = {1: "良", 2: "稍重", 3: "重", 4: "不良"}


def _object(value, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label}: expected an object")
    return value


def _read(root, path):
    return _object(json.loads((root / path).read_bytes()), path)


def _same(label, actual, expected):
    if type(actual) is not type(expected) or actual != expected:
        raise ValueError(f"{label}: {actual!r} != {expected!r}")


def _check_race(race_id, card, master):
    _same("entries.raceId / race_id", card.get("raceId"), race_id)
    _same("entries.status", card.get("status"), "declared")
    race = _object(card.get("race"), "entries.race")
    _same("idProvisional", race.get("idProvisional"), False)
    day = race_id[:8]
    date.fromisoformat(f"{day[:4]}-{day[4:6]}-{day[6:]}")
    for key, expected in (("date", day), ("venueCode", race_id[8:10]),
                          ("kai", int(race_id[10:12])), ("nichi", int(race_id[12:14])),
                          ("raceNumber", int(race_id[14:]))):
        _same(f"entries.{key} / race_id", race.get(key), expected)
        if expected == 0:
            raise ValueError(f"invalid {key} in race_id: {race_id}")

    matches = [r for r in master["races"] if r["id"] == card.get("masterId")]
    if len(matches) != 1:
        raise ValueError(f"{MASTER}: expected a unique masterId {card.get('masterId')!r}")
    spec = matches[0]
    names = [spec["name"], *spec.get("aliases", [])]
    if g1_master.norm(race.get("name")) not in {g1_master.norm(n) for n in names}:
        raise ValueError(f"entries.name / {MASTER}: {race.get('name')!r} not in {names!r}")
    venue_code, tracks = g1_master.expected(master, spec, day[:4])
    _same(f"entries.venueCode / {MASTER}", race["venueCode"], venue_code)
    venue = spec["venue"]
    if venue_code != spec["venueCode"]:
        # Relocation records carry a venue code only. Resolve it from the same master.
        venues = {r["venue"] for r in master["races"] if r["venueCode"] == venue_code}
        if len(venues) != 1:
            raise ValueError(f"{MASTER}: ambiguous venue for {venue_code}: {venues!r}")
        venue = venues.pop()
    _same(f"entries.venue / {MASTER}", race.get("venue"), venue)
    for key in ("surface", "distance"):
        _same(f"entries.{key} / {MASTER}", race.get(key), spec[key])
    track = race.get("trackCode")
    if type(track) is not int or track not in tracks:
        raise ValueError(f"entries.trackCode / {MASTER}: {track!r} not in {tracks!r}")
    return spec["name"]


def _field(horses):
    if not isinstance(horses, list):
        raise ValueError("entries.horses: expected a list")
    cards, scratched, seen = [], [], set()
    for horse in horses:
        _object(horse, "entries.horses[]")
        number, gate, status = horse.get("number"), horse.get("gate"), horse.get("status")
        if type(number) is not int or not 1 <= number <= 18 or number in seen:
            raise ValueError(f"invalid or duplicate horse number: {number!r}")
        seen.add(number)
        if type(gate) is not int or not 1 <= gate <= 8:
            raise ValueError(f"horse {number}: invalid gate {gate!r}")
        if status == "entered":
            cards.append([number, gate])
        elif status == "scratched":
            scratched.append(number)
        else:
            raise ValueError(f"horse {number}: unexpected status {status!r}")
    if not cards:
        raise ValueError("entries.horses: no active starters")
    return sorted(cards), sorted(scratched)


def _condition(entry, key, labels, row, announced):
    """A missing field is undecided. An invalid code or two different reports is an error."""
    if key in announced and announced[key] not in labels.values():
        raise ValueError(f"{entry} conditions.{key}: invalid label {announced[key]!r}")
    if key not in row:
        return announced.get(key)
    code = row[key]
    if type(code) is not int or code not in labels:
        raise ValueError(f"{CONDITIONS}: invalid {key} code {code!r}")
    if key in announced and announced[key] != labels[code]:
        raise ValueError(f"{entry} conditions.{key}={announced[key]} != "
                         f"{CONDITIONS} {key}={code} ({labels[code]})")
    return labels[code]


def load_race(race_id: str, *, root=ROOT) -> dict:
    """Return a JSON-compatible setup. No fallback to forecasts, other races or a default look."""
    if not isinstance(race_id, str) or not re.fullmatch(r"[0-9]{16}", race_id):
        raise ValueError("race_id must contain exactly 16 ASCII digits")
    root = Path(root)
    entry = f"data/entries/{race_id}.json"
    card = _read(root, entry)
    title = _check_race(race_id, card, _read(root, MASTER))
    race = card["race"]
    cards, scratched = _field(card.get("horses"))

    data = _read(root, CONDITIONS)
    rows = _object(data.get("races"), CONDITIONS)
    row = _object(rows.get(race_id), f"{CONDITIONS} {race_id}")
    meeting = _object(row.get("meeting"), f"{CONDITIONS} meeting")
    _same("meeting.kai / entries.kai", meeting.get("kai"), race["kai"])
    _same("meeting.day / entries.nichi", meeting.get("day"), race["nichi"])
    for obj, key, kind in ((meeting, "course", str), (meeting, "courseDay", int),
                           (meeting, "estimated", bool), (row, "postTimeEstimated", bool)):
        if key in obj and type(obj[key]) is not kind:
            raise ValueError(f"{CONDITIONS}: invalid {key} {obj[key]!r}")
    post_time = row.get("postTime")
    if not isinstance(post_time, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", post_time):
        raise ValueError(f"{CONDITIONS}: invalid postTime {post_time!r}")
    announced = _object(card.get("conditions", {}), "entries.conditions")
    weather = _condition(entry, "weather", WEATHER, row, announced)
    going = _condition(entry, "going", GOING, row, announced)

    return {
        "race_id": race_id, "master_id": card["masterId"], "race": title,
        "date": race["date"], "venue": race["venue"], "surface": race["surface"],
        "metres": race["distance"], "meeting": meeting, "post_time": post_time,
        "post_time_estimated": row.get("postTimeEstimated", False),
        "cards": cards, "scratched": scratched,
        "weather": weather, "weather_code": LOOK.get(weather), "going": going,
        "sources": {
            "master": MASTER,
            "entries": {"file": entry, "source": card.get("source"), "fetchedAt": card.get("fetchedAt")},
            "conditions": {"file": CONDITIONS, "source": data.get("source"),
                           "generatedAt": data.get("generatedAt")},
            "announced": announced,
        },
    }
