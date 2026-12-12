"""JRA『各馬ラップタイムデータ』PDF → 構造化 JSON（AGENT_TASKS T1 / Issue #3）。

  python -I scripts/laps/official.py fetch RACE_CODE          PDF を outputs/laps-official/pdf/ に保存（git 外）
  python -I scripts/laps/official.py train                    照合済み参考 JSON と PDF から数字の字形表を作る
  python -I scripts/laps/official.py read RACE_CODE [--templates-from RACE_CODE ...]
                                                              PDF を読み、照合し、data/laps-official/RACE_CODE.json に書く
  python -I scripts/laps/official.py ingest RACE_CODE         fetch + read
  python -I scripts/laps/official.py compare-reference        data/ の JSON と references/laps-official/ の参考 JSON を突き合わせる

PDF は 300 dpi の画像 1 枚だけでテキスト層が無い（2026-11-29 / 12-06 の 2 本で確認）。OCR エンジンは入れず、表の格子を検出し、
セルの数字を字形の最近傍で読む。字形表は Muse の照合済み参考 JSON（references/laps-official/）をラベルにして学習する。
馬名は画像から読まず、DB（umagoto_race_joho）の馬番 → 馬名で付ける。

ラップはレース結果である。この経路の出力を、そのレース自身の特徴量・public/data・予想の生成経路に入れてはならない。
出力先 data/laps-official/ はどの生成経路からも読まれていない（2026-12-09 時点、grep で確認）。
"""
import argparse
import hashlib
import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE.parent))
sys.stdout.reconfigure(encoding='utf-8')

OUT = ROOT / 'data' / 'laps-official'
PDF_DIR = ROOT / 'outputs' / 'laps-official' / 'pdf'
REF_DIR = ROOT / 'references' / 'laps-official'
GLYPHS = HERE / 'glyphs.npz'
URL = 'https://www.jra.go.jp/datafile/seiseki/laptime/{year}/lap_{year}-{kai:02d}{venue}{nichi:02d}_{race:02d}.pdf'
VENUES = {1: 'sapporo', 2: 'hakodate', 3: 'fukushima', 4: 'niigata', 5: 'tokyo', 6: 'nakayama', 7: 'chukyo', 8: 'kyoto',
          9: 'hanshin', 10: 'kokura'}
VENUE_JA = {1: '札幌', 2: '函館', 3: '福島', 4: '新潟', 5: '東京', 6: '中山', 7: '中京', 8: '京都', 9: '阪神', 10: '小倉'}
GOING = {1: '良', 2: '稍重', 3: '重', 4: '不良'}
GRADE = {'A': 'GI', 'B': 'GII', 'C': 'GIII', 'D': 'L'}
# 参考 JSON（Muse 照合済み）。学習ラベルと照合の両方に使う
REFERENCES = {'2026112905050812': 'jra-lap-20261129.json', '2026120607040211': 'jra-lap-20261206.json'}
TAIL = ['total_time', 'first_3f_sec', 'pass_1000m', 'last_4f_sec', 'last_3f_sec', 'last_2f_sec',
        'top_speed_first_half_kmh', 'top_speed_second_half_kmh']
GLYPH_W, GLYPH_H = 14, 20


# ------------------------------------------------------------------------------------------------ DB
def db():
    import pymysql
    from build_forecasts import settings
    return pymysql.connect(**settings.pymysql_kwargs, cursorclass=pymysql.cursors.DictCursor)


def race_info(code):
    with db() as c, c.cursor() as q:
        q.execute("""SELECT RACE_CODE,KAISAI_NEN,KAISAI_GAPPI,KEIBAJO_CODE,KAISAI_KAI,KAISAI_NICHIME,RACE_BANGO,KYOSOMEI_HONDAI,
                     JUSHO_KAIJI,GRADE_CODE,KYORI,TRACK_CODE,TENKO_CODE,SHIBA_BABAJOTAI_CODE,DIRT_BABAJOTAI_CODE,HASSO_JIKOKU,
                     SHUSSO_TOSU,""" + ','.join(f'LAP_TIME{i}' for i in range(1, 26)) + """
                     FROM race_shosai WHERE RACE_CODE=%s""", (code,))
        r = q.fetchone()
        q.execute("""SELECT UMABAN,BAMEI,KETTO_TOROKU_BANGO,TOZAI_SHOZOKU_CODE,IJO_KUBUN_CODE,KAKUTEI_CHAKUJUN,SOHA_TIME,KOHAN_3F,
                     KOHAN_4F FROM umagoto_race_joho WHERE RACE_CODE=%s ORDER BY UMABAN""", (code,))
        horses = q.fetchall()
    if r is None:
        raise SystemExit(f'{code}: race_shosai に無い')
    return r, horses


def pdf_url(r):
    return URL.format(year=int(r['KAISAI_NEN']), kai=int(r['KAISAI_KAI']), venue=VENUES[int(r['KEIBAJO_CODE'])],
                      nichi=int(r['KAISAI_NICHIME']), race=int(r['RACE_BANGO']))


def pdf_path(code):
    return PDF_DIR / f'{code}.pdf'


def fetch(code):
    r, _ = race_info(code)
    url = pdf_url(r)
    PDF_DIR.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={'User-Agent': 'paddock-studio-laps/1.0'})
    with urllib.request.urlopen(req, timeout=60) as res:
        if res.status != 200 or 'pdf' not in res.headers.get('Content-Type', ''):
            raise SystemExit(f'{code}: {url} → {res.status} {res.headers.get("Content-Type")}（未公表の可能性）')
        body = res.read()
    pdf_path(code).write_bytes(body)
    print(f'{code}: {url} → {pdf_path(code)} ({len(body):,} bytes)')
    return url


# ------------------------------------------------------------------------------------------------ 画像と格子
def page_image(path):
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(str(path))
    if len(pdf) < 1:
        raise SystemExit(f'{path}: ページが無い')
    objs = [o for o in pdf[0].get_objects() if o.type == 3]
    if len(objs) == 1:   # 埋め込み画像（300 dpi）をそのまま使う
        img = objs[0].get_bitmap(render=False).to_pil().convert('RGB')
    else:
        img = pdf[0].render(scale=300 / 72).to_pil().convert('RGB')
    if img.size[0] < img.size[1]:
        raise SystemExit(f'{path}: 横向きのページを想定している')
    return np.asarray(img.resize((3508, 2480)) if img.size != (3508, 2480) else img).astype(np.int16)


def runs(mask, gap=1):
    """True の連続区間 [(start, end_inclusive)]。gap 以下の途切れはつなぐ。"""
    idx = np.where(mask)[0]
    out = []
    for i in idx:
        if out and i - out[-1][1] <= gap + 1:
            out[-1][1] = i
        else:
            out.append([i, i])
    return [(a, b) for a, b in out]


def line_peaks(score, thr, off):
    out = []
    for a, b in runs(score > thr, gap=3):
        seg = score[a:b + 1]
        out.append((int(a + np.argmax(seg)) + off, float(seg.max())))
    return out


def green_mask(a):
    return (a[:, :, 1] > a[:, :, 0] + 40) & (a.mean(2) < 140)


def grid(a):
    """各馬の表：列の境界 xs、行の境界 ys、ハロンタイム欄の箱。"""
    H, W, _ = a.shape
    g = a.mean(2)
    gm = green_mask(a)
    wide = [(s, e) for s, e in runs(gm.sum(1) > W * 0.3, gap=6) if e - s > 20]
    if len(wide) < 2:
        raise SystemExit('見出しの緑帯が見つからない（様式が変わった可能性）')
    head, halon = wide[0], wide[-1]
    body_top = head[1] + 1
    # 縦線：本文で左右 4px より暗い画素の割合
    d = 4
    b = g[body_top + 5: body_top + 1400]
    vx = (b[:, d:-d] < np.minimum(b[:, :-2 * d], b[:, 2 * d:]) - 3).mean(0)
    xs = [x for x, s in line_peaks(vx, 0.55, d)]
    # 着順 | 馬番 | 馬名 の境界は罫線が薄いので、見出し上段の緑の切れ目で取る
    top_band = gm[head[0] + 5: head[0] + 40].mean(0) > 0.5
    segs = [s for s in runs(top_band) if s[1] - s[0] > 30]
    left = [segs[0][1] + 2, segs[1][1] + 2]
    xs = sorted(set([xs[0]] + left + [x for x in xs if x > left[1] + 40]))
    # 横線
    b = g[body_top - 10: halon[0] - 5, xs[0] + 10: xs[-1] - 10]
    hy = (b[d:-d] < np.minimum(b[:-2 * d], b[2 * d:]) - 3).mean(1)
    ys = [y for y, s in line_peaks(hy, 0.45, body_top - 10 + d)]
    pitch = float(np.median(np.diff([body_top] + ys)))
    good = [body_top] + [y for y in ys if abs((y - body_top) / pitch - round((y - body_top) / pitch)) < 0.12]
    nrow = int(round((good[-2 if good[-1] > good[-2] + pitch * 1.3 else -1] - body_top) / pitch))
    rows = [(int(body_top + k * pitch), int(body_top + (k + 1) * pitch)) for k in range(nrow)]
    # ハロンタイム欄：緑の見出しの各箱
    hb = gm[halon[0] + 4: halon[0] + 9].mean(0) > 0.5   # 見出しの上端（文字の無い帯）
    boxes = [(s, e) for s, e in runs(hb) if e - s > 100]
    return dict(xs=xs, rows=rows, pitch=pitch, halon=(halon[1] + 2, halon[1] + 2 + int(pitch * 1.9)), boxes=boxes)


# ------------------------------------------------------------------------------------------------ 字形
def cell_mask(a, x0, x1, y0, y1, inset=7):
    c = a[y0 + inset: y1 - inset, x0 + inset: x1 - inset]
    edge = np.concatenate([c[:3].reshape(-1, 3), c[-3:].reshape(-1, 3), c[:, :3].reshape(-1, 3), c[:, -3:].reshape(-1, 3)])
    bg = np.median(edge, 0)
    dist = np.abs(c - bg).sum(2)
    return dist > 150


def text_lines(m):
    """セル内の文字行（縦の射影で分ける）。[(y0, y1)]"""
    return [(s, e) for s, e in runs(m.any(1), gap=2) if e - s >= 3]


def glyphs(m):
    """1 行の字形を左から。各字形 = (x0, x1, y0, y1)。"""
    lh = m.shape[0]
    digit_w = 0.72 * lh   # 数字 1 字の幅の目安（行の高さ比、2026-11-29 / 12-06 の PDF で 0.6〜0.75）
    spans = []
    for s, e in runs(m.any(0), gap=0):
        w = e - s + 1
        n = int(round(w / digit_w)) if w > 1.35 * digit_w else 1
        if n > 1:   # 接した数字（例 "64"）：等分点の近くで縦の画素数が最小の列で切る
            col = m[:, s:e + 1].sum(0)
            cuts = [s]
            for k in range(1, n):
                c = int(k * w / n)
                lo, hi = max(1, c - int(digit_w * 0.3)), min(w - 1, c + int(digit_w * 0.3))
                cuts.append(s + lo + int(np.argmin(col[lo:hi])))
            cuts.append(e + 1)
            spans += [(cuts[i], cuts[i + 1] - 1) for i in range(n)]
        else:
            spans.append((s, e))
    out = []
    for s, e in spans:
        ys = np.where(m[:, s:e + 1].any(1))[0]
        if len(ys):
            out.append((s, e, int(ys[0]), int(ys[-1])))
    return out


def feature(m, box, line_h):
    x0, x1, y0, y1 = box
    sub = m[y0:y1 + 1, x0:x1 + 1].astype(np.float32)
    img = Image.fromarray((sub * 255).astype(np.uint8)).resize((GLYPH_W, GLYPH_H), Image.BILINEAR)
    v = np.asarray(img, np.float32).ravel() / 255
    h = (y1 - y0 + 1) / line_h
    w = (x1 - x0 + 1) / line_h
    mid = ((y0 + y1) / 2) / line_h
    return np.concatenate([v, [h * 4, w * 4, mid * 4]])


def read_cell(a, x0, x1, y0, y1, lines='first'):
    m = cell_mask(a, x0, x1, y0, y1)
    tl = text_lines(m)
    if not tl:
        return []
    if lines == 'first':      # 速度欄：数値の行だけ（下の km/h は除く）
        tl = [max(tl[:2], key=lambda t: t[1] - t[0])] if len(tl) > 1 and tl[0][1] - tl[0][0] < 8 else [tl[0]]
    out = []
    for ly0, ly1 in tl:
        sub = m[ly0:ly1 + 1]
        lh = ly1 - ly0 + 1
        out.append([feature(sub, g, lh) for g in glyphs(sub)])
    return out


# ------------------------------------------------------------------------------------------------ 表の読み取り
def layout(a, distance):
    gr = grid(a)
    xs = gr['xs']
    cols = list(zip(xs[:-1], xs[1:]))
    nseg = int(np.ceil(distance / 200))
    # 列：着順, 馬番, 馬名, 区間 × nseg, 空き列 ×k, 末尾 8 列
    if len(cols) < 3 + nseg + 8:
        raise SystemExit(f'列が足りない：{len(cols)} 列（区間 {nseg} を想定）')
    seg_cols = cols[3: 3 + nseg]
    tail_cols = cols[-8:]
    return gr, cols[0], cols[1], seg_cols, tail_cols


def cells(a, distance):
    """(field, row, col_index, glyph-features per line) のリスト。field は着順/馬番/区間/末尾の各欄。"""
    gr, c_fin, c_num, seg_cols, tail_cols = layout(a, distance)
    out = []
    for r, (y0, y1) in enumerate(gr['rows']):
        fin = read_cell(a, *c_fin, y0, y1)
        if not fin or not fin[0]:
            continue   # 空行
        out.append(('finish', r, 0, fin[0]))
        out.append(('number', r, 0, read_cell(a, *c_num, y0, y1)[0]))
        for k, c in enumerate(seg_cols):
            out.append(('seg', r, k, read_cell(a, *c, y0, y1)[0]))
        for k, c in enumerate(tail_cols):
            out.append((TAIL[k], r, k, read_cell(a, *c, y0, y1)[0]))
    y0, y1 = gr['halon']
    for k, (bx0, bx1) in enumerate(gr['boxes']):
        lines = read_cell(a, bx0, bx1, y0, y1, lines='all')
        if not lines:
            continue
        out.append(('halon', -1, k, lines[0]))   # 下段の累計は読まない（区間の和で足りる）
    return out


def labels_from_reference(ref):
    """参考 JSON から、cells() と同じ並びのラベル文字列。"""
    lab = {}
    fmt = lambda v: f'{v:.1f}' if isinstance(v, (int, float)) else str(v)
    for i, h in enumerate(ref['horses']):
        lab[('finish', i, 0)] = str(h['finish'])
        lab[('number', i, 0)] = str(h['number'])
        for k, v in enumerate(h['segments_200m_sec']):
            lab[('seg', i, k)] = fmt(v)
        for k, f in enumerate(TAIL):
            lab[(f, i, k)] = fmt(h[f])
    for k, v in enumerate(ref['official_leader_splits_200m']):
        lab[('halon', -1, k)] = fmt(v)
    return lab


def ref_race_code(ref_file):
    return {v: k for k, v in REFERENCES.items()}[ref_file]


def train(codes=None, out=GLYPHS):
    X, Y, src = [], [], []
    codes = codes or list(REFERENCES)
    for code in codes:
        ref = json.loads((REF_DIR / REFERENCES[code]).read_text(encoding='utf-8'))
        r, _ = race_info(code)
        a = page_image(pdf_path(code))
        lab = labels_from_reference(ref)
        miss = 0
        for field, row, k, feats in cells(a, int(r['KYORI'])):
            s = lab.get((field, row, k))   # 表の行 = 参考 JSON の着順順（空行は末尾）
            if s is None or len(s) != len(feats):
                miss += 1
                continue
            for ch, f in zip(s, feats):
                X.append(f)
                Y.append(ch)
                src.append(code)
        print(f'{code}: {len(Y)} 字形（ラベルと字数が合わないセル {miss}）')
    np.savez_compressed(out, X=np.array(X, np.float32), Y=np.array(Y), src=np.array(src))
    return out


class Reader:
    def __init__(self, path=GLYPHS, exclude=None):
        z = np.load(path)
        keep = np.ones(len(z['Y']), bool) if exclude is None else z['src'] != exclude
        self.X, self.Y = z['X'][keep], z['Y'][keep]

    def read(self, feats):
        s, worst = '', 0.0
        for f in feats:
            d = np.sqrt(((self.X - f) ** 2).sum(1))
            i = int(np.argmin(d))
            other = d[self.Y != self.Y[i]].min()
            s += str(self.Y[i])
            worst = max(worst, float(d[i] / max(other, 1e-6)))   # 1 に近いほど曖昧
        return s, worst


# ------------------------------------------------------------------------------------------------ 値と照合
def to_sec(s):
    if ':' in s:
        m, x = s.split(':')
        return int(m) * 60 + float(x)
    return float(s)


def fmt_time(t):
    return f'{int(t // 60)}:{t % 60:04.1f}'


def db_time(s):
    s = str(s or '').strip()
    if not s.isdigit() or int(s) == 0:
        return None
    v = int(s)
    return v // 1000 * 60 + (v % 1000) / 10


def read_race(code, reader):
    r, db_horses = race_info(code)
    dist = int(r['KYORI'])
    a = page_image(pdf_path(code))
    raw = {}
    amb = []
    for field, row, k, feats in cells(a, dist):
        s, w = reader.read(feats)
        raw[(field, row, k)] = s
        if w > 0.8:
            amb.append(dict(field=field, row=row, col=k, text=s, ratio=round(w, 3)))
    rows = sorted({row for (f, row, k) in raw if row >= 0})
    nseg = int(np.ceil(dist / 200))
    by_num = {int(h['UMABAN']): h for h in db_horses}
    horses = []
    for row in rows:
        num = int(raw[('number', row, 0)])
        h = dict(finish=int(raw[('finish', row, 0)]), number=num,
                 horse=(by_num.get(num) or {}).get('BAMEI', '').strip() or None,
                 horse_id=(by_num.get(num) or {}).get('KETTO_TOROKU_BANGO'),
                 foreign=(by_num.get(num) or {}).get('TOZAI_SHOZOKU_CODE') == '4',
                 segments_200m_sec=[float(raw[('seg', row, k)]) for k in range(nseg)])
        for k, f in enumerate(TAIL):
            s = raw[(f, row, k)]
            h[f] = s if f in ('total_time', 'pass_1000m') else float(s)
        horses.append(h)
    halon = [float(raw[('halon', -1, k)]) for k in range(nseg) if ('halon', -1, k) in raw]
    surface = 'ダート' if int(r['TRACK_CODE']) >= 23 else '芝'
    going_code = int((r['DIRT_BABAJOTAI_CODE'] if surface == 'ダート' else r['SHIBA_BABAJOTAI_CODE']) or 0)
    t = r['HASSO_JIKOKU']
    race = dict(
        race_code=code,
        race=f"第{int(r['JUSHO_KAIJI'])}回{r['KYOSOMEI_HONDAI'].strip()} ({GRADE.get(r['GRADE_CODE'], r['GRADE_CODE'])})",
        date=f"{r['KAISAI_NEN']}-{r['KAISAI_GAPPI'][:2]}-{r['KAISAI_GAPPI'][2:]}",
        course=f"{VENUE_JA[int(r['KEIBAJO_CODE'])]} {surface}{dist}m・{GOING.get(going_code, '?')}",
        venue=VENUE_JA[int(r['KEIBAJO_CODE'])], surface=surface, distance=dist, going=GOING.get(going_code),
        start=f'{t[:2]}:{t[2:]}',
        source_pdf=pdf_url(r),
        source_pdf_sha256=hashlib.sha256(pdf_path(code).read_bytes()).hexdigest(),
        source_note=('JRA『各馬ラップタイムデータ』。走破タイム・上がり3ハロン・ハロンタイムは公式記録、その他の区間タイムと最高速度は'
                     'トラッキングシステムに基づく参考値で誤差を含む（PDF の注記）。2ページ目の位置マップは数値化していない。'
                     '馬名・horse_id・foreign は DB（umagoto_race_joho）の馬番から付けた。数値は PDF 画像から字形照合で読んだ。'),
        segment_note=(f'segments_200m_sec[0] は {dist % 200} m 区間' if dist % 200 else 'segments_200m_sec は 200 m 刻み'),
        official_leader_splits_200m=halon,
        horses=horses,
        extracted_by='scripts/laps/official.py',
        extracted_at=datetime.now(timezone.utc).isoformat(timespec='seconds'),
    )
    return race, check(race, r, db_horses), amb


def check(race, r, db_horses):
    """照合。ずれは直さず、そのまま並べて返す。"""
    issues = []
    dist = race['distance']
    nseg = int(np.ceil(dist / 200))
    starters = [h for h in db_horses if str(h['IJO_KUBUN_CODE']).strip() in ('', '0')]
    if len(race['horses']) != len(starters):
        issues.append(f"頭数：PDF {len(race['horses'])} / DB 出走 {len(starters)}")
    nums = sorted(h['number'] for h in race['horses'])
    if nums != sorted(int(h['UMABAN']) for h in starters):
        issues.append(f'馬番の集合が DB と違う：{nums}')
    by_num = {int(h['UMABAN']): h for h in db_horses}
    result = dict(horses=[], segment_rounding_limit_sec=round(0.05 * nseg, 2))
    for h in race['horses']:
        seg = h['segments_200m_sec']
        tot = to_sec(h['total_time'])
        s = round(sum(seg), 1)
        last3 = round(sum(seg[-3:]), 1)
        last2 = round(sum(seg[-2:]), 1)
        last4 = round(sum(seg[-4:]), 1)
        first3 = round(sum(seg[:3]), 1) if dist % 200 == 0 else None
        p1000 = round(sum(seg[:5]), 1) if dist % 200 == 0 else None
        d = by_num.get(h['number']) or {}
        row = dict(number=h['number'], finish=h['finish'], seg_sum=s, sum_minus_total=round(s - tot, 1),
                   last3_from_segs=last3, last3_official=h['last_3f_sec'], last2_from_segs=last2, last4_from_segs=last4,
                   db_finish=int(d['KAKUTEI_CHAKUJUN']) if str(d.get('KAKUTEI_CHAKUJUN', '')).strip().isdigit() else None,
                   db_total=db_time(d.get('SOHA_TIME')),
                   db_last3=(int(d['KOHAN_3F']) / 10 if str(d.get('KOHAN_3F', '')).strip().isdigit() and int(d['KOHAN_3F']) else None))
        if len(seg) != nseg:
            issues.append(f"{h['number']}番：区間数 {len(seg)}（{nseg} のはず）")
        if abs(s - tot) > result['segment_rounding_limit_sec'] + 1e-9:
            issues.append(f"{h['number']}番：区間合計 {s} と走破 {h['total_time']} の差 {s - tot:+.1f} が丸めの範囲を超える")
        if abs(last3 - h['last_3f_sec']) > 0.15 + 1e-9:
            issues.append(f"{h['number']}番：区間からの上がり3F {last3} と公式 {h['last_3f_sec']}")
        if abs(last2 - h['last_2f_sec']) > 0.1 + 1e-9:
            issues.append(f"{h['number']}番：区間からの上がり2F {last2} と表 {h['last_2f_sec']}")
        if abs(last4 - h['last_4f_sec']) > 0.2 + 1e-9:
            issues.append(f"{h['number']}番：区間からの上がり4F {last4} と表 {h['last_4f_sec']}")
        if first3 is not None and abs(first3 - h['first_3f_sec']) > 0.15 + 1e-9:
            issues.append(f"{h['number']}番：区間からの前半3F {first3} と表 {h['first_3f_sec']}")
        if p1000 is not None and abs(p1000 - to_sec(h['pass_1000m'])) > 0.25 + 1e-9:
            issues.append(f"{h['number']}番：区間からの1000m通過 {p1000} と表 {h['pass_1000m']}")
        if row['db_finish'] is not None and row['db_finish'] != h['finish']:
            issues.append(f"{h['number']}番：着順 PDF {h['finish']} / DB {row['db_finish']}")
        if row['db_total'] is not None and abs(row['db_total'] - tot) > 1e-9:
            issues.append(f"{h['number']}番：走破 PDF {h['total_time']} / DB {fmt_time(row['db_total'])}")
        if row['db_last3'] is not None and abs(row['db_last3'] - h['last_3f_sec']) > 1e-9:
            issues.append(f"{h['number']}番：上がり3F PDF {h['last_3f_sec']} / DB {row['db_last3']}")
        if not h['horse']:
            issues.append(f"{h['number']}番：DB に馬名が無い")
        result['horses'].append(row)
    db_lap = [int(r[f'LAP_TIME{i}']) / 10 for i in range(1, nseg + 1) if str(r[f'LAP_TIME{i}']).strip().isdigit()]
    result['leader_splits_pdf'] = race['official_leader_splits_200m']
    result['leader_splits_db'] = db_lap
    if db_lap and db_lap != race['official_leader_splits_200m']:
        issues.append(f"ハロンタイム PDF {race['official_leader_splits_200m']} / DB {db_lap}")
    winner = min(race['horses'], key=lambda h: (h['finish'], to_sec(h['total_time'])))
    if abs(round(sum(race['official_leader_splits_200m']), 1) - to_sec(winner['total_time'])) > 1e-9:
        issues.append(f"ハロンタイム合計 {sum(race['official_leader_splits_200m']):.1f} と勝ち時計 {winner['total_time']}")
    result['issues'] = issues
    result['db_result_available'] = any(x['db_total'] for x in result['horses'])
    return result


def write(race, chk, amb):
    OUT.mkdir(parents=True, exist_ok=True)
    race = dict(race, verification=dict(issues=chk['issues'], db_result_available=chk['db_result_available'],
                                        ambiguous_glyph_cells=amb,
                                        segment_rounding_limit_sec=chk['segment_rounding_limit_sec'],
                                        per_horse=chk['horses']))
    p = OUT / f"{race['race_code']}.json"
    p.write_text(json.dumps(race, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    index()
    return p


def index():
    items = []
    for p in sorted(OUT.glob('[0-9]*.json')):
        d = json.loads(p.read_text(encoding='utf-8'))
        items.append(dict(race_code=d['race_code'], date=d['date'], race=d['race'], course=d['course'], file=p.name,
                          horses=len(d['horses']), segments=len(d['official_leader_splits_200m']),
                          issues=len(d['verification']['issues'])))
    (OUT / 'index.json').write_text(json.dumps(dict(
        note='JRA 各馬ラップ（公式 PDF からの取り込み）。レース結果なので、そのレース自身の特徴量・public/data・予想の生成経路に入れない。',
        races=items), ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


def compare_reference():
    worst = 0
    for code, f in REFERENCES.items():
        p = OUT / f'{code}.json'
        if not p.exists():
            print(f'{code}: data に無い')
            continue
        mine = json.loads(p.read_text(encoding='utf-8'))
        ref = json.loads((REF_DIR / f).read_text(encoding='utf-8'))
        diffs = []
        if mine['official_leader_splits_200m'] != ref['official_leader_splits_200m']:
            diffs.append(('halon', mine['official_leader_splits_200m'], ref['official_leader_splits_200m']))
        rm = {h['number']: h for h in ref['horses']}
        for h in mine['horses']:
            g = rm.get(h['number'])
            if g is None:
                diffs.append((h['number'], 'not in reference', None))
                continue
            for k in ['finish', 'horse', 'foreign', 'segments_200m_sec'] + TAIL:
                if h[k] != g[k]:
                    diffs.append((h['number'], k, (h[k], g[k])))
        if len(mine['horses']) != len(ref['horses']):
            diffs.append(('count', len(mine['horses']), len(ref['horses'])))
        cells = len(ref['horses']) * (len(ref['horses'][0]['segments_200m_sec']) + len(TAIL) + 2) + len(ref['official_leader_splits_200m'])
        print(f'{code}（{f}）：{cells} セル中 不一致 {len(diffs)}')
        for d in diffs:
            print('   ', d)
        worst = max(worst, len(diffs))
    return worst


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['fetch', 'train', 'read', 'ingest', 'compare-reference', 'crossval'])
    ap.add_argument('race_code', nargs='?')
    a = ap.parse_args()
    if a.cmd == 'fetch':
        fetch(a.race_code)
    elif a.cmd == 'train':
        train()
    elif a.cmd in ('read', 'ingest'):
        if a.cmd == 'ingest' or not pdf_path(a.race_code).exists():
            fetch(a.race_code)
        race, chk, amb = read_race(a.race_code, Reader())
        p = write(race, chk, amb)
        print(f'{p}: {len(race["horses"])} 頭 × {len(race["official_leader_splits_200m"])} 区間、照合の問題 {len(chk["issues"])}、曖昧な字形 {len(amb)}')
        for s in chk['issues']:
            print('  ', s)
    elif a.cmd == 'compare-reference':
        compare_reference()
    elif a.cmd == 'crossval':
        # 片方のレースだけで学習した字形表で、もう片方を読む（字形表の汎化の確認）
        for code in REFERENCES:
            other = [c for c in REFERENCES if c != code]
            path = ROOT / 'outputs' / 'laps-official' / f'glyphs_without_{code}.npz'
            train(other, out=path)
            race, chk, amb = read_race(code, Reader(path))
            ref = json.loads((REF_DIR / REFERENCES[code]).read_text(encoding='utf-8'))
            lab = labels_from_reference(ref)
            got = labels_from_reference(dict(horses=sorted(race['horses'], key=lambda h: h['finish']),
                                             official_leader_splits_200m=race['official_leader_splits_200m']))
            # horse は DB 由来なので比べない
            bad = [(k, got.get(k), v) for k, v in lab.items() if got.get(k) != v]
            print(f'{code}：他レースの字形だけで読んだ不一致 {len(bad)} / {len(lab)} セル、照合の問題 {len(chk["issues"])}、曖昧 {len(amb)}')
            for b in bad[:20]:
                print('   ', b)


if __name__ == '__main__':
    main()
