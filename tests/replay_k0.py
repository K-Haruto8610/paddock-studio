"""K0 の再登録 3 戦だけを、指定した版の実体コピーから直列で再現する（制作機専用）。"""
import argparse
import inspect
import tempfile
import textwrap
from datetime import datetime
import hashlib
from importlib import import_module
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace

SPRINT, MILE, DIRT = RACES = ('2026092706040911', '2026112208050611', '2026120607040211')
ERROR = 'unsupported clock draws: 75/1000'
TABLES = ('alignmentData.ts', 'courseData.ts', 'silkRegistrations.json')
FROZEN = ('v3/v20_sel_seed42.pkl', 'v4/b2_models.pkl', 'v4/races.pkl', 'v4/transitions.pkl', 'v4/schema.json',
          'v4/figure_b2.pkl', 'v4/c/ability.pkl', 'v4/c/calib_s42.json',
          *(f'v4/c/policy_pub_S{i}_s42.pt' for i in range(4)))
PIN = {'v4/races.pkl': 'cdb8718d468fcd336819dcdbd6c358d5ec09b57d5bc2c4275842d9722023b4bc',
       'v4/transitions.pkl': 'bc8a160f7fb4715370c37ae1d57eebbe9e9126c2d3c99d6cfa56a342abaa0bc5'}


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def copy(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    with src.open('rb') as fin, dst.open('xb') as fout:
        shutil.copyfileobj(fin, fout)


def prepare(source, assets, stage):
    for rel in ['data/g1_races.json', *(f'app/{name}' for name in TABLES)]:
        copy(source / rel, stage / rel)
    for folder, pattern in [('scripts', '*.py'), ('models', '*'), ('data/entries', '*.json')]:
        for p in (source / folder).rglob(pattern):
            if p.is_file():
                copy(p, stage / p.relative_to(source))
    for name in FROZEN:
        copy(assets / name, stage / 'outputs' / name)
    for name, expected in PIN.items():
        if sha(stage / 'outputs' / name) != expected:
            raise ValueError(f'保存資産が K0 登録時と違う {name}')
    return {p.relative_to(stage).as_posix(): sha(p) for p in sorted(stage.rglob('*')) if p.is_file()}


def plain_publish(sm):
    # 登録②専用。出馬表があると元の関数は None でも Path(None) を読む。
    # 同一版を確認し、メモリー上で展開予想を付ける 4 行だけを条件付きにする。
    src = Path(sm.__file__).read_text(encoding='utf-8')
    if hashlib.sha256(src.encode()).hexdigest() != '9585edec2b708beae561ddde2d8308dfcdabe269f4941a375b3fcba6d518889c':
        raise ValueError('simulator.py changed')
    fn = inspect.getsource(sm.publish)
    i = fn.index('            names = ')
    j = fn.index('        if what_if:', i)
    if len(fn[i:j].splitlines()) != 4 or 'regime_card.regimes(' not in fn[i:j]:
        raise ValueError('regimes block changed')
    guarded = fn[:i] + '            if regime_model is not None:\n' + textwrap.indent(fn[i:j], '    ') + fn[j:]
    ns = {}
    exec(compile(guarded, '<K0 plain publish>', 'exec'), vars(sm), ns)
    return ns['publish']


def dirt_publish(sm, reuse):
    original, plain = sm.publish, plain_publish(sm)

    def publish(sim, k, seed, out, *, regime_model, forecasts_path, fields, what_if):
        if list(fields) != [DIRT] or (k, seed, what_if) != (1000, 42, True) or not regime_model:
            raise ValueError('チャンピオンズカップの比較条件')
        result = plain(sim, k, seed, out, regime_model=None, forecasts_path=forecasts_path,
                       fields=fields, what_if=what_if)
        if not reuse:  # 変更前の③は保存した例外を使う。変更後は別の Sim で元の publish を通す。
            other = sm.Sim('pub', seed)
            other.late_prior = sim.late_prior.copy()
            try:
                original(other, k, seed, out.parent / 'with-regimes', regime_model=regime_model,
                         forecasts_path=forecasts_path, fields=fields, what_if=what_if)
            except RuntimeError as exc:
                if str(exc) != ERROR:
                    raise
                print('K9 expected RuntimeError:', exc, flush=True)
                (out.parent / 'exception.txt').write_text(str(exc), encoding='utf-8')
            else:
                raise ValueError('展開別予想が登録した例外で停止しなかった')
        return result
    return publish


def child(code, mode, script, *args):
    # 各処理にローカルな generatedAt の供給元だけを替える。DB の時点・締切・出力バイトは操作しない。
    sys.path.insert(0, str(Path.cwd() / 'scripts'))
    sys.argv = [script, *args]
    if script not in ('scripts/build_forecasts.py', 'scripts/pace_model.py', 'scripts/v4/c_card.py'):
        raise ValueError(script)
    noon = datetime.strptime(code[:8], '%Y%m%d').replace(hour=12)
    if script == 'scripts/v4/c_card.py':
        sys.path.insert(0, str(Path.cwd() / 'scripts/v4'))
        mod = import_module('c_card')
        if code == DIRT:
            mod.sm.publish = dirt_publish(mod.sm, mode == 'reuse')
        mod.sm.time = SimpleNamespace(strftime=noon.strftime)
    else:
        mod = import_module(Path(script).stem)
        mod.datetime = SimpleNamespace(now=lambda: noon)
    mod.main()


def replay(stage, code, dest, priors):
    publish_race = import_module('publish_race')
    cache = dest.parent / 'cache' / code
    shutil.copytree(stage / 'outputs/v4/c', cache)
    os.environ['V4_C_OUT'] = str(cache)
    card = stage / 'data/entries' / (code + '.json')
    snap = json.loads(card.read_bytes())
    if (snap['raceId'], snap['status'], snap['race']['date']) != (code, 'declared', code[:8]):
        raise ValueError(f'出馬表の不一致 {code}')

    def run(executable, *cmd):
        if cmd[0] == '-I':
            cmd = cmd[1:]
        prefix = [executable, '-B', '-I', '-X', 'utf8']
        if priors and cmd[0] in ('scripts/build_forecasts.py', 'scripts/pace_model.py'):
            target = Path(cmd[-1])
            copy(priors / code / target.name, target)
            print('reuse', code, target.name, sha(target), flush=True)
            return
        if cmd[0] != 'scripts/check_entries.py':
            prefix.extend([str(Path(__file__).resolve()), '--child', code, 'reuse' if priors else 'new'])
        print('>', *prefix, *cmd, flush=True)
        subprocess.run([*prefix, *map(str, cmd)], cwd=stage, check=True)

    publish_race.run = run
    publish_race.generate(code, dest, [], card, None)


def inspect_run(out, codes):
    sys.path.insert(0, str(out / 'source/scripts/v4'))
    regime_trials = import_module('regime_trials')
    for code in codes:
        base = out / code
        files = {name: (base / 'v4' / name).read_bytes() for name in regime_trials.FILES}
        cards = json.loads((out / 'source/data/entries' / (code + '.json')).read_bytes())
        entries = {h['number']: h['name'] for h in cards['horses'] if h['status'] == 'entered'}
        f, p = [json.loads(files[k]) for k in regime_trials.FILES]
        f0, p0 = [json.loads((base / k).read_bytes()) for k in ('forecasts.json', 'pace_v20.json')]
        expected = f'{code[:4]}-{code[4:6]}-{code[6:8]}T12:00:00'
        for doc in (f, p, f0, p0):
            if doc['generatedAt'] != expected:
                raise ValueError(f'{code} 時刻 {doc["generatedAt"]} / {expected}')
        for doc in (f, f0):
            [race] = doc['races']
            if (race['id'] != code or race['date'] != code[:8] or len(race['horses']) != {SPRINT: 16, MILE: 18, DIRT: 16}[code]
                    or {h['number']: h['name'] for h in race['horses']} != entries
                    or any(row['date'] >= code[:8] for h in race['horses'] for row in h['history'])):
                raise ValueError(f'{code} 出走馬・過去走')
        for doc in (p, p0):
            if set(doc['races']) != {code} or set(doc['races'][code]['horses']) != set(map(str, entries)):
                raise ValueError(f'{code} ペース予想の馬番')
        race = p['races'][code]
        inputs = race['v4']['inputs']
        if (p['model']['skipped'] or p['model']['p2Late']['appliedTo'] != [code]
                or inputs['going'] != ((cards.get('conditions') or {}).get('going') or '未発表')
                or not (len(inputs['resultsThrough']) == 8 and inputs['resultsThrough'].isdigit()
                        and inputs['resultsThrough'] < code[:8])
                or race['v4']['samples'] != 1000):
            raise ValueError(f'{code} P2・入力・展開')
        what = json.loads((base / f'v4/what-if/{code}.json').read_bytes())
        if sorted(what['nums']) != sorted(entries) or len(what['finish']) != 1000 * len(entries):
            raise ValueError(f'{code} What-If')
        if code == DIRT:
            if 'regimes' in race or (base / 'v4/regime-trials').exists():
                raise ValueError('通常版に展開別予想が含まれている')
        else:
            regimes = race['regimes']
            if len(regimes['top']) != 3 or abs(sum(t['probability'] for t in regimes['top']) + regimes['other'] - 1) > 1e-12:
                raise ValueError('展開確率')
            trials = json.loads((base / f'v4/regime-trials/{code}.json').read_bytes())
            regime_trials.validate(trials)
            regime_trials.verify_files(trials, files)
            if (trials['race'] != code or what['nums'] != trials['nums']
                    or trials['seed'] != regimes['seed'] or trials['seed'] != 42
                    or trials['samples'] != regimes['samples'] or trials['samples'] != 1000
                    or any(any(top[k] != cell[k] for k in cell)
                           for top, cell in zip(regimes['top'], trials['cells'][:3], strict=True))):
                raise ValueError(f'{code} What-If・展開試行')
        print(code, len(entries), inputs, race['v4']['samples'], 'plain' if code == DIRT else [i['samples'] for i in regimes['top']])


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--source', type=Path, default=Path.cwd())
    ap.add_argument('--assets', type=Path, required=True)
    ap.add_argument('--out', type=Path, help='新しいフォルダー。省略時は --compare の下に一意な名前で作る')
    ap.add_argument('--compare', type=Path, help='基準の 3 フォルダーの親')
    ap.add_argument('--reuse', type=Path, help='基準②のみ。最初の登録時の両事前予想の親')
    ap.add_argument('--race', choices=RACES, action='append')
    a = ap.parse_args()
    os.environ.update(OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', MKL_NUM_THREADS='1',
                      NUMEXPR_NUM_THREADS='1', BLIS_NUM_THREADS='1', LOKY_MAX_CPU_COUNT='1',
                      PADDOCK_LOW_MEMORY='1', FIGB2_DEVICE='cpu')
    if a.reuse and (a.race != [DIRT] or a.compare):
        ap.error('--reuse はダートの基準だけ')
    if not a.out and not a.compare:
        ap.error('--out が必要')
    source, assets = a.source.resolve(), a.assets.resolve()
    parent = a.out.resolve() if a.out else a.compare.resolve()
    if parent.is_relative_to(assets) or parent.is_relative_to(source):
        ap.error('出力は入力から分離する')
    if a.out:
        out = parent
        out.mkdir()
    else:
        out = Path(tempfile.mkdtemp(prefix='k0-check-', dir=parent))
    print('output', out, flush=True)
    stage = out / 'source'
    manifest = prepare(source, assets, stage)
    (out / 'inputs.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    sys.path.insert(0, str(stage / 'scripts'))
    for code in a.race or RACES:
        dest = out / code
        if a.compare or a.reuse:
            root = a.reuse or a.compare / {SPRINT: 'baseline', MILE: 'mile-base', DIRT: 'dirt-base'}[code]
            base = json.loads((root / 'inputs.json').read_bytes())
            for key in manifest.keys() | base.keys():
                if (a.reuse or not key.startswith('scripts/')) and base.get(key) != manifest.get(key):
                    raise ValueError(f'入力の差 {key}: {base.get(key)} / {manifest.get(key)}')
        replay(stage, code, dest, a.reuse)
        inspect_run(out, [code])
        names = ['forecasts.json', 'pace_v20.json', 'v4/forecasts.json', 'v4/pace_forecasts.json',
                 f'v4/what-if/{code}.json']
        if code != DIRT:
            names.append(f'v4/regime-trials/{code}.json')
        for name in names:
            p = dest / name
            print(code, name, p.stat().st_size, sha(p), flush=True)
            if a.compare:
                before = root / code / name
                if before.read_bytes() != p.read_bytes():
                    raise ValueError(f'差異 {code}/{name}: {sha(before)} / {sha(p)}')
        if code == DIRT:
            if a.reuse or a.compare:
                log = root.parent / 'baseline-rest.log'
                if sha(log) != '8e4cbb2e7e0796da59e6555b45020e36a8d339e547edbc0a8a58cbc53aab88b9':
                    raise ValueError('基準の例外ログの SHA-256 が一致しない')
                lines = log.read_text(encoding='utf-16').splitlines()
                commands = [s for s in lines if 'c_card.py publish' in s]
                if (len(commands) != 1 or f'--child {DIRT} scripts/v4/c_card.py publish' not in commands[0]
                        or [s for s in lines if s.startswith('RuntimeError:')] != ['RuntimeError: ' + ERROR]):
                    raise ValueError('基準の例外が見つからない')
            if not a.reuse and (dest / 'exception.txt').read_text(encoding='utf-8') != ERROR:
                raise ValueError('展開別の例外不一致')
    if any(sha(stage / path) != digest for path, digest in manifest.items()):
        raise ValueError('再現中に入力が変化した')


if __name__ == '__main__':
    if sys.argv[1:2] == ['--child']:
        child(*sys.argv[2:])
    else:
        main()
