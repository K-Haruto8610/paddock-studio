"""T4 手順3：過去走の映像を 1 本ずつ取って測り、測ったら映像を消す（Issue #5、2026-12-11 のオーナー決定）。

  py -3.10 -I scripts/broadcast/step3.py run --priority jf2026 [--jobs 5] [--keep]
  py -3.10 -I scripts/broadcast/step3.py run --priority gi2026 [--jobs 9]
  py -3.10 -I scripts/broadcast/step3.py run <RACE_CODE> ...

1 レースの流れ：yt-dlp で映像（1080p の映像だけのストリーム、format 137）→ schematic.py clock → templates-ref → track → laps
→ 映像を消す（`--keep` で残す）。SHA-256 と URL は laps が各レースの JSON に書く。ディスクの空きが少ない（約 40 GB）ので、
同時に持つ映像は jobs + 2 本まで。結果は outputs/broadcast/step3-log.jsonl（git 外）に 1 行ずつ。

対象：data/laps-broadcast/past-runs.json の status = todo（重賞で映像あり）と、JF 優先分の listed_video。
台帳 races.json（race_index.py）にそのレースが入っていること。測り済み（data/laps-broadcast/<CODE>.json がある）は飛ばす。

ラップはレース結果である。この経路の出力を、そのレース自身の特徴量・public/data・予想の生成経路に入れてはならない。
"""
import argparse
import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.stdout.reconfigure(encoding='utf-8')
PAST_RUNS = ROOT / 'data' / 'laps-broadcast' / 'past-runs.json'
OUT_DATA = ROOT / 'data' / 'laps-broadcast'
LOG = ROOT / 'outputs' / 'broadcast' / 'step3-log.jsonl'
YTDLP = os.environ.get('YTDLP', 'yt-dlp')
JS_RUNTIME = os.environ.get('YTDLP_JS', 'node')
FORMAT = '137/bv*[height=1080][ext=mp4]/bv*[height<=1080]'
PY = [sys.executable, '-I', str(HERE / 'schematic.py')]
lock = threading.Lock()
dl_slots = threading.Semaphore(int(os.environ.get('STEP3_DL_SLOTS', '1')))   # 同時の取得（2 本では bot の確認で断られた）
DL_GAP_SEC = float(os.environ.get('STEP3_DL_GAP_SEC', '30'))
BOT_BACKOFF_SEC = float(os.environ.get('STEP3_BOT_BACKOFF_SEC', '900'))
# 2026-12-12：ゆっくり取っても再び拒否された。拒否が続いたら（待って取り直しても断られたら）残りを取らずに全体を止める
BOT_MAX_REFUSALS = int(os.environ.get('STEP3_BOT_MAX_REFUSALS', '2'))
bot_stop = threading.Event()


def video_dir():
    return Path(os.environ.get('BROADCAST_VIDEO_DIR', ROOT.parent / 'broadcast-videos'))


def log(rec):
    rec['at'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
    with lock:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open('a', encoding='utf-8') as f:
            f.write(json.dumps(rec, ensure_ascii=False) + '\n')
        print(json.dumps(rec, ensure_ascii=False), flush=True)


def targets(priority):
    d = json.loads(PAST_RUNS.read_text(encoding='utf-8'))
    out = [e for e in d['races'] if e['priority'] == priority and
           (e['status'] == 'todo' or (e['status'] == 'listed_video' and priority == 'jf2026'))]
    return [e['race_code'] for e in out]


def url_of(code):
    for e in json.loads(PAST_RUNS.read_text(encoding='utf-8'))['races']:
        if e['race_code'] == code:
            return e['video_url']
    raise SystemExit(f'{code}: past-runs.json に無い')


def step(code, args, tail=4000):
    r = subprocess.run(PY + args, capture_output=True, text=True, encoding='utf-8', errors='replace')
    if r.returncode != 0:
        raise RuntimeError(f'{args[0]}: {(r.stdout + r.stderr)[-tail:]}')
    return r.stdout


def one(code, keep):
    if (OUT_DATA / f'{code}.json').exists():
        return log({'race_code': code, 'status': 'skip_measured'})
    t = time.time()
    mp4 = video_dir() / f'{code}.mp4'
    try:
        if not mp4.exists():
            with dl_slots:
                if bot_stop.is_set():
                    return log({'race_code': code, 'status': 'skipped_bot_stop'})
                refusals = 0
                tmp = video_dir() / f'{code}.part.mp4'
                for attempt in range(4):     # YouTube の 403 は途中でも出る。続きから取り直す
                    r = subprocess.run([YTDLP, '--encoding', 'utf-8', '-q', '--no-progress', '--js-runtimes', JS_RUNTIME,
                                        '--retries', '5', '--fragment-retries', '5', '-f', FORMAT, '-o', str(tmp), url_of(code)],
                                       capture_output=True, text=True, encoding='utf-8', errors='replace')
                    if r.returncode == 0 and tmp.exists():
                        break
                    out = r.stdout + r.stderr
                    # 2026-12-11：連続で取ると YouTube が「bot でないことの確認」を求めて断る（67 本が失敗）。長く待ってから取り直す
                    if 'not a bot' in out or 'cookies' in out:
                        refusals += 1
                        if refusals >= BOT_MAX_REFUSALS:
                            bot_stop.set()
                            raise RuntimeError(f'download: bot の確認で {refusals} 回断られたので全体を止める: {out[-500:]}')
                        time.sleep(BOT_BACKOFF_SEC)
                    else:
                        time.sleep(20 * (attempt + 1))
                else:
                    raise RuntimeError(f'download: {(r.stdout + r.stderr)[-2000:]}')
                tmp.rename(mp4)
                time.sleep(DL_GAP_SEC)       # 取得の間を空ける
        size = mp4.stat().st_size
        for a in (['clock', code], ['templates-ref', code], ['track', code]):
            step(code, a)
        out = step(code, ['laps', code])
        d = json.loads((OUT_DATA / f'{code}.json').read_text(encoding='utf-8'))
        cells = sum(len(h['passing_sec']) for h in d['horses'])
        log({'race_code': code, 'status': 'ok', 'variant': d['layout_variant'], 'gaps': len(d['gaps']), 'cells': cells,
             'video_bytes': size, 'sec': round(time.time() - t), 'laps_stdout': out.strip().splitlines()[-2:]})
    except Exception as e:  # noqa: BLE001 — 1 レースの失敗で全体を止めない。理由はログに残す
        log({'race_code': code, 'status': 'failed', 'error': str(e)[-3000:], 'sec': round(time.time() - t)})
    finally:
        if not keep and mp4.exists():
            mp4.unlink()


def main():
    p = argparse.ArgumentParser()
    sp = p.add_subparsers(dest='cmd', required=True)
    q = sp.add_parser('run')
    q.add_argument('codes', nargs='*')
    q.add_argument('--priority', choices=['jf2026', 'gi2026'])
    q.add_argument('--jobs', type=int, default=5)
    q.add_argument('--keep', action='store_true', help='測った後も映像を残す')
    a = p.parse_args()
    codes = a.codes or targets(a.priority)
    video_dir().mkdir(parents=True, exist_ok=True)
    print(f'{len(codes)} レース、並行 {a.jobs}', flush=True)
    start_after = float(os.environ.get('STEP3_START_AFTER_SEC', '0'))   # 拒否の後、時間をおいて始める
    if start_after > 0:
        print(f'{start_after:.0f} 秒待ってから始める', flush=True)
        time.sleep(start_after)
    with ThreadPoolExecutor(a.jobs) as ex:
        list(ex.map(lambda c: one(c, a.keep), codes))
    if bot_stop.is_set():
        print('bot の確認で断られ続けたので止めた', flush=True)
        sys.exit(3)


if __name__ == '__main__':
    main()
