"""K6 月次。固定物と一期間の保存入力で予想を再実行し、記録した全ファイルと照合する。"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, 'scripts/v4')
import forward_replay as replay  # noqa: E402


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def check_code(name, digest):
    path = Path(replay.__file__).with_name(name)
    lf = path.read_bytes().replace(b'\r\n', b'\n')
    check(digest in {hashlib.sha256(s).hexdigest() for s in (lf, lf.replace(b'\n', b'\r\n'))}, name)


def run(tables, inputs, saved, manifest_sha256, fixed, name, fixed_sha256, threads):
    receipt = saved / 'predictions.json'
    check(replay._sha(receipt) == manifest_sha256, '予想の台帳')
    prev = json.loads(receipt.read_bytes())
    info = json.loads((inputs / 'inputs.json').read_bytes())
    complete = tables / 'complete.json'
    check(info['complete'] == replay._sha(complete), '表の完成記録')
    source = json.loads(complete.read_bytes())
    check(source['files'] == info['tables'] == prev['tables'], '表の一覧')
    check_code('refresh_tables.py', source['code'])
    check_code('forward_inputs.py', info['code'])
    for key, digest in source['files'].items():
        check(replay._sha(tables / key) == digest, key)
    with TemporaryDirectory(dir='.') as tmp:
        now = replay.replay(inputs=inputs, name=name, fixed=fixed, fixed_sha256=fixed_sha256,
                            out=Path(tmp) / 'recheck', threads=threads)
        for key in ('name', 'fixed', 'inputs', 'features', 'tables', 'seeds', 'races', 'straight', 'files'):
            check(prev[key] == now[key], key)
        check(prev['code'].keys() == now['code'].keys(), '予想コードの構成')
        for key, digest in prev['code'].items():
            check_code(key, digest)
        for key, digest in now['files'].items():
            check(replay._sha(saved / key) == digest, key)
        print(name, len(now['races']), 'races', len(now['files']), 'files', round(now['seconds'], 3), 's')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('tables', 'inputs', 'saved', 'fixed'):
        parser.add_argument('--' + arg, type=Path, required=True)
    parser.add_argument('--manifest-sha256', required=True)
    parser.add_argument('--name', choices=tuple(replay.FIXED), required=True)
    parser.add_argument('--fixed-sha256', required=True)
    parser.add_argument('--threads', type=int, required=True)
    run(**vars(parser.parse_args()))
