"""対象日の前日までに DB で確定した JRA 平地の競走を、保存表の ID と照合する。

python -I scripts/v4/check_tables.py --today 2027-01-04 [--tables <outputs/v4>]
"""
import argparse
from collections import Counter
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from forecast_dates import card_day, year_for  # noqa: E402

TABLES = ('races', 'runs', 'pace_expect', 'figure', 'figure_b2', 'c/ability', 'transitions')


def confirmed(today_s):
    """K0 と同じく、確定着順 01〜18 が少なくとも 1 頭ある競走。出馬表だけの行は除く。"""
    year = year_for(card_day(today_s))
    import pymysql
    from build_forecasts import settings
    with pymysql.connect(**settings.pymysql_kwargs) as db, db.cursor() as q:
        q.execute("""SELECT DISTINCT r.RACE_CODE
          FROM race_shosai r JOIN umagoto_race_joho u USING(RACE_CODE)
          WHERE r.KAISAI_NEN BETWEEN '2020' AND %s AND CONCAT(r.KAISAI_NEN,r.KAISAI_GAPPI) < %s
          AND r.KEIBAJO_CODE BETWEEN '01' AND '10' AND r.TRACK_CODE BETWEEN '10' AND '29'
          AND u.KAKUTEI_CHAKUJUN BETWEEN '01' AND '18'""", (year, today_s))
        return {row[0] for row in q.fetchall()}


def table_ids(path, name, today_s):
    import pandas as pd
    frame = pd.read_pickle(path / (name + '.pkl'))
    if name in ('races', 'pace_expect'):
        frame = frame.reset_index()
        keys = ['RACE_CODE']
    else:
        keys = ['RACE_CODE', 'UMABAN']
        if name == 'transitions':
            keys.append('seg_no')
    if frame.date.isna().any() or frame.RACE_CODE.isna().any() or not frame.date.eq(frame.RACE_CODE.str[:8]).all():
        raise ValueError(f'{name} の日付・競走 ID が不正です')
    subset = frame.loc[frame.date < today_s, keys]
    if subset.isna().any().any() or subset.duplicated().any():
        raise ValueError(f'{name} のキーに欠損または重複があります')
    return set(subset.RACE_CODE)


def summary(codes):
    counts = Counter(code[:8] for code in codes)
    last = max(counts, default='なし')
    return f'最終日 {last}（{counts[last]} 戦）、計 {len(codes)} 戦'


def check(today_s, path):
    expected = confirmed(today_s)
    print(f'DB（{today_s} 未満） {summary(expected)}')
    if not expected:
        return 1
    failed = False
    for name in TABLES:
        try:
            actual = table_ids(path, name, today_s)
        except (OSError, KeyError, ValueError) as exc:
            print(f'{name} 読取エラー {exc}', file=sys.stderr)
            failed = True
            continue
        missing, extra = expected - actual, actual - expected
        print(f'{name} {summary(actual)}、不足 {len(missing)}、余分 {len(extra)}')
        for label, codes in [('不足', missing), ('余分', extra)]:
            if codes:
                failed = True
                print(f'{name} {label}（先頭 10 件）', *sorted(codes)[:10])
    return int(failed)


def target_day(value):
    day = value.replace('-', '')
    if value not in (day, f'{day[:4]}-{day[4:6]}-{day[6:]}'):
        raise ValueError(value)
    card_day(day)
    return day


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--today', type=target_day, required=True, help='予想対象日 YYYY-MM-DD または YYYYMMDD')
    ap.add_argument('--tables', type=Path, default=HERE.parents[1] / 'outputs' / 'v4')
    args = ap.parse_args(argv)
    return check(args.today, args.tables)


if __name__ == '__main__':
    sys.exit(main())
