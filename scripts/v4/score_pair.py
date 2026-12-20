"""発走前に固定した2版をJV-Dataの確定通過順・前半時計で採点する。予想生成からは呼ばない。"""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pair_metrics import LABELS, latest_pair, load_pair, require, score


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
