"""T4 手順3：出走馬の過去走の台帳 data/laps-broadcast/past-runs.json（Issue #5、2026-12-11 のオーナー決定）。

  python -I scripts/broadcast/past_runs.py index <youtube 一覧.txt>   （DB に繋がる python で）
  python -I scripts/broadcast/past_runs.py report                      （JF 優先分の「映像が無いレース」一覧を docs に書く）

対象の馬：
  - jf2026：12/13 阪神JF の出走 18 頭（オーナー指定、最優先）
  - gi2026：2026 年 GⅠ 20 レース（races.json）の出走馬
対象の走り：2025-01-01 以降の JRA（場コード 01〜10）の走り。出走取消・発走除外・競走除外は走っていないので除く。
映像：JRA 公式 YouTube（チャンネル UCj6AKkCWS6FJqf0o5wP45eQ）の一覧（yt-dlp --flat-playlist、言語 ja）から、
  題「<年>年 <レース名>（<格>） | <勝ち馬> | JRA公式」を年・勝ち馬・格で引き当てる。引き当てた ID は台帳に書く。

ラップはレース結果である。この台帳と測定値を、そのレース自身の特徴量・public/data・予想の生成経路に入れてはならない。
予想に使うときは、対象レースより前の日付の走りだけを使う（runs は日付順）。
"""
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'scripts' / 'laps'))
sys.stdout.reconfigure(encoding='utf-8')

RACES = ROOT / 'data' / 'laps-broadcast' / 'races.json'
OUT = ROOT / 'data' / 'laps-broadcast' / 'past-runs.json'
YT_INDEX = ROOT / 'data' / 'laps-broadcast' / 'youtube-race-videos.tsv'
DOC = ROOT / 'docs' / 'laps-broadcast' / 'step3-jf-no-video.md'
SINCE = '2025'

JF2026 = ('イモージェン、コスモハナミズキ、サルーミアモール、シティオブドリーム、シルバーウィル、ジーティーマイカ、タプティ、'
          'タンタフェリチア、ビップヴィーナス、フェリチタ、プルヴィナル、ラプチュラス、ラムラベイ、リサナウト、ルークウォーム、'
          'レイクイーン、ローズサルーテ、ワンダフルワールド').split('、')

GRADE = {'A': 'GⅠ', 'B': 'GⅡ', 'C': 'GⅢ', 'D': '重賞', 'L': 'L', 'E': '特別', 'F': 'J・GⅠ', 'G': 'J・GⅡ', 'H': 'J・GⅢ', ' ': '一般', '': '一般'}
GRADED = {'A', 'B', 'C', 'D'}             # 重賞（オーナー決定の測定範囲「重賞 209」）
JOKEN = {'701': '新馬', '702': '未出走', '703': '未勝利', '005': '1勝クラス', '010': '2勝クラス', '016': '3勝クラス', '999': 'オープン'}
TITLE = re.compile(r'^(\d{4})年 (.+?)[（(](GⅠ|GⅡ|GⅢ|L|J・GⅠ|J・GⅡ|J・GⅢ)[）)]\s*[|｜]\s*(.+?)\s*[|｜]\s*JRA公式$')
YT_GRADE = {'GⅠ': 'A', 'GⅡ': 'B', 'GⅢ': 'C', 'L': 'L', 'J・GⅠ': 'F', 'J・GⅡ': 'G', 'J・GⅢ': 'H'}


def norm(s):
    return re.sub(r'\s+', '', s or '')


def read_youtube(path):
    """yt-dlp の一覧（id|title|duration）からレース映像だけを取る。"""
    out = []
    for line in Path(path).read_text(encoding='utf-8').splitlines():
        parts = line.split('|')
        if len(parts) < 3:
            continue
        vid, dur, title = parts[0], parts[-1], '|'.join(parts[1:-1]).strip()
        m = TITLE.match(title)
        if not m or int(m.group(1)) < 2025:
            continue
        out.append({'id': vid, 'year': m.group(1), 'name': m.group(2).strip(), 'grade': YT_GRADE[m.group(3)],
                    'winner': norm(m.group(4)), 'duration': dur, 'title': title})
    return out


def db_runs(horse_ids):
    import official as o
    ph = ','.join(['%s'] * len(horse_ids))
    with o.db() as c, c.cursor() as q:
        q.execute(f"""SELECT u.KETTO_TOROKU_BANGO hid, TRIM(u.BAMEI) bamei, u.RACE_CODE code, u.UMABAN, u.IJO_KUBUN_CODE ijo,
                       u.KAKUTEI_CHAKUJUN fin
                      FROM umagoto_race_joho u
                      WHERE u.KETTO_TOROKU_BANGO IN ({ph}) AND u.RACE_CODE >= %s
                        AND SUBSTRING(u.RACE_CODE, 9, 2) BETWEEN '01' AND '10'""", (*horse_ids, SINCE))
        rows = q.fetchall()
        codes = sorted({r['code'] for r in rows})
        ph2 = ','.join(['%s'] * len(codes))
        q.execute(f"""SELECT RACE_CODE,KAISAI_NEN,KAISAI_GAPPI,KEIBAJO_CODE,RACE_BANGO,KYOSOMEI_HONDAI,GRADE_CODE,KYORI,TRACK_CODE,
                       SHUSSO_TOSU,KYOSO_JOKEN_CODE_2SAI,KYOSO_JOKEN_CODE_3SAI,KYOSO_JOKEN_CODE_4SAI,KYOSO_JOKEN_CODE_5SAI_IJO,
                       KYOSO_JOKEN_CODE_SAIJAKUNEN
                      FROM race_shosai WHERE RACE_CODE IN ({ph2}) AND DATA_KUBUN='7'""", codes)   # 9 = 中止・順延の元の番組
        info = {r['RACE_CODE']: r for r in q.fetchall()}
        q.execute(f"""SELECT RACE_CODE, TRIM(BAMEI) bamei FROM umagoto_race_joho
                      WHERE RACE_CODE IN ({ph2}) AND KAKUTEI_CHAKUJUN='01'""", codes)
        winners = defaultdict(list)
        for r in q.fetchall():
            winners[r['RACE_CODE']].append(r['bamei'])
    return rows, info, winners, o.VENUE_JA


def race_entry(code, r, winners, venue_ja):
    tc = int(r['TRACK_CODE'])
    surface = '障害' if tc >= 51 else ('ダート' if tc >= 23 else '芝')
    joken = r['KYOSO_JOKEN_CODE_SAIJAKUNEN'] or ''
    g = (r['GRADE_CODE'] or '').strip()
    name = (r['KYOSOMEI_HONDAI'] or '').strip() or JOKEN.get(joken, joken)
    return {'race_code': code, 'date': f"{r['KAISAI_NEN']}-{r['KAISAI_GAPPI'][:2]}-{r['KAISAI_GAPPI'][2:]}",
            'venue': venue_ja[int(r['KEIBAJO_CODE'])], 'race_no': int(r['RACE_BANGO']), 'race': name,
            'grade': GRADE.get(g, g), 'grade_code': g, 'class': JOKEN.get(joken, joken),
            'course': f"{surface}{int(r['KYORI'])}m", 'field': int(r['SHUSSO_TOSU']), 'winner': winners.get(code, [])}


def match_video(e, yt):
    """年・勝ち馬・格で引き当てる。勝ち馬が同じ年に同じ格を 2 度勝っていればレース名の重なりで選ぶ。"""
    year = e['date'][:4]
    win = {norm(w) for w in e['winner']}
    cands = [v for v in yt if v['year'] == year and v['grade'] == e['grade_code']
             and any(w in set(v['winner'].split('・')) for w in win)]    # 同着は「A・B」
    if len(cands) > 1:
        nm = norm(e['race'])
        cands = [v for v in cands if nm[:4] in norm(v['name']) or norm(v['name'])[:4] in nm] or cands
    return cands[0] if len(cands) == 1 else None


def cmd_index(yt_path):
    import official as o
    led = json.loads(RACES.read_text(encoding='utf-8'))
    measured = {r['race_code'] for r in led['races']}
    gi_horses = {}
    for r in led['races']:
        for h in r['horses']:
            gi_horses.setdefault(h['horse_id'], h['horse'])
    with o.db() as c, c.cursor() as q:
        jf = {}
        for n in JF2026:
            q.execute('SELECT DISTINCT KETTO_TOROKU_BANGO hid FROM umagoto_race_joho WHERE TRIM(BAMEI)=%s', (n,))
            ids = [x['hid'] for x in q.fetchall()]
            assert len(ids) == 1, (n, ids)
            jf[ids[0]] = n
    yt = read_youtube(yt_path)
    YT_INDEX.write_text('id\tyear\tgrade\tname\twinner\tduration\ttitle\n' + ''.join(
        f"{v['id']}\t{v['year']}\t{v['grade']}\t{v['name']}\t{v['winner']}\t{v['duration']}\t{v['title']}\n" for v in yt),
        encoding='utf-8')
    all_ids = sorted(set(gi_horses) | set(jf))
    rows, info, winners, venue_ja = db_runs(all_ids)
    races = {}
    runs = defaultdict(list)
    for x in rows:
        if x['ijo'] in ('1', '2', '3') or x['code'] not in info:   # 出走取消・発走除外・競走除外、中止・順延の元の番組：走っていない
            continue
        code = x['code']
        if code not in races:
            e = race_entry(code, info[code], winners, venue_ja)
            v = match_video(e, yt)
            e['video_url'] = f"https://www.youtube.com/watch?v={v['id']}" if v else None
            e['video_title'] = v['title'] if v else None
            if code in measured:
                e['status'] = 'measured_step2'
            elif e['grade_code'] in GRADED:
                e['status'] = 'todo' if v else 'graded_no_video'
            elif v:
                e['status'] = 'listed_video'      # L で映像あり：重賞 209 の範囲外。JF 優先分だけ測る（step3 の報告に記す）
            else:
                e['status'] = 'no_video'
            e['targets'] = []
            races[code] = e
        runs[x['hid']].append(code)
        races[code]['targets'].append({'horse_id': x['hid'], 'horse': x['bamei'], 'number': int(x['UMABAN'])})
    horses = []
    for hid in all_ids:
        groups = (['jf2026'] if hid in jf else []) + (['gi2026'] if hid in gi_horses else [])
        cs = sorted(runs.get(hid, []), key=lambda c: (races[c]['date'], c))
        horses.append({'horse_id': hid, 'horse': jf.get(hid) or gi_horses[hid], 'groups': groups,
                       'runs': [{'race_code': c, 'date': races[c]['date'], 'status': races[c]['status']} for c in cs]})
    for e in races.values():
        e['priority'] = 'jf2026' if any(t['horse_id'] in jf for t in e['targets']) else 'gi2026'
    out = {'note': 'T4 手順3 の台帳（scripts/broadcast/past_runs.py index が DB と JRA 公式 YouTube の一覧から生成）。'
                   '走りは 2025-01-01 以降の JRA の走り、出走取消・発走除外・競走除外を除く。ラップはレース結果で、当該レースの特徴量に使わない。',
           'db_last_race_code': max(info), 'youtube_listing': YT_INDEX.name,
           'races': sorted(races.values(), key=lambda e: (e['date'], e['race_code'])), 'horses': horses}
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    st = defaultdict(lambda: defaultdict(int))
    for e in races.values():
        st[e['priority']][e['status']] += 1
    for p, d in st.items():
        print(p, dict(d))
    print('races', len(races), 'horses', len(horses), 'youtube race videos', len(yt))


def cmd_report():
    d = json.loads(OUT.read_text(encoding='utf-8'))
    races = {e['race_code']: e for e in d['races']}
    jf = sorted((h for h in d['horses'] if 'jf2026' in h['groups']), key=lambda h: JF2026.index(h['horse']))   # オーナーの並び
    L = ['# T4 手順3：阪神JF 出走 18 頭の過去走で、映像が無く測れないレース（Issue #5、2026-12-11）', '',
         '`scripts/broadcast/past_runs.py report` の生成物。台帳は `data/laps-broadcast/past-runs.json`。',
         f"DB の最終レース {d['db_last_race_code']}。映像の有無は JRA 公式 YouTube の一覧（2026-12-11 取得、"
         f"`data/laps-broadcast/{d['youtube_listing']}`）で、題の年・格・勝ち馬で引き当てた。", '',
         '状態：`no_video` = 公式 YouTube にレース映像が無い（オーナーが入手先を探す対象）、`todo` = 重賞で映像あり（測る）、'
         '`listed_video` = リステッドで映像あり（重賞 209 の範囲外だが JF 優先分として測る）、`measured_step2` = 手順2 で測定済み。', '',
         '## 1. 映像が無いレース（オーナーが入手先を探す対象）', '',
         '| レースコード | 日付 | 場 | R | レース名 | 条件 | コース | 頭数 | 対象馬（馬番） |', '|---|---|---|---|---|---|---|---|---|']
    nv = sorted({c for h in jf for r in h['runs'] if r['status'] == 'no_video' for c in [r['race_code']]},
                key=lambda c: (races[c]['date'], c))
    jf_ids = {h['horse_id'] for h in jf}
    for c in nv:
        e = races[c]
        tg = '、'.join(f"{t['horse']}（{t['number']}）" for t in e['targets'] if t['horse_id'] in jf_ids)
        cls = e['class'] if e['grade'] in ('一般', '特別') else f"{e['grade']}・{e['class']}"
        L.append(f"| {c} | {e['date']} | {e['venue']} | {e['race_no']} | {e['race']} | {cls} | {e['course']} | {e['field']} | {tg} |")
    L += ['', f'計 {len(nv)} レース。', '', '## 2. 馬ごとの被覆（映像のある走り／全走）', '',
          '| 馬 | 全走 | 映像あり | 映像なし | 走り（日付順、◯ = 映像あり） |', '|---|---|---|---|---|']
    tot = [0, 0]
    for h in jf:
        n = len(h['runs'])
        ok = sum(r['status'] != 'no_video' for r in h['runs'])
        tot[0] += n
        tot[1] += ok
        seq = ' → '.join(f"{'◯' if r['status'] != 'no_video' else '×'}{r['date'][5:]} {races[r['race_code']]['race']}" for r in h['runs'])
        L.append(f"| {h['horse']} | {n} | {ok} | {n - ok} | {seq} |")
    L += ['', f'合計 {tot[0]} 走、映像あり {tot[1]}（{tot[1] / max(tot[0], 1):.0%}）。', '',
          '## 3. 映像があり測るレース（JF 優先分）', '', '| レースコード | 日付 | レース名 | 格 | 状態 | 対象馬 | 映像 |', '|---|---|---|---|---|---|---|']
    mv = sorted({r['race_code'] for h in jf for r in h['runs'] if r['status'] != 'no_video'}, key=lambda c: (races[c]['date'], c))
    for c in mv:
        e = races[c]
        tg = '、'.join(t['horse'] for t in e['targets'] if t['horse_id'] in jf_ids)
        L.append(f"| {c} | {e['date']} | {e['race']} | {e['grade']} | {e['status']} | {tg} | {e['video_url']} |")
    DOC.write_text('\n'.join(L) + '\n', encoding='utf-8')
    print(DOC, len(nv), 'no-video races;', len(mv), 'with video')


if __name__ == '__main__':
    if sys.argv[1] == 'index':
        cmd_index(sys.argv[2])
    elif sys.argv[1] == 'report':
        cmd_report()
