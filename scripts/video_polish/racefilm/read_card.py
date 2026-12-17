"""Read and validate a single card. The Web forecast never substitutes for declarations."""
from datetime import date
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from race_setup import CONDITIONS, MASTER, ROOT, GOING, load_race


def historical_card(race_id, entry):
    """Only the declaration columns used by fetch_entries. No replay or results."""
    races = json.loads((ROOT / 'public/data/forecasts.json').read_bytes())['races']
    if not any(r['id'] == race_id and r.get('historical') is True for r in races):
        raise ValueError(f'{entry} がありません。開催時の出馬表が必要です')
    sys.path.insert(0, str(ROOT / 'scripts'))
    import fetch_entries
    import g1_master

    master = g1_master.load()
    cards, reason = fetch_entries.from_db(date.fromisoformat(race_id[:8]), 0, master)
    if reason:
        raise ValueError(f'{race_id} {reason}')
    snapshots = [fetch_entries.to_snapshot(dict(c, master=master)) for c in cards]
    found = [c for c in snapshots if c['raceId'] == race_id]
    if len(found) != 1:
        raise ValueError(f'{race_id} 出馬登録が一意に確定できません')
    card = found[0]
    # Resolve the DB snapshot through the same offline checker as an official
    # declaration. Never create or change the project's data/entries files.
    with tempfile.TemporaryDirectory(prefix='racefilm-card-') as tmp:
        root = Path(tmp)
        for name in (CONDITIONS, MASTER):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, root / name)
        (root / entry).parent.mkdir(parents=True)
        (root / entry).write_text(json.dumps(card), encoding='utf8')
        info = load_race(race_id, root=root)
    info['sources']['entries'].update(file='inputs/entries.json', historical=True,
        registration='fetch_entries.from_db / race_shosai / umagoto_race_joho')
    return info, card


def card_for(race_id):
    if not re.fullmatch('[0-9]{16}', race_id):
        raise ValueError('出馬表のrace_idは16桁の数字です')
    entry = f'data/entries/{race_id}.json'
    if (ROOT / entry).is_file():
        info = load_race(race_id)
        card = json.loads((ROOT / entry).read_bytes())
    else:
        info, card = historical_card(race_id, entry)
    if (race_id == '2026121309050411' and info['weather'] is None and info['going'] is None):
        info.update(weather='曇', weather_code='cloudy', going='良')
        info['sources']['approved_conditions'] = 'AS36 / blender/film36/README.md'
    if not info['weather_code'] or not info['going']:
        raise ValueError(f'{race_id} 天候または馬場が未発表です')
    return dict(info=info, card=card, going={v: k for k, v in GOING.items()}[info['going']])


if __name__ == '__main__':
    try:
        print(json.dumps(card_for(sys.argv[1]), ensure_ascii=False))
    except (OSError, ValueError) as e:
        sys.exit(str(e))
