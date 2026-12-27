"""出馬表から公開データまで、1 レースを決まった 1 本の手順で作る。

  python scripts/publish_race.py <RACE_CODE>            作るだけ（outputs/release/<RACE_CODE>/）。public には触らない
  python scripts/publish_race.py <RACE_CODE> --apply    作ったものを公開データへ入れ、天候・What-If を更新して全部の検査を通す
                                                        （差し替えは --apply --replace）

途中のどこかで失敗したら、そこで止まる。--today・本数・シード・使うモデルは人が選ばない：
  ・今日の日付ではなくレースの日付で切る（その日より前の走だけを過去走に使う）
  ・v2.0 は保存済みのモデル（models/）をそのまま使う。学習し直さない
  ・v4 は 1,000 本、シード 42。結果が DB に入っていても消してから作る
  ・展開別予想（3 角先頭 × 前半の時計区分の上位 3 つ）を同じ 1,000 本・シード 42 で付ける。モデルは models/regime/regime-model.json（2026-12-15 決定）
  ・当日は発走前にJRAから天候・馬場状態・クッション値・含水率を取得し、出馬表に保存。
    週間雨量と同開催・同一馬場の先行確定成績を馬場推定に渡す。当日以外の試算・過去の再現と --apply は再取得しない。
過去走は前日までの結果だけ。前日の結果が DB に入る前に作ると、その分だけ後で作ったものと違う。どの日までを使ったかは
pace_forecasts.json のレースの v4.inputs に残る。
commit・push・公開はしない。
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from production_memory import has_headroom
import race_day

ROOT = Path(__file__).resolve().parents[1]


def run(*cmd):
    print('>', *cmd, flush=True)
    subprocess.run([str(c) for c in cmd], cwd=ROOT, check=True)


def build_priors(code, day, work):
    # --race uses stored models. Each child reads the DB and writes its own JSON.
    args = ('--race', code, '--today', f'{day:%Y-%m-%d}', '--out')
    jobs = [(sys.executable, 'scripts/build_forecasts.py', *args, work / 'forecasts.json'),
            (sys.executable, 'scripts/pace_model.py', *args, work / 'pace_v20.json')]
    if not has_headroom():
        for cmd in jobs:
            run(*cmd)
        return
    print('予想の前処理を2並列で実行', flush=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(run, *cmd) for cmd in jobs]
        for future in futures:
            future.result()  # v4 must never see an incomplete pair.


def build(code, work):
    card = ROOT / 'data' / 'entries' / f'{code}.json'
    if not card.exists():
        sys.exit(f'{card} が無い：先に scripts/fetch_entries.py')
    snap = json.loads(card.read_text(encoding='utf-8'))
    if snap['status'] != 'declared' or snap['race']['date'] != code[:8]:
        sys.exit(f"{code}：出馬表が確定していません（{snap['status']}）")
    board = ROOT / 'data/tahara' / f'{code}.json'
    paired = []
    post = None
    if board.is_file():
        source = json.loads(board.read_bytes())
        post = datetime.fromisoformat(source['postTime'])
        if race_day.now() < post:
            paired = ['--tahara-pair']
        else:
            print('発走時刻後のため新しい事前比較は作りません')
    else:
        print('田原氏の事前記録なし。AI単独で作成します')
    if race_day.now().strftime('%Y%m%d') == code[:8]:
        snapshot = race_day.prepare(ROOT, code, snap, post)
        # 検査済みの予想だけを --apply の対象にする。失敗時は元の release を残す。
        trial = snapshot / 'build'
        if paired:
            paired.extend(['--tahara-stage', snapshot / 'pending'])
        generate(code, trial, paired, card, snapshot)
        race_day.save_forecast(code, snapshot, trial, card, work,
                               ROOT / 'outputs/tahara-pairs' / code if paired else None)
    else:
        if work.exists():
            shutil.rmtree(work)
        generate(code, work, paired, card, None)
    print('作成：', work / 'v4')


def generate(code, work, paired, card, snapshot):
    snap = json.loads(card.read_bytes())
    if snapshot:
        race_day.check_input(card, snapshot)
    going = (snap.get('conditions') or {}).get('going') or '未発表'
    print('馬場状態', going)
    work.mkdir(parents=True)
    day = datetime.strptime(code[:8], '%Y%m%d')
    run(sys.executable, 'scripts/check_entries.py')
    build_priors(code, day, work)
    if snapshot:
        race_day.check_input(card, snapshot)
    # data.load は --today より前の日付の行だけを読むので、当日の出馬表を入れるには翌日を渡す
    run(sys.executable, '-I', 'scripts/v4/c_card.py', 'publish', '--today', f'{day + timedelta(days=1):%Y%m%d}', '--K', 1000, '--seed', 42, '--what-if',
        '--blank-results', '--going', going, '--forecasts', work / 'forecasts.json', '--v20-pace', work / 'pace_v20.json', '--out', work / 'v4',
        '--regimes', 'models/regime/regime-model.json',
        *(['--track-input', snapshot / 'track-input.json'] if snapshot else []), *paired)
    if snapshot:
        race_day.check_input(card, snapshot)


def apply(code, work, replace):
    if not (work / 'v4' / 'pace_forecasts.json').exists():
        sys.exit(f'{work} に予想が無い：先に --apply なしで作る')
    npm = shutil.which('npm')
    if not npm:
        sys.exit('npm が見つからない：検査ができないので公開データに入れない')
    run(sys.executable, 'scripts/v4/release.py', 'merge', '--from', work / 'v4', '--race', code, *(['--replace'] if replace else []))
    run(sys.executable, 'scripts/v4/whatif_stage.py', work / 'v4' / 'what-if')
    run(sys.executable, 'scripts/build_race_conditions.py')
    run(npm, 'run', 'test:ci')
    run(npm, 'run', 'build')
    print('検査に合格。commit・公開はまだ。')


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser()
    ap.add_argument('race')
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('--replace', action='store_true')
    a = ap.parse_args()
    if not re.fullmatch(r'\d{16}', a.race):
        ap.error('RACE_CODE は 16 桁')
    if a.replace and not a.apply:
        ap.error('--replace は --apply と一緒に使う')
    work = ROOT / 'outputs' / 'release' / a.race
    apply(a.race, work, a.replace) if a.apply else build(a.race, work)


if __name__ == '__main__':
    main()
