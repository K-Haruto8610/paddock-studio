"""渡し忘れると別の基準で計算・表示される引数に、既定値が戻っていないか。標準ライブラリだけで動く（コードは実行しない）。

2026-12-14：race_json の bands に既定値があったため、阪神JF の展開別の予想が GⅠ でなく全レースの基準で表示された。
同じ形を見つけたら、既定値を外してここに足す。"""
import ast
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REQUIRED = {      # ファイル → {関数: 必ず渡す引数}
    'v4/simulator.py': {'race_json': ['h', 'scale'], 'dist_summary': ['h'], 'v20_late3': ['window', 'seed']},
    'v4/regime_replay.py': {'save_replays': ['scale', 'h']},
    'v4/regime_card.py': {'generate': ['K', 'seed', 'leader']},
    'v4/tahara_pair.py': {'condition': ['numbers', 'leader'], 'record': ['source_path', 'card_path', 'archive']},
    'v4/c_card.py': {'fields': ['today_s', 'codes', 'going'], 'run_tables': ['today_s', 'blank', 'going'],
                     'age_groups': ['day'], 'ability_rows': ['day']},
    'v4/data.py': {'load': ['today_s']},
    'rating_index.py': {'load_runs': ['today_s'], 'load_card_runs': ['today_s']},
    'pace_model.py': {'load_frame': ['today_s'], 'load_history': ['today_s'],
                      'race_output': ['gi_bands', 'shown', 'margins'], 'upcoming_rows': ['rating_state']},
}
ONE_PLACE = {'PACE_BANDS': {'v4/simulator.py', 'pace_model.py', 'experiment_f3_stamina.py', 'retro_gi_report.py'}}      # 全レース共通の基準と明示して使うファイル（後ろの 2 つは測定の記録）


def required_args(fn):
    a = fn.args
    pos = a.posonlyargs + a.args
    return {x.arg for x in pos[:len(pos) - len(a.defaults)]} | {x.arg for x, d in zip(a.kwonlyargs, a.kw_defaults) if d is None}


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    bad = []
    for file, functions in REQUIRED.items():
        tree = ast.parse((HERE / file).read_text(encoding='utf-8'))
        found = {n.name: required_args(n) for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
        for name, args in functions.items():
            if name not in found:
                bad.append(f'{file}: {name} が無い（名前を変えたらここも直す）')
            else:
                bad += [f'{file}: {name} の {a} が必須でない' for a in args if a not in found[name]]
    for p in HERE.rglob('*.py'):
        rel = p.relative_to(HERE).as_posix()
        for name, allowed in ONE_PLACE.items():
            if rel not in allowed and p != Path(__file__).resolve() and any(
                    (isinstance(n, ast.Name) and n.id == name) or (isinstance(n, ast.Attribute) and n.attr == name)
                    for n in ast.walk(ast.parse(p.read_text(encoding='utf-8')))):
                bad.append(f'{rel}: {name} を直接使っている（Sim.pace_scale を使う）')
    if bad:
        sys.exit('\n'.join(bad))
    print('PASS: scale and calibration arguments have no silent defaults')


if __name__ == '__main__':
    main()
