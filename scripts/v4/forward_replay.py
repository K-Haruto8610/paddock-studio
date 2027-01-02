"""K6 一期間の予想を保存する。材料は発走前入力と固定記録だけ。採点しない。"""
import argparse
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import re
import time

import numpy as np
import pandas as pd

if __package__:
    from . import forward_q5e as q
else:
    import forward_q5e as q


# ②の提出版 1b622c514a485a8d4638749fe317c757fcf4da65。指定名と指定 SHA の対を検査する。
FIXED = {
    'Q5e': '13f3f96ba2d13374262ae6c67cd8f21240480bd4bb9f81d04504f8a052817cab',
    'Q5e-27': '21b9ad6e03225564778af3f093750189398e0ffd2c8ecac964bf00e18770e380',
}
_MODULES = ('forward_q5e', 'chain_corner4', 'chain_corner4_e', 'chain_corner4_n', 'chain_first',
            'chain_goal', 'chain_strength', 'chain_strength_q4', 'courses')
_FROZEN_CODE = '8e46281d7795b8eba6ee4966198d4d1a7e6090820f0fff2669a3ae3fb65c1794'
_SEED_ARRAYS = ('first', 'c4', 'finish', 'prob', 'adjustment', 'steps', 'err', 'goal', 'p', 'rank', 'top3')


def _require(ok, detail):
    if not ok:
        raise ValueError(detail)


def _sha(path):
    with path.open('rb') as src:
        return hashlib.file_digest(src, 'sha256').hexdigest()


def _code():
    # checkout による CRLF と LF だけを同一視。台帳はファイル名昇順、区切り空白 2 個、末尾 LF。
    folder = Path(__file__).parent
    paths = [folder / (m + '.py') for m in _MODULES]
    hashes = {p.name: hashlib.sha256(p.read_bytes().replace(b'\r\n', b'\n')).hexdigest()
              for p in sorted(paths, key=lambda p: p.name)}
    ledger = ''.join(f'{h}  {name}\n' for name, h in hashes.items()).encode('ascii')
    _require(hashlib.sha256(ledger).hexdigest() == _FROZEN_CODE, '固定済みの予想コードが不一致')
    return {p.name: _sha(p) for p in paths + [Path(__file__)]}


def read_inputs(folder):
    """入力作成時に照合した表の識別子を引き継ぐ。結果を含む表は開かない。"""
    meta_bytes = (folder / 'inputs.json').read_bytes()
    info = json.loads(meta_bytes)
    tables = info['tables']
    _require(isinstance(tables, dict) and tables and all(
        k and isinstance(h, str) and re.fullmatch('[a-f0-9]{64}', h) for k, h in tables.items()),
        '表の SHA-256 が未記録または不正')
    data = (folder / 'features.pkl').read_bytes()
    _require(hashlib.sha256(data).hexdigest() == info['features'], '発走前入力の SHA-256 が不一致')
    frame = pd.read_pickle(io.BytesIO(data))
    _require(len(frame) == info['rows'] and frame.RACE_CODE.nunique() == info['races'], '入力件数が不一致')
    return frame, dict(inputs=hashlib.sha256(meta_bytes).hexdigest(), features=info['features'], tables=tables)


def _save_groups(dest, model, frame, groups, threads):
    """K3 と同様に共通表、系列別の抽選一式、引き直し用乱数を分ける。"""
    seeds = q.first.SEEDS
    _require(set(groups) == set(seeds), '系列の不足または重複')
    (dest / 'common').mkdir()
    for seed in seeds:
        (dest / f's{seed}').mkdir()
    files, races, skipped = {}, [], []

    def save(name, arrays):
        path = dest / name
        with path.open('xb') as f:
            if name.endswith('.npy'):
                np.save(f, arrays, allow_pickle=False)
            else:
                np.savez(f, allow_pickle=False, **arrays)
        files[name] = _sha(path)

    fields = set()
    rows = frame.sort_values(['RACE_CODE', 'UMABAN'])
    for size, t in rows.groupby('field', sort=True):
        n = int(size)
        nums = t.UMABAN.to_numpy(dtype=np.int64).reshape(-1, n)
        codes = t.RACE_CODE.to_numpy(dtype=str)[::n]
        take = ~t.straight.to_numpy(bool)[::n] if 'straight' in t else np.ones(len(codes), bool)
        skipped.extend(codes[~take].tolist())
        common = dict(codes=codes, nums=nums, take=take)
        if take.any():
            fields.add(n)
            races.extend(codes[take].tolist())
            # 固定版の返り値に含まれない順位別の生点数も K3 の共通表どおりに保存する。
            x = t[q.strength.columns('first')].to_numpy(float).reshape(-1, n, 87)[take]
            first, c4 = q.ensemble.predict_corners(model.models['first'], model.models['c4'], x, threads=threads)
            c = groups[seeds[0]][n]['c']
            common.update(x=x, first=first, c4=c4, c=c)
            for seed in seeds:
                g = groups[seed][n]
                _require(np.array_equal(g['codes'], codes[take]) and np.array_equal(g['nums'], nums[take])
                         and np.array_equal(g['c'], c), f'競走・馬番・目標の対応が不一致 {seed} {n}')
                arrays = {key: g[key] for key in _SEED_ARRAYS}
                # K3 の記録は反復回数を int32 で保持。収束と範囲は固定版でも検査する。
                arrays['steps'] = g['steps'].astype(np.int32)
                _require(np.array_equal(g['steps'], arrays['steps']), '調整回数の範囲外')
                save(f's{seed}/n{n}.npz', arrays)
                save(f's{seed}/redraw{n}.npy', g['redraw'])
        save(f'common/n{n}.npz', common)
    _require(races and all(set(groups[s]) == fields for s in seeds), '予想対象の頭数別集合が不一致')
    return dict(races=races, straight=skipped, files=files, seeds=list(seeds))


def replay(*, inputs, name, fixed, fixed_sha256, out, threads):
    """一期間をまとめて渡す。出力先は新規に限り、全ファイル照合後に predictions.json を置く。"""
    start = time.perf_counter()
    created = datetime.now(timezone.utc).isoformat()
    _require(name in FIXED and FIXED[name] == fixed_sha256, '案の名前と固定記録の SHA-256 が不一致')
    _require(not out.exists(), f'出力先が既に存在する {out}')
    code = _code()
    frame, source = read_inputs(inputs)
    model = q.load_frozen(name, fixed, fixed_sha256)
    result = q.predict(model, frame, threads=threads)
    out.mkdir(parents=True, exist_ok=False)
    record = _save_groups(out, model, frame, result, threads)
    for file, digest in record['files'].items():
        _require(_sha(out / file) == digest, f'保存ファイルが不一致 {file}')
    _require(_code() == code and _sha(fixed) == fixed_sha256
             and _sha(inputs / 'inputs.json') == source['inputs']
             and _sha(inputs / 'features.pkl') == source['features'], '予想中に入力またはコードが変更された')
    record.update(source, name=name, fixed=fixed_sha256, code=code, threads=threads, started=created,
                  finished=datetime.now(timezone.utc).isoformat(), seconds=time.perf_counter() - start)
    partial = out / 'predictions.partial'
    with partial.open('x', encoding='utf-8', newline='\n') as f:
        json.dump(record, f, indent=2, ensure_ascii=False, allow_nan=False)
        f.write('\n')
    partial.rename(out / 'predictions.json')
    return record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inputs', type=Path, required=True, help='forward_inputs の出力先')
    parser.add_argument('--name', choices=tuple(FIXED), required=True)
    parser.add_argument('--fixed', type=Path, required=True, help='固定記録 fixed.json')
    parser.add_argument('--fixed-sha256', required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--threads', type=int, required=True)
    args = parser.parse_args(argv)
    record = replay(**vars(args))
    print(args.name, len(record['races']), 'races', round(record['seconds'], 3), 'seconds',
          'predictions.json', _sha(args.out / 'predictions.json'))


if __name__ == '__main__':
    main()
