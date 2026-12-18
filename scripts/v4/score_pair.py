"""発走前に固定した2版をJV-Dataの確定通過順・前半時計で採点する。予想生成からは呼ばない。"""
import argparse
import json
import math
import os
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tahara_pair import JST, PACES, verify_digest

LABELS = {'ai': 'AI単独', 'tahara25': '田原25%'}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def unique_keys(items):
    result = dict(items)
    require(len(result) == len(items), 'JSON内に同じキーが複数あります')
    return result


def load_pair(path):
    pair = json.loads(path.read_bytes(), object_pairs_hook=unique_keys)
    verify_digest(pair)
    require(pair['schema'] == 'paddock.tahara-pair/v1' and re.fullmatch(r'[0-9]{16}', pair['race']),
            '事前記録の形式またはレースIDが不正です')
    require(pair['inputs']['samples'] == 1000 and pair['inputs']['seed'] == 42
            and re.fullmatch(r'[0-9]{8}', pair['inputs']['resultsThrough'])
            and pair['inputs']['resultsThrough'] < pair['race'][:8], '事前記録の本数・シード・履歴締切が不正です')
    return pair


def latest_pair(folder):
    """作成日時で選び、コピー時のタイムスタンプや実績、動画の選択には依存しない。"""
    records = {}
    for snapshot in folder.iterdir():
        if not snapshot.is_dir():
            continue
        path = snapshot / 'pair.json'
        require(path.is_file(), f'比較記録が見つかりません。旧版へ戻さず停止します {path}')
        pair = load_pair(path)
        created = datetime.fromisoformat(pair['createdAt'])
        post = datetime.fromisoformat(pair['postTime'])
        stamp = created.strftime('%Y%m%dT%H%M%S%f') + '-' + pair['sha256'][:12]
        require(snapshot.name == stamp, f'記録先と固定日時・ハッシュが一致しません {path}')
        require(folder.name == pair['race'] and created.utcoffset() == post.utcoffset() == JST.utcoffset(None)
                and post.strftime('%Y%m%d') == pair['race'][:8] and created < post, f'記録先または事前固定時刻が不正です {path}')
        require(created not in records, f'固定時刻が重複しています {created}')
        records[created] = pair
    require(records, f'{folder} に比較記録がありません。比較外または未作成です')
    return records[max(records)]


def read_results(code):
    """着順・人気・オッズは取得しない。成績の確定前には馬ごとの結果を読まない。"""
    sys.path.insert(0, os.environ.get('KEIBA_SOURCE', 'C:/Users/jouza/Downloads/keiba-yosou/mykeiba'))
    try:
        import pymysql
        from backend.config import settings
        db = pymysql.connect(**settings.pymysql_kwargs, cursorclass=pymysql.cursors.DictCursor)
    except Exception as exc:
        raise RuntimeError(f'JV-Dataに接続できません（{type(exc).__name__}）') from None
    with db, db.cursor() as q:
        q.execute("""SELECT RACE_CODE, DATA_KUBUN, HASSO_JIKOKU, KYORI, SHUSSO_TOSU,
                     CORNER1, CORNER2, CORNER3, CORNER4, LAP_TIME1, LAP_TIME2, LAP_TIME3, ZENHAN_3F
                     FROM race_shosai WHERE RACE_CODE=%s""", (code,))
        races = q.fetchall()
        require(len(races) == 1, f'{code} のレース行は {len(races)} 件です。1件必要です')
        race = races[0]
        require(race['DATA_KUBUN'] == '7', f'{code} の確定成績が未登録です（DATA_KUBUN={race["DATA_KUBUN"]}）')
        q.execute("""SELECT RACE_CODE, DATA_KUBUN, UMABAN, BAMEI, IJO_KUBUN_CODE,
                     CORNER1_JUNI, CORNER2_JUNI, CORNER3_JUNI, CORNER4_JUNI
                     FROM umagoto_race_joho WHERE RACE_CODE=%s ORDER BY UMABAN""", (code,))
        return race, q.fetchall()


def validate_version(version, field, first):
    cells = version['cells']
    expected = {(int(n), b) for n in field for b in PACES}
    probs = {}
    for cell in cells:
        key = (cell['horse'], cell['pace'])
        p, count = cell['probability'], cell['samples']
        require(type(key[0]) is int and key in expected and key not in probs, f'展開が重複または不正です {key}')
        require(type(p) in (int, float) and 0 < p <= 1 and type(count) is int and count >= 0,
                f'展開の確率または標本数が不正です {key}')
        probs[key] = p
    require(probs.keys() == expected and math.isclose(math.fsum(probs.values()), 1, rel_tol=0, abs_tol=1e-12),
            '全馬×3区分の確率が不足、または合計が1ではありません')
    require(sum(r['samples'] for r in cells) == 1000 and
            list(probs) == sorted(probs, key=lambda k: (-probs[k], k[0], PACES.index(k[1]))),
            '標本数が1,000本でないか、確率・馬番・時計区分の順序が不正です')
    require(len(version['top']) == 3, '上位3案が必要です')
    for top, cell in zip(version['top'], cells[:3], strict=True):
        require(cell['samples'] > 0 and all(top[k] == cell[k] for k in ('horse', 'pace', 'probability', 'samples')),
                '上位3案の保存値が確率表と一致しません')
    representative = version['top'][0]['race']
    require(representative['horses'].keys() == field.keys() and representative['corners'][0] == first,
            '最有力展開の馬番または最初の角が不一致です')
    rank = version['rank']
    for c in ('3', '4'):
        require(rank[c].keys() == field.keys() and all(type(x) is int for x in rank[c].values())
                and sorted(rank[c].values()) == list(range(1, len(field) + 1)), f'{c}角予想が全頭の順位になっていません')
    for n, horse in representative['horses'].items():
        positions = horse['positions']
        shown = {x['corner']: x['rank'] for x in positions}
        require(len(positions) == len(shown) and shown[3] == rank['3'][n] and shown[4] == rank['4'][n],
                f'{n}番の予想順位と最有力展開の代表走が不一致です')
        require((shown[first] == 1) == (int(n) == cells[0]['horse']), '最有力展開の先頭と代表走が不一致です')
    return probs


def observations(pair, race, runners):
    code, field, first = pair['race'], pair['field'], pair['firstCorner']
    require(race['RACE_CODE'] == code and race['DATA_KUBUN'] == '7', f'{code} の確定成績が必要です')
    created = datetime.fromisoformat(pair['createdAt'])
    post = datetime.fromisoformat(pair['postTime'])
    actual_post = datetime.strptime(code[:8] + race['HASSO_JIKOKU'], '%Y%m%d%H%M').replace(tzinfo=JST)
    require(created.utcoffset() == post.utcoffset() == JST.utcoffset(None) and post.date() == actual_post.date()
            and created < min(post, actual_post), '発走前の固定記録であることを確認できません')
    corners = [int(race[f'CORNER{i}']) for i in (1, 2, 3, 4)]
    require(first in (1, 2, 3) and corners[0] == first and {3, 4} <= set(corners),
            f'コーナー不一致。予想は{first}角から、実測は{corners}')
    nums = set()
    rank = {str(i): {} for i in sorted({first, 3, 4})}
    for row in runners:
        n = str(int(row['UMABAN']))
        require(n not in nums and row['RACE_CODE'] == code and row['DATA_KUBUN'] == '7',
                f'{n}番の結果が重複、別レース、または未確定です')
        nums.add(n)
        flag = row['IJO_KUBUN_CODE'].strip()
        if flag in ('1', '2', '3'):  # 出走取消・発走除外・競走除外
            require(n not in field, f'{n}番は予想後に取消・除外されています')
            continue
        require(flag in ('0', '4', '5', '6', '7'), f'{n}番の異常区分が不明です {flag!r}')
        name = row['BAMEI'].strip()
        require(field.get(n) == name, f'{n}番の予想馬名 {field.get(n)} と実測馬名 {name} が異なります')
        # JV-Data の各馬の角別順位は最終周。競走中止でも記録が残れば含め、同順位も保持する。
        for c, values in rank.items():
            pos = int(row[f'CORNER{c}_JUNI'])
            require(1 <= pos <= len(field), f'{n}番の{c}角通過順位が欠測または範囲外です {pos}')
            values[n] = pos
    require(int(race['SHUSSO_TOSU']) == len(field) and rank['3'].keys() == field.keys(),
            f'出走馬不一致。事前 {list(field)}、実測 {list(rank["3"])}、確定頭数 {race["SHUSSO_TOSU"]}')
    leaders = {c: sorted(int(n) for n, r in values.items() if r == 1) for c, values in rank.items()}
    require(all(leaders.values()), '実測に先頭馬がいない角があります')
    laps = [int(race[f'LAP_TIME{i}']) for i in (1, 2, 3)]
    require(min(laps) > 0 and sum(laps) == int(race['ZENHAN_3F']),
            f'前半時計が欠測または不一致。各区間 {laps}、前半 {race["ZENHAN_3F"]}（0.1秒）')
    clock = sum(laps) / 10
    lo, hi = pair['cuts']
    require(0 < lo <= hi and math.isfinite(hi), '時計区分の境界が不正です')
    distance = int(race['KYORI'])
    require(distance >= 600, 'レース距離が不正です')
    return {'rank': rank, 'leaders': leaders, 'earlySeconds': clock, 'earlyMeters': 400 + (distance % 200 or 200),
            'pace': 'fast' if clock < lo else 'slow' if clock > hi else 'medium'}


def score(pair, race, runners):
    """実測を独立に渡し、最有力展開の全馬順位の差で比較する。確率の指標は勝敗に含めない。"""
    require(pair['schema'] == 'paddock.tahara-pair/v1' and re.fullmatch(r'[0-9]{16}', pair['race']),
            '事前記録の形式またはレースIDが不正です')
    require(pair['versions'].keys() == LABELS.keys(), 'AI単独と田原25%の両版が必要です')
    field, first = pair['field'], pair['firstCorner']
    require(len(field) >= 2 and all(re.fullmatch(r'[1-9]|1[0-8]', n) and name.strip() for n, name in field.items()),
            '事前記録の馬番・馬名に不備があります')
    actual = observations(pair, race, runners)
    front = actual['leaders'][str(first)]
    # regime.py と共通に、先頭が並列なら正解の確率を等分する。
    target = {(n, actual['pace']): 1 / len(front) for n in front}
    results = {}
    for key, version in pair['versions'].items():
        probs = validate_version(version, field, first)
        top = version['cells'][0]
        corners = {}
        total = 0
        for c in ('3', '4'):
            pred = version['rank'][c]
            delta = {n: pred[n] - actual['rank'][c][n] for n in field}
            error = sum(map(abs, delta.values()))
            total += error
            leader = next(int(n) for n in field if pred[n] == 1)
            corners[c] = {'rankError': delta, 'mae': error / len(field),
                          'leader': leader, 'leaderHit': leader in actual['leaders'][c]}
        results[key] = {
            'mae': total / (2 * len(field)), 'corners': corners,
            'topLeader': top['horse'], 'topLeaderHit': top['horse'] in front,
            'topPace': top['pace'], 'paceHit': top['pace'] == actual['pace'],
            'topHit': (top['horse'], top['pace']) in target,
            'brier': math.fsum((p - target.get(k, 0))**2 for k, p in probs.items()),
            'logLoss': -math.fsum(y * math.log(probs[k]) for k, y in target.items()),
        }
    diff = results['tahara25']['mae'] - results['ai']['mae']
    return {'schema': 'paddock.tahara-score/v1', 'race': pair['race'], 'pairSha256': pair.get('sha256'),
            'createdAt': pair['createdAt'], 'postTime': pair['postTime'], 'inputs': pair['inputs'],
            'field': field, 'firstCorner': first, 'cuts': pair['cuts'], 'actual': actual, 'versions': results,
            'maeWinner': 'ai' if diff > 0 else 'tahara25' if diff < 0 else 'tie'}


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('pair', type=Path, help='レースIDの保存フォルダで最新、個別のpair.jsonで指定版')
    ap.add_argument('--out', type=Path, required=True)
    a = ap.parse_args()
    try:
        latest = a.pair.is_dir()
        pair = latest_pair(a.pair) if latest else load_pair(a.pair)
        result = score(pair, *read_results(pair['race']))
        result['selection'] = 'latest' if latest else 'specified'
        payload = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + '\n'
        a.out.parent.mkdir(parents=True, exist_ok=True)
        with a.out.open('x', encoding='utf-8') as f:
            f.write(payload)
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, RuntimeError, OSError) as exc:
        ap.error(f'採点結果を保存できません。{exc}')
    for k, v in result['versions'].items():
        print(f"{LABELS[k]}　3角・4角の平均誤差 {v['mae']:.3f} 番手　ブライア {v['brier']:.4f}　対数損失 {v['logLoss']:.4f}")
    print(f"全馬の通過順位が近い方　{LABELS.get(result['maeWinner'], '同差')}　保存先 {a.out}")


if __name__ == '__main__':
    main()
