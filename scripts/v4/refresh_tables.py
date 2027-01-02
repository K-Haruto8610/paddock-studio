"""K6 の履歴更新。--through は含める最終日、--out は新規の outputs 相当ディレクトリ。

K8 と同じ固定資産を読み、別の場所だけに書く。完成の印は最後の complete.json。
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from datetime import date, datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import check_tables  # noqa: E402

CUT = '20250601'
KEY = ['RACE_CODE', 'UMABAN']
FROZEN = Path('E:/horserace_yosou/paddock-studio/outputs/v4')
# K8 の係数、保存表の尺度、期間内推定値。更新先の値では代用しない。
SOURCES = {
    'b2_models.pkl': 'e526478875e810e8d90e5c0ce6316922fef3dde92707a95d1c9b37203b423cb0',
    'b2_kept_buckets.json': '320ce151f753d6326913ef1d933f872dbc580407fd2c7a53ccdb6b648ea65d2f',
    'figure.pkl': 'a2dea30f2d741f036bd26cff44995288b28765970be5de5ed032b7b299b4c374',
    'figure_b2.pkl': '1bd9aa1a2997dfeabd2567290e4faa3c9df5bd1a0b6032ab84b127b4ea3525af',
    'schema.json': '0692bccd7f399f5483f23cf0bfb91113eedf7355fd71e718368245e4433fb54c',
    'races.pkl': 'cdb8718d468fcd336819dcdbd6c358d5ec09b57d5bc2c4275842d9722023b4bc',
    'pace_expect.pkl': '4db4e2ec2c87626b2b1a5d7fd6761786d5eefb8068ca29f3124a7cb746b9af96',
}
FILES = ['f0-context/runs.pkl', 'v4/schema.json', *['v4/' + k + '.pkl' for k in check_tables.TABLES]]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def exclusive(through):
    day = date.fromisoformat(check_tables.target_day(through))
    before = (day + timedelta(days=1)).strftime('%Y%m%d')
    require(before >= CUT, '公開系の尺度を照合するため 2025-05-31 までの履歴が必要')
    return before


def verify_sources():
    for name, expected in SOURCES.items():
        require(digest(FROZEN / name) == expected, f'K8 固定資産の SHA-256 不一致 {name}')


@contextmanager
def binding(module, **changes):
    """専用の子プロセス内だけで、既存の一括処理の入出力と固定資産を指定する。"""
    old = {k: getattr(module, k) for k in changes}
    try:
        for k, value in changes.items():
            setattr(module, k, value)
        yield
    finally:
        for k, value in old.items():
            setattr(module, k, value)


def dated_select(query, args, before):
    # K0 の読取関数は年を SQL で、日を取得後に制限する。日も DB 側で制限する。
    head, sep, order = query.partition('ORDER BY')
    require(head.lstrip().startswith('SELECT ') and sep and 'FROM race_shosai r JOIN umagoto_race_joho' in head
            and args == (before_year(before),), '対象外の抽出 SQL または上限年')
    return head + 'AND CONCAT(r.KAISAI_NEN,r.KAISAI_GAPPI) < %s ORDER BY' + order, (*args, before)


def before_year(before):
    return (date.fromisoformat(before) - timedelta(days=1)).strftime('%Y')


def extract(fn, before, **kwargs):
    import pymysql
    from build_forecasts import settings
    require(settings.pymysql_kwargs.get('host', 'localhost') in ('localhost', '127.0.0.1', '::1'), 'DB はローカルのみ')

    class BeforeCursor(pymysql.cursors.DictCursor):
        def execute(self, query, args):
            return super().execute(*dated_select(query, args, before))

    with binding(pymysql.cursors, DictCursor=BeforeCursor):
        frame = fn(before, **kwargs)
    require(not frame.empty and frame.date.lt(before).all() and frame.date.eq(frame.RACE_CODE.str[:8]).all(),
            '抽出時点の不一致')
    return frame


def context(out, before):
    import context_index as ci
    x = extract(ci.load_runs, before, cache_dir=out.parent / 'f0-context')
    return dict(rows=len(x), last=x.date.max())


def ratings(out, before):
    import rating_index as ri
    x = ri.ratings(extract(ri.load_card_runs, before))
    x[KEY + ['rating_pre']].to_pickle(out / 'ratings.tmp')
    return dict(rows=len(x))


def base(out, before):
    import data as d
    src = extract(d.load, before)
    meta = json.loads((FROZEN / 'schema.json').read_bytes())['data_meta']
    require(meta['public_fit_end'] == d.PUBLIC_FIT_END == CUT, '体重補完の締切')
    done = set(src.loc[src.KAKUTEI_CHAKUJUN.between('01', '18'), 'RACE_CODE'])
    races, runs, rows = d.build(src.copy())
    require(races.index.is_unique and set(races.index) == done == set(runs.RACE_CODE)
            and not runs.duplicated(KEY).any() and not runs.duplicated(['horse', 'date']).any(),
            '確定競走と抽出キーの不一致')
    races, runs, info = d.extend(src, rows, races, runs)
    for key in ('impute_median_by_age_sex', 'impute_overall_median', 'impute_fit_end'):
        require(meta['body_weight'][key] == info['body_weight'][key], f'保存補完値と不一致 {key}')
    races.to_pickle(out / 'races.pkl')
    runs.to_pickle(out / 'base.tmp')
    return info


def join_base(out, before, info):
    import pandas as pd
    import data as d
    runs = pd.read_pickle(out / 'base.tmp')
    rt = pd.read_pickle(out / 'ratings.tmp')
    runs = runs.merge(rt, on=KEY, how='left', validate='1:1')[list(d.RUNS_SCHEMA)]
    races = pd.read_pickle(out / 'races.pkl')
    runs.to_pickle(out / 'runs.pkl')
    with binding(d, OUT=out):
        d.write_schema(races, runs, info, before)
    for name in ('ratings.tmp', 'base.tmp'):
        (out / name).unlink()
    return dict(races=len(races), rows=len(runs), last=runs.date.max())


def frozen_pack():
    import c_common as cc
    models = cc._main_pickle(FROZEN / 'b2_models.pkl')
    kept = json.loads((FROZEN / 'b2_kept_buckets.json').read_bytes())['kept']
    require(models['kept'] == kept and all(m.kept == kept for m in models['models'].values()), 'B2 の採用項目')
    return models


def pace(out, before):
    import pandas as pd
    import pace_expect as pe
    saved = pd.read_pickle(FROZEN / 'pace_expect.pkl')
    sc = frozen_pack()['models']['public'].scales
    require(saved.attrs['features'] == pe.pm.PACE_FEATURES and
            pe.PUBLIC_CUT == saved.attrs['fit_end']['public'] == sc.cut == CUT, 'ペースの尺度')
    runs, races = (pd.read_pickle(out / (k + '.pkl')) for k in ('runs', 'races'))
    tr = races.loc[races.date < CUT]
    require(list(tr.index) == list(sc.base_codes), 'ペース基準の競走')
    for keys, frozen in [(['venue', 'track', 'distance'], sc.norm_exact), (['surface', 'distance'], sc.norm_loose)]:
        norms = tr.groupby(keys).early3.median().to_dict()
        require(norms.keys() == frozen.keys() and all(v == frozen[k] or (pd.isna(v) and pd.isna(frozen[k]))
                                                       for k, v in norms.items()), f'コース標準 {keys}')
    # K8 と同じく推定器本体だけが未保存。旧表の締切後の共通全行で機械精度のまま比較する。
    source = pe.load_source(runs, races)
    fit = pe.fit_at(source, CUT, '00000000')
    prior = saved.loc[saved.date < before]
    require(prior.index.isin(races.index).all(), '旧ペース表の競走が欠落')
    tail = prior.index[prior.date >= CUT]
    if len(tail):
        pd.testing.assert_series_equal(prior.loc[tail, 'pe_public'], pe.predict(fit, tail),
                                       check_exact=True, check_names=False)
        pd.testing.assert_series_equal(prior.loc[tail, 'pace_public'], fit.feats.loc[tail, 'pace'],
                                       check_exact=True, check_names=False)
    result = prior.reindex(races.index)
    result['date'], result['complete'] = races.date, races.complete
    new = races.index.difference(prior.index)
    if len(new):
        require(len(tail) > 0, 'ペース推定の照合対象なし')
        result.loc[new, 'pe_public'] = pe.predict(fit, new)
        result.loc[new, 'pace_public'] = fit.feats.loc[new, 'pace']
        require(result.loc[new, 'pe_public'].notna().all(), '追加競走のペース欠測')
    result.attrs['max_source_date'] = source.max_source_date
    result.to_pickle(out / 'pace_expect.pkl')
    return dict(train=fit.train_races, compared=len(tail), added=len(new))


def figures(out, before, kind):
    import numpy as np
    import pandas as pd
    import figure_index as fi
    import figure_b2 as fb
    import c_common as cc
    runs, races = (pd.read_pickle(out / (k + '.pkl')) for k in ('runs', 'races'))
    context = pd.read_pickle(out.parent / 'f0-context/runs.pkl')
    require(context.attrs['before'] == before, '年齢群の締切')
    age = context[['RACE_CODE', 'ageg', 'RACE_BANGO']].drop_duplicates('RACE_CODE').set_index('RACE_CODE')
    data = fi.Data(runs, races, age)
    saved = pd.read_pickle(FROZEN / (kind + '.pkl'))
    pack = frozen_pack()
    models = pack['models']
    variants = fb.variants_by_system()
    if kind == 'figure':
        b1 = {}
        for s, (lo, cut) in fi.SYSTEMS.items():
            sc = deepcopy(models[s].scales)
            slopes = saved.attrs['pace_coefficients'][s]
            require(sc.coef['pace']['beta'].tolist() == slopes['pace'], f'{s} ペース係数')
            sc.coef = {k: {'beta': np.asarray(v)} for k, v in slopes.items()}
            params = saved.attrs['parameters'][s]
            require(all(v['obs_last_day'] < cut and v['obs_on_or_after_cut'] == 0
                        for v in params.values()), 'B1 の観測期限')
            b1[s] = fi.Model(s, lo, cut, sc, params)
        models = b1
        variants = {k: ('c', 'u', 'p') for k in models}
    else:
        require(kind == 'figure_b2' and saved.attrs['kept_buckets'] == pack['kept'], kind)
    results = {}
    for s, model in models.items():
        start, cut = fi.SYSTEMS[s]
        require(start == model.lo == model.scales.lo == saved.attrs['base_start'][s]
                and cut == model.cut == model.scales.cut == saved.attrs['fit_end'][s], f'{kind} {s} 期間')
        use = data.t.date < cut
        if start is not None:
            use &= data.t.date >= start
        require(np.array_equal(model.scales.base_codes, data.t.index[use].to_numpy()), f'{s} 尺度の対象戦')
        results[s] = model.apply(data, variants[s])
    fig = fi.to_frame(data, results, models)
    require(fig.columns.equals(saved.columns) and fig[KEY].equals(runs[KEY]), f'{kind} 列・キー')
    fig.attrs.update(saved.attrs, max_source_date=data.max_source_date)
    fig.to_pickle(out / (kind + '.pkl'))
    if kind == 'figure_b2':
        def fixed(path):
            require(path == out / 'b2_models.pkl', path)
            return pack
        with binding(cc, OUT4=out, OUT=out / 'c', _main_pickle=fixed), binding(fi, _DATA={'D': data}):
            ability = cc.ability_table(rebuild=True)
        require(ability[KEY].equals(runs[KEY]) and ability.attrs['fit_end'] == CUT, '能力表')
    return dict(rows=len(fig))


def transitions(out, before):
    import numpy as np
    import pandas as pd
    import transitions as tr
    meta = json.loads((FROZEN / 'schema.json').read_bytes())['transitions_meta']
    require(meta['fit_end'] == tr.FIT_END == CUT, '遷移表の尺度')
    widths = {int(k): v for k, v in meta['widths'].items()}
    require(set(widths) == {1, 2, 3, 4}, '角の尺度')
    norms = tr.mark_norms(pd.read_pickle(FROZEN / 'races.pkl'), CUT)
    rebuilt = tr.mark_norms(pd.read_pickle(out / 'races.pkl'), CUT)
    for x, y in zip(norms, rebuilt, strict=True):
        require(x.keys() == y.keys() and all(np.array_equal(a, b, equal_nan=True)
                for k in x for a, b in zip(x[k], y[k], strict=True)), '標識の尺度')
    with binding(tr, OUT=out, e2_widths=lambda *_: widths, mark_norms=lambda *_: norms), \
            binding(sys, argv=['transitions.py', '--today', before, '--check']):
        tr.main()
    m = json.loads((out / 'schema.json').read_bytes())['transitions_meta']
    require(m['today'] == before and m['check_start_states']['n_violations'] == 0
            and not m['check_history']['columns_changed_before_cut'] and m['check_allowlist_self_test']
            and not m['allowlist']['listed_but_absent'] and not m['allowlist']['reserved_absent']
            and {int(k): v for k, v in m['widths'].items()} == widths, '遷移表の検査')
    return dict(rows=m['rows'], races=m['races'])


def task(fn, *args):
    import pandas as pd
    pd.options.mode.string_storage = 'python'
    start = time.monotonic()
    print('start', fn.__name__, *args[2:3] if fn is figures else (), flush=True)
    result = fn(*args)
    seconds = round(time.monotonic() - start, 3)
    print('done', fn.__name__, seconds, 's', flush=True)
    return result, seconds


def build(folder, before):
    out = folder / 'v4'
    out.mkdir()
    times = {}
    with ProcessPoolExecutor(max_workers=3) as pool:
        history = pool.submit(task, context, out, before)
        rating = pool.submit(task, ratings, out, before)
        info, times['base'] = pool.submit(task, base, out, before).result()
        _, times['rating'] = rating.result()
        stats, times['join'] = task(join_base, out, before, info)
        context_stats, times['context'] = history.result()
        b1 = pool.submit(task, figures, out, before, 'figure')
        b2 = pool.submit(task, figures, out, before, 'figure_b2')
        pace_stats, times['pace'] = pool.submit(task, pace, out, before).result()
        _, times['figure'] = b1.result()
        trans = pool.submit(task, transitions, out, before)
        _, times['figure_b2_and_ability'] = b2.result()
        segments, times['transitions'] = trans.result()
    require(segments['races'] == stats['races'] and stats['last'] < before, '遷移表と走表')
    return dict(base=stats, context=context_stats, pace=pace_stats, transitions=segments, seconds=times)


def refresh(through, folder):
    start = time.monotonic()
    before = exclusive(through)
    folder = Path(folder).resolve()
    require(not folder.is_relative_to(FROZEN.parent.resolve()), '制作機の outputs には出力できません')
    require(__debug__, '既存処理の検査を使うため python -O は不可')
    verify_sources()
    folder.mkdir(parents=True, exist_ok=False)
    stats = build(folder, before)
    require(check_tables.check(before, folder / 'v4') == 0, 'check_tables 不一致')
    verify_sources()
    files = {key: digest(folder / key) for key in sorted(FILES)}
    record = dict(through=check_tables.target_day(through), before=before, files=files, sources=SOURCES,
                  code=digest(Path(__file__)), created=datetime.now().astimezone().isoformat(),
                  elapsed=round(time.monotonic() - start, 3), **stats)
    tmp = folder / 'complete.tmp'
    tmp.write_text(json.dumps(record, indent=2, allow_nan=False) + '\n', encoding='utf8')
    tmp.rename(folder / 'complete.json')
    return record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--through', required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args(argv)
    for key in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'NUMEXPR_NUM_THREADS',
                'BLIS_NUM_THREADS', 'POLARS_MAX_THREADS'):
        os.environ[key] = '1'
    os.environ['OMP_THREAD_LIMIT'] = '4'
    record = refresh(args.through, args.out)
    print('complete', record['base'], record['elapsed'], 's')


if __name__ == '__main__':
    main()
