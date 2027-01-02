"""K6 制作機用。K8 と更新先を全行、列順、型、配列内の欠測まで突き合わせる。"""
import argparse
import hashlib
import json
from pathlib import Path
import time

import numpy as np
import pandas as pd

REFERENCE = 'f8f7d212531c1ade6fdda0c5a21ddd2f11392f62321181f2de5a20dd0374bf92'
LIMIT = 1e-9


def sha(path):
    with path.open('rb') as src:
        return hashlib.file_digest(src, 'sha256').hexdigest()


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def compare(name, a, b):
    need(not a.empty and a.columns.is_unique and a.index.is_unique, name + ' 空または重複')
    pd.testing.assert_index_equal(a.index, b.index, exact=True)
    # 列名 Index の文字列格納方式（Arrow / Python）はデータ列の型と分ける。
    need(a.columns.names == b.columns.names and list(a.columns) == list(b.columns), name + ' 列順')
    need(a.dtypes.equals(b.dtypes), name + ' 列型')
    keys = ['RACE_CODE', 'UMABAN']
    if name == 'v4/transitions.pkl':
        keys.append('seg_no')
    if name in ('v4/races.pkl', 'v4/pace_expect.pkl'):
        need(a.index.name == 'RACE_CODE' and not a.index.hasnans, name + ' 競走キー')
    else:
        need(not a.duplicated(keys).any() and not a[keys].isna().any().any(), name + ' キー')
        for key in keys:
            pd.testing.assert_series_equal(a[key], b[key], check_exact=True)
    differences = {}
    for col in a:
        x, y = a[col], b[col]
        need(x.isna().equals(y.isna()), f'{name} {col} 欠測')
        if col == 'lead':
            for i, (p, q) in enumerate(zip(x, y, strict=True)):
                need(p.dtype == q.dtype and p.shape == q.shape and
                     np.array_equal(np.isnan(p), np.isnan(q)), f'{name} lead {i}')
                if not np.array_equal(p, q, equal_nan=True):
                    delta = np.abs(p[~np.isnan(p)] - q[~np.isnan(q)])
                    count, peak = differences.get(col, (0, 0.0))
                    differences[col] = count + 1, max(peak, float(delta.max()))
        elif not x.equals(y):
            changed = x.notna() & x.ne(y)
            sample = a.index[changed][0]
            need(pd.api.types.is_float_dtype(x), f'{name} {col} {sample} {x[sample]} != {y[sample]}')
            differences[col] = int(changed.sum()), float((x[changed] - y[changed]).abs().max())
    return dict(rows=len(a), columns=len(a.columns), differences=differences)


def inspect(tables, reference, complete_sha256):
    start = time.monotonic()
    marker = tables / 'complete.json'
    ledger = reference / 'new.sha256'
    need(sha(marker) == complete_sha256 and sha(ledger) == REFERENCE, '台帳の SHA-256')
    info = json.loads(marker.read_bytes())
    need(info['through'] == '20261227' and info['before'] == '20261228', '更新の締切')
    code = Path(__file__).resolve().parents[1] / 'scripts/v4/refresh_tables.py'
    # 完成印は実ファイルの SHA。展開時に変わりうる改行だけは両形式を照合する。
    lf = code.read_bytes().replace(b'\r\n', b'\n')
    need(info['code'] in {hashlib.sha256(src).hexdigest() for src in (lf, lf.replace(b'\n', b'\r\n'))},
         '更新コードの SHA-256')
    records = {}
    for line in ledger.read_text(encoding='utf8').splitlines():
        h, rel = line.split('  ')
        name = rel.removeprefix('new/outputs/')
        need(name != rel and name not in records, rel)
        records[name] = h
    need(len(records) == 9 and records.keys() == info['files'].keys(), '対象表の一覧')
    report = {}
    for name, h in records.items():
        old = reference / 'new/outputs' / name
        new = tables / name
        need(sha(old) == h and sha(new) == info['files'][name], name + ' SHA-256')
        if name == 'v4/schema.json':
            left, right = (json.loads(p.read_bytes()) for p in (old, new))
            times = [s['transitions_meta'].pop('seconds') for s in (left, right)]
            need(left == right, 'schema.json の設定、係数または検査結果')
        else:
            report[name] = compare(name, pd.read_pickle(old), pd.read_pickle(new))
            report[name]['same_file'] = h == info['files'][name]
    result = dict(tables=report, schema_seconds=times, elapsed=round(time.monotonic() - start, 3))
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    need(all(d[1] <= LIMIT for table in report.values() for d in table['differences'].values()),
         '表の絶対差が 1e-9 超')
    return result


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--tables', type=Path, required=True)
    p.add_argument('--reference', type=Path, required=True)
    p.add_argument('--complete-sha256', required=True)
    inspect(**vars(p.parse_args()))
