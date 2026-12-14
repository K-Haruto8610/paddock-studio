"""横位置の読み取りの記録（data/laps-broadcast/lateral-ref/*.json）の規則。標準ライブラリだけで動く。

  python scripts/broadcast/lateral_rules.py [<記録.json> ...]      省くと全部。規則に反するものがあれば一覧を出して終了コード 1

読み手（人・エージェント）は画面で見えたことだけを書き、内外・確からしさはここで決める（手順書 v3、docs/laps-broadcast/lateral-step2-reader.md）。
v2 の記録は読み手が内外と確からしさまで書いたもの。値はそのまま使い、書式と矛盾の有無だけを確かめる。
"""
import json
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / 'data' / 'laps-broadcast'
REF = DATA / 'lateral-ref'
LEFT_TRACKS = set(range(11, 17)) | {23, 25, 27}
RIGHT_TRACKS = set(range(17, 23)) | {24, 26, 28}
SHOTS = {'straight_front', 'side', 'corner', 'other'}
CAMERAS = {'front', 'behind', 'infield', 'outside'}
ID_BASIS = {'number', 'cap_silks', 'cap_unique'}
MAX_FRAMES, MIN_SPACING, MAX_PER_CAMERA = 8, 4.0, 3
# (カメラ, 回り) → 内になる側。横からのカメラは回りによらない
INNER_SIDE = {('front', 'left'): 'right', ('front', 'right'): 'left', ('behind', 'left'): 'left', ('behind', 'right'): 'right',
              ('infield', 'left'): 'near', ('infield', 'right'): 'near', ('outside', 'left'): 'far', ('outside', 'right'): 'far'}
OPPOSITE = {'left': 'right', 'right': 'left', 'near': 'far', 'far': 'near'}
PILOTS = {'2026112905050812.pilot1.json'}      # v1 の試行。比較に使わない


def turn_of(track_code):
    if track_code in LEFT_TRACKS:
        return 'left'
    if track_code in RIGHT_TRACKS:
        return 'right'
    raise ValueError(f'回りの決まらないトラックコード {track_code}（直線など）は対象外')


def resolve(frame, pair, turn, protocol):
    """1 組の（内の馬, 外の馬, 確からしさ）。v3 は見えた側から決め、v2 は読み手の値。"""
    if protocol == 'v2':
        return pair['inner'], pair['outer'], pair['confidence']
    side = INNER_SIDE[(frame['camera'], turn)]
    inner, outer = (pair['a'], pair['b']) if pair['a_side'] == side else (pair['b'], pair['a'])
    basis = {h['number']: h['id_basis'] for h in frame['identified']}
    sure = pair['head_gap'] == 'half' and all(basis[n] != 'cap_silks' for n in (inner, outer))
    return inner, outer, 'high' if sure else 'mid'


def problems(doc, entry, card=None):
    """規則に反する点の一覧（空なら合格）。entry は races.json の行、card は出馬表（あれば服色の重なりも見る）。"""
    out = []
    protocol = doc.get('protocol')
    if protocol not in ('v2', 'v3'):
        return [f'protocol が {protocol}（v2・v3 だけ）']
    for k in ('race_code', 'reader', 'read_at', 'frames'):
        if not doc.get(k):
            out.append(f'{k} が無い')
    if doc.get('race_code') != entry['race_code']:
        out.append('race_code がファイルと違う')
    turn = turn_of(entry['track_code'])
    waku = {h['number']: h['waku'] for h in entry['horses']}
    looks = {h['number']: (h['cap'], h['silks']) for h in card['horses']} if card else {}
    frames = doc.get('frames') or []
    if len(frames) > MAX_FRAMES:
        out.append(f'フレームが {len(frames)}（{MAX_FRAMES} まで）')
    secs = sorted(f['race_sec'] for f in frames)
    out += [f'{a}・{b} 秒の間が {MIN_SPACING:g} 秒未満' for a, b in zip(secs, secs[1:]) if b - a < MIN_SPACING]
    if protocol == 'v3':
        runs = [f.get('camera_run') for f in frames]
        out += [f'camera_run {r} から {runs.count(r)} フレーム（{MAX_PER_CAMERA} まで）' for r in sorted(set(runs), key=str) if runs.count(r) > MAX_PER_CAMERA]
        if any(type(r) is not int for r in runs):
            out.append('camera_run（カメラの通し番号）が整数でない')
    for f in frames:
        at = f"{f['race_sec']} 秒："
        if f.get('shot') not in SHOTS or f.get('camera') not in CAMERAS:
            out.append(f"{at}shot {f.get('shot')}・camera {f.get('camera')} が選択肢に無い")
            continue
        ids = [h['number'] for h in f['identified']]
        if len(set(ids)) != len(ids) or not set(ids) <= set(waku):
            out.append(f'{at}identified に重複か、出走していない馬番')
            continue
        for h in f['identified']:
            n, basis = h['number'], h['id_basis']
            if basis not in ID_BASIS:
                out.append(f'{at}{n} 番の根拠 {basis}')
            elif basis == 'cap_unique' and list(waku.values()).count(waku[n]) != 1:
                out.append(f'{at}{n} 番は同じ枠がいるので cap_unique にできない')
            elif basis == 'cap_silks' and looks and list(looks.values()).count(looks[n]) != 1:
                out.append(f'{at}{n} 番は帽子も服色も同じ馬がいるので cap_silks にできない')
        good = []
        sides = {'left', 'right'} if f['camera'] in ('front', 'behind') else {'near', 'far'}
        for q in f['pairs']:
            two = (q.get('a'), q.get('b')) if protocol == 'v3' else (q.get('inner'), q.get('outer'))
            if two[0] == two[1] or not set(two) <= set(ids):
                out.append(f'{at}組 {two} に特定していない馬')
            elif q.get('basis') not in ('abreast', 'occlusion'):
                out.append(f"{at}組 {two} の根拠 {q.get('basis')}")
            elif q['basis'] == 'occlusion' and sides != {'near', 'far'}:
                out.append(f'{at}組 {two}：重なりは横からの画だけ')
            elif protocol == 'v2' and q.get('confidence') not in ('high', 'mid'):
                out.append(f"{at}組 {two} の確からしさ {q.get('confidence')}")
            elif protocol == 'v3' and ('inner' in q or 'outer' in q or 'confidence' in q):
                out.append(f'{at}組 {two}：内外・確からしさは書かない（コードが決める）')
            elif protocol == 'v3' and q.get('a_side') not in sides:
                out.append(f"{at}組 {two} の a_side {q.get('a_side')}（この camera では {'・'.join(sorted(sides))}）")
            elif protocol == 'v3' and q.get('head_gap') not in ('half', 'one'):
                out.append(f"{at}組 {two} の head_gap {q.get('head_gap')}（half・one）")
            elif protocol == 'v3' and f['camera'] in ('front', 'behind') and q['head_gap'] != 'half':
                out.append(f'{at}組 {two}：正面・真後ろの画は半馬身以内（half）だけ')
            else:
                good.append(resolve(f, q, turn, protocol)[:2])
        outside = {}
        for a, b in good:
            outside.setdefault(a, set()).add(b)
        for n in sorted(outside):
            seen, todo = set(), [n]
            while todo:
                new = outside.get(todo.pop(), set()) - seen
                seen |= new
                todo += new
            if n in seen:
                out.append(f'{at}{n} 番の内外が一巡して矛盾')
        if not set(f.get('on_rail', [])) <= set(ids):
            out.append(f'{at}on_rail に特定していない馬')
        out += [f'{at}on_rail の {b} 番の内に {a} 番がいる' for a, b in good if b in f.get('on_rail', [])]
    return out


def check(path, entries, card=None):
    doc = json.loads(Path(path).read_text(encoding='utf-8'))
    return problems(doc, entries[Path(path).name.split('.')[0]], card)


def load_entries():
    return {e['race_code']: e for e in json.loads((DATA / 'races.json').read_text(encoding='utf-8'))['races']}


def self_test():
    """同じ 2 頭を、4 つのカメラ × 左右の回りで見たときに、内外が正しく決まる。"""
    def doc(camera, side, **kw):
        q = {'a': 1, 'b': 3, 'basis': 'abreast', 'a_side': side, 'head_gap': 'half'} | kw
        return {'race_code': 'T', 'reader': 'x', 'read_at': 'x', 'protocol': 'v3', 'frames': [
            {'race_sec': 10.0, 'camera_run': 1, 'shot': 'side', 'camera': camera, 'on_rail': [],
             'identified': [{'number': 1, 'id_basis': 'number'}, {'number': 3, 'id_basis': 'cap_silks'}], 'pairs': [q]}]}
    entry = {'race_code': 'T', 'track_code': 18, 'horses': [{'number': n, 'waku': (n + 1) // 2} for n in range(1, 5)]}
    for (camera, turn), side in INNER_SIDE.items():
        for a_side, want in ((side, (1, 3, 'mid')), (OPPOSITE[side], (3, 1, 'mid'))):
            f = doc(camera, a_side)['frames'][0]
            assert resolve(f, f['pairs'][0], turn, 'v3') == want, (camera, turn, a_side)
            assert problems(doc(camera, a_side), entry) == []
    for bad in (doc('front', 'near'), doc('side', 'left'), doc('front', 'left', basis='occlusion'), doc('front', 'left', head_gap='one'),
                doc('infield', 'near', confidence='high'), doc('infield', 'near', b=9)):
        assert problems(bad, entry), bad


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    self_test()
    entries = load_entries()
    paths = [Path(p) for p in sys.argv[1:]] or [p for p in sorted(REF.glob('*.json')) if p.name not in PILOTS]
    bad = 0
    for p in paths:
        for m in check(p, entries):
            bad += 1
            print(f'{p.name}: {m}')
    print(f'{"FAIL" if bad else "PASS"}: lateral readings, {len(paths)} files, {bad} problems')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
