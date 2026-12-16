"""v4 の予想を公開データ（public/data）へ入れる唯一の手順。手で JSON を合成しない。

  python scripts/v4/release.py merge --from outputs/v4/c/public --race 2026122706050811 [--race ...] [--replace]
  python scripts/v4/release.py sync      合成はせず、レースから決まる一覧（どのレースが v4 か、本数など）だけを作り直す

前提：c_card.py publish --K 1000 --what-if の出力を --from に渡す。入れるのは --race で名指ししたレースだけで、ほかの公開済みのレースは
1 文字も変えない。次のどれかに当たれば何も書かずに止まる：
  ・名指ししたレースが出力に無い、予想と出馬表の馬番が違う、サンプルが 1,000 本でない、P2 が効いていない、展開別予想が無い
  ・既に公開済み（差し替えるときだけ --replace）
  ・較正・範囲の半幅・GⅠ のペースの基準などの設定が、公開中の v4 と違う（同じ画面に違う物差しの予想が並ぶ）
書いたあとに scripts/check_published.mjs（CI にも入っている）で全体を照合する。
"""
import argparse
import json
from pathlib import Path

PUBLIC = Path(__file__).resolve().parents[2] / 'public' / 'data'
FILES = ('forecasts.json', 'pace_forecasts.json')
SAMPLES = 1000
SAME = ('version', 'calibration', 'm2_k', 'rho_scale', 'rangeHalfWidth', 'v4Pace')      # 公開中の v4 と同じでなければならない設定


def read(folder):
    return [json.loads((Path(folder) / f).read_text(encoding='utf-8')) for f in FILES]


def different(a, b):
    """丸めの桁を除いて違うか。"""
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() != b.keys() or any(different(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) != len(b) or any(different(x, y) for x, y in zip(a, b))
    if isinstance(a, float) or isinstance(b, float):
        return abs(a - b) > 1e-9
    return a != b


def sync(fc, pace):
    """レースの中身だけから決まる一覧を作り直す。"""
    v4 = sorted(c for c, r in pace['races'].items() if r.get('model') == 'v4')
    m = pace['model']['v4']
    m['races'] = v4
    m['samplesByRace'] = {c: pace['races'][c]['v4']['samples'] for c in v4}
    for t, v in m['intervals']['targets'].items():
        w = []
        for c in v4:
            for h in pace['races'][c]['horses'].values():
                pairs = [h['last3Range']] if t == 'last3' else [p['rankRange'] for p in h['positions'] if f"r{p['corner']}" == t]
                w += [hi - lo for lo, hi in pairs]
        v['meanWidth'] = round(sum(w) / len(w), 6)
    fc['model']['v4']['races'] = v4
    fc['model']['publishedRaces'] = len(fc['races'])


def merge(fc, pace, new_fc, new_pace, codes, replace):
    live, new = pace['model']['v4'], new_pace['model']
    bad = [k for k in SAME if different(live[k], new[k])]
    if bad:
        raise SystemExit(f'公開中の v4 と設定が違います：{bad}')
    cards = {r['id']: r for r in new_fc['races']}
    for code in codes:
        if code not in cards or code not in new_pace['races']:
            raise SystemExit(f'{code}：予想の出力にありません')
        race, entry = cards[code], new_pace['races'][code]
        if {str(h['number']) for h in race['horses']} != set(entry['horses']):
            raise SystemExit(f'{code}：出馬表と予想の馬番が違います')
        if entry['v4']['samples'] != SAMPLES:
            raise SystemExit(f"{code}：サンプルが {entry['v4']['samples']} 本です（{SAMPLES} 本で作り直す）")
        if not entry.get('regimes'):
            raise SystemExit(f'{code}：展開別予想（regimes）がありません（2026-12-15 決定で全レースに付ける）')
        if code not in new['p2Late']['appliedTo']:
            raise SystemExit(f'{code}：P2（v2.0 の上がりの事前）が効いていません')
        at = next((i for i, r in enumerate(fc['races']) if r['id'] == code), None)
        if (at is not None or code in pace['races']) and not replace:
            raise SystemExit(f'{code}：公開済みです。差し替えるなら --replace')
        race['forecastModel'] = 'v4'
        if at is None:
            fc['races'].append(race)
        else:
            fc['races'][at] = race
        pace['races'][code] = {**entry, 'model': 'v4'}
        live['p2Late']['appliedTo'] = sorted({*live['p2Late']['appliedTo'], code})
    fc['races'].sort(key=lambda r: r['id'], reverse=True)
    fc['generatedAt'] = pace['generatedAt'] = new_pace['generatedAt']


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['merge', 'sync'])
    ap.add_argument('--from', dest='src')
    ap.add_argument('--race', action='append', default=[])
    ap.add_argument('--replace', action='store_true')
    ap.add_argument('--public', default=str(PUBLIC))
    a = ap.parse_args()
    fc, pace = read(a.public)
    if a.cmd == 'merge':
        if not a.src or not a.race:
            ap.error('merge requires --from and --race')
        merge(fc, pace, *read(a.src), a.race, a.replace)
    sync(fc, pace)
    for f, d in zip(FILES, (fc, pace)):
        (Path(a.public) / f).write_text(json.dumps(d, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    print('v4', pace['model']['v4']['races'], '/', len(fc['races']), 'races')


if __name__ == '__main__':
    main()
