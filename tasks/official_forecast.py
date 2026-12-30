"""制作機の正式予想専用。公開・過去再現の引数は受け付けない。"""
import argparse
from datetime import datetime, timedelta, timezone
import re
import subprocess
import sys

from forecast_report import STUDIO, official_report


def check_installation(studio):
    # 一部だけ旧版の制作機で当日データを取得しない。
    scripts = studio / 'scripts'
    v4 = scripts / 'v4'
    required = ('wet_family', 'wet_fit', 'track_load', 'simulator', 'regime_card', 'regime_trials', 'c_card')
    if not (all((v4 / f'{name}.py').is_file() for name in required)
            and (scripts / 'jra_track.py').is_file()
            and '--track-input' in (scripts / 'publish_race.py').read_text(encoding='utf-8')
            and '--track-input' in (v4 / 'c_card.py').read_text(encoding='utf-8')):
        raise FileNotFoundError('馬場取得と道悪適性推定に対応する一式を同じ版でそろえてください。')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('race', help='当日出馬表の開催ID（16桁）')
    code = parser.parse_args().race
    if not re.fullmatch('[0-9]{16}', code) or code[:8] != datetime.now(timezone(timedelta(hours=9))).strftime('%Y%m%d'):
        parser.error('正式予想は日本時間の当日の開催IDを指定してください。')
    check_installation(STUDIO)
    subprocess.run([sys.executable, '-B', '-X', 'utf8', 'scripts/publish_race.py', code], cwd=STUDIO, check=True)
    official_report(STUDIO, code)


if __name__ == '__main__':
    main()
