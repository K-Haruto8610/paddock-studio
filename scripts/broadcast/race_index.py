"""T4 手順2：模式図で測るレースの台帳 data/laps-broadcast/races.json（DB から。映像の URL は手で書いた下の表）。

  python -I scripts/broadcast/race_index.py        （DB に繋がる python で。schematic.py は docs/python-env.md の環境なら両方動く）

台帳の中身：レース名・日付・コース・距離・頭数・先頭のハロン（DB race_shosai.LAP_TIME、標識の名前付けと照合だけに使う）・
馬番ごとの馬名・枠・着順・4 角の順位（測定の妥当性の確認だけに使う）・映像の URL。
ラップはレース結果である。この台帳と測定値を、そのレース自身の特徴量・public/data・予想の生成経路に入れてはならない。
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'scripts' / 'laps'))
import official as o  # noqa: E402

OUT = ROOT / 'data' / 'laps-broadcast' / 'races.json'

# JRA 公式 YouTube（チャンネル UCj6AKkCWS6FJqf0o5wP45eQ）のレース映像。題「2026年 <レース>（GⅠ） | <勝ち馬> | JRA公式」、
# 投稿日 = 開催日を 2026-12-11 に確認。JC は指定の URL が非公開だったので同チャンネルの公開中の映像（validation.md）。
VIDEOS = {
    '2026022205010811': 'J5zJwHIeqzs',   # フェブラリーS
    '2026032907010611': 'geWJdmjKfrQ',   # 高松宮記念
    '2026040509020411': 'C6zVDMTyl-4',   # 大阪杯
    '2026041209020611': '2p4QVTY5BY0',   # 桜花賞
    '2026041906030811': 'FEP5Le5j6f4',   # 皐月賞
    '2026050308030411': 'VPnr3JCz-_s',   # 天皇賞（春）
    '2026051005020611': 'FIeqMzFTcNU',   # NHKマイルC
    '2026051705020811': 'h5BCySaPMVE',   # ヴィクトリアマイル
    '2026052405021011': 'b10T5yYp42U',   # オークス
    '2026053105021211': 'iFhlw1gOGo8',   # 日本ダービー
    '2026060705030211': 'GulzIeYpI2U',   # 安田記念
    '2026061409030411': 'dKOnRB3Y6Fg',   # 宝塚記念
    '2026092706040911': 'RSWe-RTYG6o',   # スプリンターズS
    '2026101808040711': 'P1D8Sjng20A',   # 秋華賞
    '2026102508040911': 'T8Fyxpn_S4M',   # 菊花賞
    '2026110105041111': '6k1RBwpVH-s',   # 天皇賞（秋）
    '2026111508050411': 'nLiT-yiFjhc',   # エリザベス女王杯
    '2026112208050611': 'KuaDhYUWo3I',   # マイルCS
    '2026112905050812': '4rN15H8vj4Y',   # ジャパンC（手順1）
    '2026120607040211': '3hYxEGPveuY',   # チャンピオンズC（手順1）
}


def num(s):
    s = str(s or '').strip()
    return int(s) if s.isdigit() and int(s) > 0 else None


def entry(code):
    r, hs = o.race_info(code)
    with o.db() as c, c.cursor() as q:
        q.execute('SELECT UMABAN,WAKUBAN,CORNER1_JUNI,CORNER2_JUNI,CORNER3_JUNI,CORNER4_JUNI FROM umagoto_race_joho WHERE RACE_CODE=%s',
                  (code,))
        extra = {int(x['UMABAN']): x for x in q.fetchall()}
    D = int(r['KYORI'])
    n_seg = -(-D // 200)
    lap = [int(r[f'LAP_TIME{i}']) / 10 for i in range(1, n_seg + 1)]
    surface = 'ダート' if int(r['TRACK_CODE']) >= 23 else '芝'
    going = int((r['DIRT_BABAJOTAI_CODE'] if surface == 'ダート' else r['SHIBA_BABAJOTAI_CODE']) or 0)
    horses = []
    for h in hs:
        if h['IJO_KUBUN_CODE'] in ('1', '2', '3'):     # 出走取消・発走除外・競走除外：走っていない（模式図に出ない）
            continue
        n = int(h['UMABAN'])
        e = extra[n]
        horses.append({'number': n, 'waku': int(e['WAKUBAN']), 'horse': h['BAMEI'].strip(), 'horse_id': h['KETTO_TOROKU_BANGO'],
                       'finish': num(h['KAKUTEI_CHAKUJUN']), 'abnormal': h['IJO_KUBUN_CODE'] != '0',
                       'corners': [num(e[f'CORNER{k}_JUNI']) for k in range(1, 5)]})
    return {'race_code': code,
            'race': f"第{int(r['JUSHO_KAIJI'])}回{r['KYOSOMEI_HONDAI'].strip()} ({o.GRADE.get(r['GRADE_CODE'], r['GRADE_CODE'])})",
            'date': f"{r['KAISAI_NEN']}-{r['KAISAI_GAPPI'][:2]}-{r['KAISAI_GAPPI'][2:]}",
            'course': f"{o.VENUE_JA[int(r['KEIBAJO_CODE'])]} {surface}{D}m・{o.GOING.get(going, '?')}",
            'venue': o.VENUE_JA[int(r['KEIBAJO_CODE'])], 'surface': surface, 'track_code': int(r['TRACK_CODE']), 'distance': D,
            'field': int(r['SHUSSO_TOSU']), 'leader_splits_200m': lap, 'leader_splits_source': 'DB race_shosai.LAP_TIME',
            'video_url': f'https://www.youtube.com/watch?v={VIDEOS[code]}', 'horses': horses}


PAST_RUNS = ROOT / 'data' / 'laps-broadcast' / 'past-runs.json'


def step3_videos():
    """手順3：過去走の台帳（past_runs.py index）で映像を引き当てた重賞（todo）とリステッド（listed_video）。
    リステッドは 2026-12-12 のオーナー決定（Issue #5）で GⅠ 出走馬の分も範囲に入った（それまでは JF 優先分だけ）。"""
    if not PAST_RUNS.exists():
        return {}
    d = json.loads(PAST_RUNS.read_text(encoding='utf-8'))
    return {e['race_code']: e['video_url'].rsplit('=', 1)[1] for e in d['races']
            if e['status'] in ('todo', 'listed_video')}


def main():
    VIDEOS.update({c: v for c, v in step3_videos().items() if c not in VIDEOS})
    out = {'note': 'T4 の台帳（scripts/broadcast/race_index.py が DB から生成）。手順2 の 20 レースと、手順3 で映像のある過去走'
                   '（past-runs.json の todo／リステッド）。先頭のハロン・着順・角の順位は測定値の名前付けと確認だけに使う。',
           'races': [entry(c) for c in VIDEOS]}
    for e in out['races']:
        assert e['field'] == len(e['horses']), e['race_code']
        if not all(9 < x < 16 for x in e['leader_splits_200m']):
            print('  先頭のハロンが 9〜16 秒の外:', e['race_code'], e['leader_splits_200m'])
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    for e in out['races']:
        print(e['race_code'], e['race'], e['course'], e['field'], len(e['leader_splits_200m']))


if __name__ == '__main__':
    main()
