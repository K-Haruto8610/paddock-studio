"""v4 フェーズ C：出馬表の経路（結果のまだ無いレースの発走前の列を作る。PR #2 の論点 P1、オーナーの回答「出馬表の経路を先に作る」）。

  python -I scripts/v4/c_card.py check   --today 20261130 --race 2026112905050811 [--race ...]   出走済みのレースの結果を消して作り、遷移表・能力表と照合
  python -I scripts/v4/c_card.py publish --today 20261130 [--K 400] [--seed 42]                  公開中の forecasts.json のレースを、出馬表のレースも含めて v4 で出す

遷移表・能力表（transitions.pkl・ability.pkl）は結果の出たレースしか持たない（DB の出馬表は SHUSSO_TOSU が 00 で、data.build の
頭数の条件で落ちる）。ここでは表を作り直さず、同じ関数を出馬表の行を足した走の表に当てて、そのレースの発走前の列だけを作る：
  1. 走の表：data.load（DB は読むだけ）の行のうち出馬表のレースの SHUSSO_TOSU を行の数に置き換え、data.build・data.extend・
     rating_index.ratings をそのまま通す（出馬表の行は結果が空なので、着順・時計・通過は欠け）
  2. 能力：公開系の B2 最終形（b2_models.pkl、凍結）を figure_index.Data に当てる（ability_table と同じ列）。観測前の予測平均なので、
     その走より前の走だけで決まる
  3. 予想のペース：pace_expect.fit_at（公開系の締切 2025-06-01 より前の全レースで学習、pe_public の tail と同じ）で予想
  4. 過去走の列：その馬たちの過去走のレースだけ transitions.build_rows を通し（最初の観測点の順位・秒差）、transitions.history
  5. 発走前の列の表：transitions.assemble の S0 の行と同じ列（STATIC・past_l*・能力の列）。attrs['race'] にレースの行
check は、出走済みのレースの結果の列（着順・時計・上がり・通過・ラップ・前半 3F・馬体重）を DB の行で空にしてから同じ手順で作り、
遷移表の S0 の行・能力表と一致するか確かめる（出馬表の経路が結果を読まないことと、表と同じ値を作ることの確認）。
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import c_common as cc  # noqa: E402
import data as dd  # noqa: E402
import figure_b2 as fb  # noqa: E402
import figure_index as fi  # noqa: E402
import pace_expect as pe  # noqa: E402
import rating_index as ri  # noqa: E402
import simulator as sm  # noqa: E402
import transitions as tr  # noqa: E402
from forecast_dates import card_day, card_mask, check_card, year_for  # noqa: E402

# DB の出馬表の行の値（2026112905050812 で確かめた形）
RESULT_COLS = {'KAKUTEI_CHAKUJUN': '00', 'SOHA_TIME': '0000', 'TIME_SA': '0000', 'KOHAN_3F': '000', 'BATAIJU': '', 'ZENHAN_3F': '000',
               **{f'CORNER{c}_JUNI': '00' for c in (1, 2, 3, 4)}, **{f'CORNER{c}': '0' for c in (1, 2, 3, 4)},
               **{f'KAKU_TSUKA_JUNI{c}': ' ' * 70 for c in (1, 2, 3, 4)}, **{f'LAP_TIME{i}': '000' for i in range(1, 26)}, 'SHUSSO_TOSU': '00'}


def card_codes(rows):
    """出馬表のレース（SHUSSO_TOSU が 00 で、着順が 1 頭も入っていない）。"""
    f = rows.groupby('RACE_CODE').agg(field=('SHUSSO_TOSU', 'first'), fin=('KAKUTEI_CHAKUJUN', lambda s: s.map(dd.number).fillna(0).max()))
    return f[(f.field.map(dd.number).fillna(0) == 0) & (f.fin == 0)].index.tolist()


def blank_results(rows, codes):
    """出走済みのレースを出馬表と同じ形にする（check 用）：結果の列を空、頭数を 00。"""
    rows = rows.copy()
    m = rows.RACE_CODE.isin(codes)
    for c, v in RESULT_COLS.items():
        rows.loc[m, c] = v
    return rows


GOING = {'未発表': '0', '良': '1', '稍重': '2', '重': '3', '不良': '4'}      # JV-Data 馬場状態コード


def run_tables(today_s, targets, blank, going):
    """対象の出馬表のレースの行を含む走の表とレースの表（data.main と同じ手順。対象のレースは頭数を行の数に置き換える）。
    DB には結果の入っていない出馬表のレースがほかにもある（中止の開催日、結果の未登録の日。2026-11-30 時点で 108 レース）。
    それらは data.build と同じく落とす（足すと、その馬の過去走の窓に結果の無い走が入り、表と値がずれる。check で確かめた）。
    going：対象のレースの馬場状態。{RACE_CODE: GOING のどれか} か、DB の値をそのまま使う 'db'。DB には当日に入るので、公開では必ず前者で
    渡す（'db' だと、作る時刻で予想が変わる。2026-12-14、阪神JF で確認）。"""
    day = card_day(today_s)
    if going != 'db':
        for code in targets:
            check_card(code, code[:8], today_s)
    all_rows = dd.load(today_s)
    if going != 'db':       # 公開：レース当日の他のレースの結果は入れない（発走の後に作っても前日までの情報になる）
        all_rows = all_rows[card_mask(all_rows.date, all_rows.RACE_CODE.isin(list(targets)), day)].reset_index(drop=True)
    done = all_rows[~all_rows.RACE_CODE.isin(list(targets)) & (all_rows.KAKUTEI_CHAKUJUN.map(dd.number) > 0)]
    through = str((done.KAISAI_NEN + done.KAISAI_GAPPI).max())      # 作った時点で DB にあった結果の最後の日
    if blank:
        all_rows = blank_results(all_rows, list(blank))
    if going != 'db':
        for code in targets:
            m = all_rows.RACE_CODE == code
            dirt = int(all_rows.loc[m, 'TRACK_CODE'].iloc[0]) >= 23
            all_rows.loc[m, 'DIRT_BABAJOTAI_CODE' if dirt else 'SHIBA_BABAJOTAI_CODE'] = GOING[going[code]]
    cards = [c for c in card_codes(all_rows) if c in set(targets)]
    for code in cards:
        m = all_rows.RACE_CODE == code
        all_rows.loc[m, 'SHUSSO_TOSU'] = f'{int(m.sum()):02d}'
    races, runs, rows = dd.build(all_rows.copy())
    races, runs, _ = dd.extend(all_rows, rows, races, runs)
    rr = ri.load_card_runs(today_s)
    rr = rr[rr.RACE_CODE.isin(all_rows.RACE_CODE)].reset_index(drop=True)
    if blank:
        rr.loc[rr.RACE_CODE.isin(list(blank)), 'KAKUTEI_CHAKUJUN'] = 0
    rt = ri.ratings(rr)
    runs = runs.merge(rt[['RACE_CODE', 'UMABAN', 'rating_pre']], on=['RACE_CODE', 'UMABAN'], how='left')
    runs = runs[list(dd.RUNS_SCHEMA)]
    races.attrs['resultsThrough'] = through
    return races, runs, cards


AGE_GROUP = {'11': 0, '12': 1, '13': 2, '14': 2}      # KYOSO_SHUBETSU_CODE：2 歳・3 歳・3 歳以上・4 歳以上。ほかのコードは止まる


def age_groups(day):
    """レースごとの年齢群とレース番号（figure_index.load_ageg と同じ形）。キャッシュは最近のレースを持たないので、毎回 DB から読む。"""
    import pymysql
    year = year_for(day)
    c = pymysql.connect(**dd.settings.pymysql_kwargs, cursorclass=pymysql.cursors.DictCursor)
    with c.cursor() as q:
        q.execute("""SELECT RACE_CODE, KYOSO_SHUBETSU_CODE s FROM race_shosai WHERE KAISAI_NEN BETWEEN '2020' AND %s
          AND KEIBAJO_CODE BETWEEN '01' AND '10' AND TRACK_CODE BETWEEN '10' AND '29'""", (year,))
        d = pd.DataFrame(q.fetchall()).drop_duplicates('RACE_CODE').set_index('RACE_CODE')
    c.close()
    return pd.DataFrame({'ageg': [AGE_GROUP[s.strip()] for s in d.s], 'RACE_BANGO': d.index.str[-2:].astype(float)}, index=d.index)


def ability_rows(runs, races, codes, day):
    """公開系の B2 最終形を当てた、対象レースの能力の列（c_common.ability_table と同じ定義。fast_actual は出馬表では 0）。"""
    mdl = cc._main_pickle(cc.OUT4 / 'b2_models.pkl')['models']['public']
    D = fi.Data(runs, races, age_groups(day))
    o = mdl.apply(D, ('p',))
    fig = fb.to_frame(D, {'public': o}, {'public': mdl})
    q = mdl.scales.quantities(D)
    _, Z = fb.covariates(D, mdl.thr, q['pace'])
    fast = np.empty(len(Z))
    fast[D.orig] = Z[:, 1]
    s = '_p_public'
    a = pd.DataFrame({'RACE_CODE': fig.RACE_CODE, 'UMABAN': fig.UMABAN.astype(int), 'figure_pre': fig['figure_pre' + s], 'figure_sd': fig['figure_sd' + s],
                      'n_obs': fig['n_obs_before' + s],
                      'ctx': fig['nofeat_ctx' + s], 'b_fast': fig['b_pre_fast_pace' + s], 'fast_actual': fast})
    a = a[a.RACE_CODE.isin(codes)].copy()
    a['fig_mean'] = a.figure_pre + a.ctx
    a['fig_pre_ctx'] = a.fig_mean - a.fast_actual * a.b_fast
    return a.set_index(['RACE_CODE', 'UMABAN'])


def pace_rows(runs, races, codes):
    """予想のペース（pe_public の tail と同じ：2025-06-01 より前の全レースで学習）。"""
    S = pe.load_source(runs, races)
    fit = pe.fit_at(S, pe.PUBLIC_CUT, '00000000')
    return pe.predict(fit, codes)


def history_rows(runs, races, codes):
    """対象レースの馬の過去走の列（transitions.history）。最初の観測点はその馬たちが走ったレースだけ build_rows で作る。"""
    horses = set(runs[runs.RACE_CODE.isin(codes)].horse)
    involved = set(runs[runs.horse.isin(horses)].RACE_CODE)
    sub = runs[runs.RACE_CODE.isin(involved)]
    widths = tr.e2_widths(runs, races, tr.FIT_END)
    norms = tr.mark_norms(races, tr.FIT_END)
    past = [c for c in races.index if c in involved and c not in set(codes)]
    t, rs, _ = tr.build_rows(sub, races, widths, norms, races_subset=past)
    first = t[t.seg_cat == 'S0'].set_index('run')[['first_rank_end', 'first_gap_end']]
    first = first[~first.index.duplicated()]
    h = tr.history(rs, first)
    h['RACE_CODE'], h['UMABAN'] = rs.RACE_CODE.to_numpy(), rs.UMABAN.astype(int).to_numpy()
    return h[h.RACE_CODE.isin(codes)].set_index(['RACE_CODE', 'UMABAN']), rs


def previous_distances(runs, races, horses, code):
    """出馬表と同じDBから前日までの直近走を引く。初出走だけ欠損。"""
    past = runs.loc[runs.horse.isin(horses) & (runs.date < code[:8]), ['horse', 'date', 'RACE_CODE']]
    last = past.sort_values('date').drop_duplicates('horse', keep='last')
    distances = last.set_index('horse').RACE_CODE.map(races.distance)
    if distances.isna().any():
        raise ValueError(f'{code}：前走距離が無い馬 {distances[distances.isna()].index.tolist()}')
    return horses.map(distances)


def fields(today_s, codes, blank=(), *, going, track_input=None):
    """{RACE_CODE: 発走前の列の表}（codes：DB に出馬表のあるレース）。"""
    races, runs, cards = run_tables(today_s, codes, blank, going)
    through = races.attrs['resultsThrough']
    missing = [c for c in codes if c not in cards]
    if missing:
        raise ValueError(f'出馬表（結果の無い行）が DB に無いレース：{missing}')
    ab = ability_rows(runs, races, codes, card_day(today_s))
    pace = pace_rows(runs, races, codes)
    hist, _ = history_rows(runs, races, codes)
    out = {}
    for code in codes:
        x = runs[runs.RACE_CODE == code].sort_values('UMABAN').reset_index(drop=True)
        key = pd.MultiIndex.from_arrays([[code] * len(x), x.UMABAN.astype(int)])
        f = pd.DataFrame({'RACE_CODE': code, 'UMABAN': x.UMABAN.astype(int)})
        for k, v in tr.RUN_COLS.items():
            f[k] = x[v].to_numpy()
        # 出馬表との照合専用。方策の入力には従来どおり騎手コードを使う。
        f['jockey_name'] = x.jockey_name.to_numpy()
        for k in tr.RACE_COLS:
            f[k] = races.loc[code, k]
        f['previous_distance'] = previous_distances(runs, races, x.horse, code)
        f['pace_expected'] = float(pace[code])
        h = hist.reindex(key)
        for c in h.columns:
            f[c] = h[c].to_numpy()
        a = ab.reindex(key)
        for c in ('fig_pre_ctx', 'b_fast', 'figure_sd', 'fig_mean', 'n_obs'):
            f[c] = a[c].to_numpy()
        f.attrs['race'] = races.loc[code]
        f.attrs['inputs'] = {'going': going if going == 'db' else going[code], 'resultsThrough': through}
        if track_input is not None:
            import track_load
            track_load.prepare(track_input, code, f, races, runs, pymysql_kwargs=dd.settings.pymysql_kwargs)
        out[code] = f
    return out


def overseas_first(today_s):
    """馬ごとの最初の海外の走の日（DB の JV-Data の海外の記録：KEIBAJO_CODE が英字、DATA_KUBUN B。着順の入った走、today より前）。
    outputs/v4/c/overseas_first.pkl に書く（Sim が読む。論点 P11 の規則）。地方の走（場コード 30〜）は数えない。"""
    import pymysql
    c = pymysql.connect(**dd.settings.pymysql_kwargs, cursorclass=pymysql.cursors.DictCursor)
    with c.cursor() as q:
        q.execute("""SELECT u.KETTO_TOROKU_BANGO h, MIN(CONCAT(r.KAISAI_NEN,r.KAISAI_GAPPI)) first FROM race_shosai r JOIN umagoto_race_joho u USING(RACE_CODE)
          WHERE r.KEIBAJO_CODE REGEXP '^[A-Z]' AND u.KAKUTEI_CHAKUJUN NOT IN ('00', '') AND CONCAT(r.KAISAI_NEN,r.KAISAI_GAPPI) < %s
          GROUP BY u.KETTO_TOROKU_BANGO""", (today_s,))
        o = pd.DataFrame(q.fetchall())
    c.close()
    s = pd.Series(o['first'].to_numpy(), index=o.h.str.strip().to_numpy(), name='first_overseas')
    s.to_pickle(cc.OUT / 'overseas_first.pkl')
    return s


def check(today_s, codes):
    """出走済みのレースの結果を消して出馬表の経路で作り、遷移表の S0 の行・能力表と比べる。"""
    got = fields(today_s, codes, blank=codes, going='db')
    t = cc.policy_table()
    ab = cc.ability_table().set_index(['RACE_CODE', 'UMABAN'])
    pace_tab = pd.read_pickle(cc.OUT4 / 'pace_expect.pkl').pe_public
    rep = {}
    for code in codes:
        f = got[code]
        ref = sm.field_rows(t, code)
        cols = [c for c in sm.STATIC + [f'past_l{c}' for c in (1, 2, 3, 4)] if c not in ('figure_sd',)]
        diff = {}
        for c in cols:
            a, b = f[c].to_numpy(), ref[c].to_numpy()
            if a.dtype.kind in 'fiu' or b.dtype.kind in 'fiu':
                a, b = a.astype(float), b.astype(float)
                ok = np.isclose(a, b, rtol=1e-4, atol=1e-4, equal_nan=True)
            else:
                ok = a.astype(str) == b.astype(str)
            if not ok.all():
                diff[c] = {'card': a[~ok].tolist()[:4], 'table': b[~ok].tolist()[:4]}
        key = pd.MultiIndex.from_arrays([[code] * len(f), f.UMABAN])
        for c in ('fig_pre_ctx', 'b_fast', 'figure_sd'):
            b = ab[c].reindex(key).to_numpy(float)
            ok = np.isclose(f[c].to_numpy(float), b, rtol=1e-5, atol=1e-6, equal_nan=True)
            if not ok.all():
                diff[c] = {'card': f[c].to_numpy()[~ok].tolist()[:4], 'table': b[~ok].tolist()[:4]}
        rep[code] = {'rows': len(f), 'columns_checked': len(cols) + 3, 'pace_card': float(f.pace_expected.iloc[0]), 'pace_table': float(pace_tab.get(code, np.nan)),
                     'mismatch': diff}
        print(code, json.dumps(rep[code], ensure_ascii=False, default=str), flush=True)
    return rep


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['check', 'publish'])
    ap.add_argument('--today', required=True)
    ap.add_argument('--race', action='append', default=[])
    ap.add_argument('--K', type=int, default=400)
    ap.add_argument('--seed', type=int, default=42)
    ap.add_argument('--out', default=str(cc.OUT / 'public'))
    ap.add_argument('--forecasts', help='forecasts.json to take the races from (required for publish)')
    ap.add_argument('--v20-pace', help='v2.0 pace_forecasts.json of the same races: its last3 race mean is the P2 prior of the leader late clock (required for publish)')
    ap.add_argument('--what-if', action='store_true', help='write separate K=1000 indexes')
    ap.add_argument('--going', choices=list(GOING), help='publish：出馬表のレースの馬場状態（1 レースずつ作る）。発走前に発表が無ければ 未発表')
    ap.add_argument('--blank-results', action='store_true', help='発走後に作り直すとき：対象レースの結果を消して、発走前の出馬表の経路で作る')
    ap.add_argument('--regimes', help='publish：展開別予想のモデル（models/regime/regime-model.json）。出馬表のレースに展開別予想を付ける（2026-12-15 決定で全レースに適用）')
    ap.add_argument('--tahara-pair', action='store_true', help='登録した金曜の盤面で発走前の2版を別保存')
    ap.add_argument('--tahara-stage', type=Path, help='当日の照合が済むまで比較を仮置きする場所')
    ap.add_argument('--track-input', type=Path, help='当日の発走前に取得した同一保存版の track-input.json')
    a = ap.parse_args()
    if a.tahara_stage and not a.tahara_pair:
        ap.error('--tahara-stage には --tahara-pair が必要です')
    if a.what_if and a.K != 1000:
        ap.error('--what-if requires --K 1000')
    if a.cmd == 'publish' and not a.v20_pace:
        ap.error('publish requires --v20-pace (P2)')
    if a.cmd == 'publish' and not a.forecasts:
        ap.error('publish requires --forecasts')
    if a.cmd == 'publish' and not a.regimes:
        ap.error('publish requires --regimes（展開別予想のモデル）')
    t0 = time.time()
    if a.cmd == 'check':
        if not a.race:
            ap.error('check requires --race')
        rep = check(a.today, a.race)
        (cc.OUT / 'card_check.json').write_text(json.dumps(rep, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
        bad = [c for c, r in rep.items() if r['mismatch']]
        print('MISMATCH' if bad else 'ok', *bad, f'{time.time() - t0:.0f}s')
        sys.exit(1 if bad else 0)
    fpath = Path(a.forecasts)
    fc = json.loads(fpath.read_text(encoding='utf-8'))
    if a.blank_results:
        race, = fc['races']
        check_card(race['id'], race['date'], a.today)
    ov = overseas_first(a.today)
    print('horses with overseas runs', len(ov), flush=True)
    sim = sm.Sim('pub', a.seed)
    sim.late_prior = sm.late_prior_from(a.v20_pace)      # 論点 P2
    print('P2 prior', sim.late_prior.round(2).to_dict(), 'late fit', sim.pace.late, flush=True)
    have = set(sim.t.RACE_CODE.unique())
    # 結果が遷移表に入ったレースも、--blank-results なら結果を消して出馬表の経路で作る（遷移表の行は使わない。展開別予想と入力の記録が付く）
    want = [r['id'] for r in fc['races'] if r['id'] not in have or a.blank_results]
    if want and (len(want) != 1 or not a.going):
        ap.error(f'出馬表のレースは 1 つずつ、--going を付けて作る：{want}')
    if a.track_input and (not a.blank_results or len(want) != 1 or len(fc['races']) != 1):
        ap.error('当日馬場には結果を伏せた出馬表1件が必要です')
    fl = fields(a.today, want, blank=want if a.blank_results else (), going={want[0]: a.going},
                track_input=a.track_input) if want else {}
    if a.tahara_pair and (not a.blank_results or len(want) != 1 or len(fc['races']) != 1):
        ap.error('事前比較には結果を伏せた出馬表1件が必要です')
    if a.tahara_pair:
        from tahara_pair import check_field, record
        code = want[0]
        card_path = cc.ROOT / 'data/entries' / f'{code}.json'
        card = json.loads(card_path.read_bytes())
        check_field([h for h in card['horses'] if h['status'] == 'entered'],
                    list(fl[code].itertuples(index=False)), fc['races'][0]['horses'])
    print('card fields', {k: len(v) for k, v in fl.items()}, f'{time.time() - t0:.0f}s', flush=True)
    pace, skipped = sm.publish(sim, a.K, a.seed, Path(a.out), forecasts_path=fpath, fields=fl, what_if=a.what_if,
                               regime_model=a.regimes)
    if a.tahara_pair:
        from regime_card import generate
        path = record(sim, code, fl[code], a.regimes, generate=generate, out_dir=Path(a.out),
                      source_path=cc.ROOT / 'data/tahara' / f'{code}.json',
                      card_path=card_path, archive=a.tahara_stage or cc.ROOT / 'outputs/tahara-pairs')
        if path is not None:
            print('比較を仮保存' if a.tahara_stage else '発走前比較を保存', path, flush=True)
        elif a.tahara_stage:
            # record が比較外と判定したときだけ、生成失敗と区別して親に伝える。
            folder = a.tahara_stage / code
            folder.mkdir(parents=True)
            (folder / 'ai-only').touch()
    print('published', len(pace['races']), 'races; skipped', skipped, f'{time.time() - t0:.0f}s')


if __name__ == '__main__':
    main()
