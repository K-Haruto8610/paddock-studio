"""展開試行の保存版から、ネット接続のいらない絞り込み表を作成する。"""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
from html import escape
import json
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile

# 制作ルートの tasks/ と、単体のクローン内の tasks/ で同じ実装を使う。
ROOT = Path(__file__).resolve().parents[1]
STUDIO = ROOT if (ROOT / 'scripts/publish_race.py').is_file() else ROOT / 'paddock-studio'
sys.path.insert(0, str(STUDIO))
import scripts.v4.regime_trials as regime_trials


def compact_tables(data):
    """実際に現れた条件だけ集計。分母と件数を残し、表示時のみ丸める。"""
    index = regime_trials.Summaries(data)
    groups = {(shape, winner) for t in data['trials']
              for shape in (None, t['shape']) for winner in (None, t['finish'][0])}
    tables = {}
    for shape, winner in sorted(groups, key=lambda x: (x[0] or '', x[1] or 0)):
        summary = index.summarize(shape=shape, winner=winner)
        tables[f"{shape or '*'}/{winner or '*'}"] = {
            'n': summary['samples'],
            'ranks': {item['number']: item['counts'] for item in summary['horses']},
            'pairs': [[*p['numbers'], *(p[k]['count'] for k in ('top2', 'top3', 'top5'))]
                      for p in summary['pairs'] if p['top5']['count']],
        }
    return tables


def aptitude_table(data, horses):
    """事前推定をレース内での消耗と分けて表示し、旧保存版には追加しない。"""
    methods = {h.get('method') for h in horses.values()}
    if methods == {None}:
        return ''
    if methods != {'wet-fit/v1'}:
        raise ValueError('馬別の道悪適性の推定方式が一致しません。')

    def parent(h, key):
        label = h[key + 'Name'] or h[key] or '登録不明'
        count = h[key + 'N']
        return f"{escape(str(label))}（{count}頭）"

    rows = []
    for number in sorted(data['nums']):
        n = str(number)
        h = horses[n]
        style = f"{h['stylePrior']:+.3f}" if h['styleN'] and h['peerN'] >= 30 else '—'
        accel = f"{h['accelPrior']:+.3f}" if h['accelN'] and h['peerN'] >= 30 else '—'
        family = f"{h['familyPrior']:+.3f}" if h['sireN'] or h['damSireN'] else '—'
        direct = f"{h['direct']:+.3f}" if h['wetN'] and h['dryN'] else '—'
        prior = f"{h['prior']:+.3f}" if (accel, family) != ('—', '—') else '—'
        rows.append(f"""<tr><th scope="row">{number}　{escape(data['names'][n])}</th>
            <td>{h['dryN']} / {h['wetN']}</td><td>{h['sensitivity']:+.3f}</td><td>{direct}</td>
            <td>{prior}</td><td>{style}</td><td>{accel}</td><td>{family}</td>
            <td>{parent(h, 'sire')}</td><td>{parent(h, 'damSire')}</td></tr>""")
    return f"""<details class="aptitude"><summary>道悪適性の根拠を見る　<span>走法・加速・父・母父</span></summary>
       <p>プラスは負担が増す方向、マイナスは軽くなる方向です。走法は過去の通過順位から、加速は道中と上がりのペース差から推定します。
       血統欄の頭数は自身を除く比較可能な馬の数です。横にスクロールすると父と母父が確認できます。</p>
       <div class="scroll"><table aria-label="道悪適性の推定根拠"><thead><tr>
       <th scope="col">馬名</th><th scope="col">良 / 道悪</th><th scope="col">適性指数</th>
       <th scope="col">本人の寄与</th><th scope="col">事前推定</th><th scope="col">走法</th>
       <th scope="col">加速</th><th scope="col">血統</th><th scope="col">父</th><th scope="col">母父</th>
       </tr></thead><tbody>{''.join(rows)}</tbody></table></div>
       <p class="hint">指数は秒数や確率を表しません。走法・加速・血統から事前推定を作り、良と道悪の両方を走った馬では
       本人の実績を経験数に応じて重くします。比較材料がない項目は「—」で表示します。</p></details>"""


def track_details(data, directory):
    """同じ抽選にひも付いた観測、推定、馬別の集計だけを表示する。旧版に補完しない。"""
    if 'trackSummary' not in data:
        return ''
    summary = data['trackSummary']
    if 'motionVersion' in summary:
        if type(summary['motionVersion']) is not int or summary['motionVersion'] != 1:
            raise ValueError('馬場負荷の走行方式を確認できません。')
        adjustment = '発馬から各馬の希望速度に使う共通補正'
        individual = '個別の補正（秒換算）'
        detail = '希望速度への影響を進んだ距離に応じて秒に換算した値です。走破秒には加算しません。'
    else:
        adjustment = '序盤の時計区分が決まった後の共通補正'
        individual = '個別の時計補正'
        detail = '共通の補正や隊列の変化による影響は含みません。'
    inputs = (directory / 'track-input.json').read_bytes()
    stats = (directory / 'track-estimate.json').read_bytes()
    observed, estimate = json.loads(inputs), json.loads(stats)
    if not (observed['schema'] == 'paddock.track-input/v1'
            and estimate['schema'] == 'paddock.track-estimate/v1'
            and observed['raceId'] == estimate['raceId'] == data['race']
            and observed['recordedAt'] == estimate['recordedAt']
            and hashlib.sha256(inputs).hexdigest() == summary['inputSHA256'] == estimate['inputSHA256']
            and hashlib.sha256(stats).hexdigest() == summary['estimateSHA256']
            and set(summary['horses']) == set(estimate['horses']) == set(data['names'])):
        raise ValueError('当日の観測、馬場推定、展開試行の保存版が一致しません。')
    def clock(iso):
        return datetime.fromisoformat(iso).astimezone(timezone(timedelta(hours=9))).strftime('%H:%M')

    cond, rain = observed['conditions'], observed['rain']
    surface = observed['race']['surface']
    moisture = cond['moisturePercent']
    rates = moisture[{'芝': 'turf', 'ダート': 'dirt'}[surface]]
    cushion = cond['turfCushion']
    spring = f"　芝クッション値 {cushion['value']:.1f}（{clock(cushion['measuredAt'])}）" if surface == '芝' else ''
    used, comparisons = 0, []
    for prior, ref in zip(observed['prior'], estimate['prior'], strict=True):
        if ref['raceId'] != prior['raceId']:
            raise ValueError('先行レースと比較結果の対応が異なります。')
        label = f"{int(prior['raceId'][-2:])}R {prior['distance']:,}m"
        if ref['weight'] > 0:
            used += 1
            comparisons.append(f"{label} {ref['residualSec600']:+.2f}秒")
        else:
            comparisons.append(f"{label} 比較なし")
    if comparisons:
        comparison = f"同場の先行 {len(comparisons)} 件中 {used} 件を反映。過去の同条件に対する600m換算の差　" + '　／　'.join(comparisons)
    else:
        comparison = "同じ馬場で利用できる先行成績がなく、当日の馬場情報だけから推定しました。"
    evidence = aptitude_table(data, estimate['horses'])
    basis = ('良と道悪の比較がない馬にも走法・加速・血統から推定値を付けます。' if evidence else
             '良と稍重以上の両方を経験していない馬は0とします。')
    rows = []
    for num in sorted(data['nums']):
        key = str(num)
        horse, run = estimate['horses'][key], summary['horses'][key]
        if evidence:
            has_prior = horse['familyWeight'] or (horse['accelN'] and horse['peerN'] >= 30)
            response = (f"{horse['sensitivity']:+.3f}" + ('（推定）' if not horse['ownWeight'] else '')
                        if horse['ownWeight'] or has_prior else '中立（資料なし）')
        else:
            response = f"{horse['sensitivity']:+.2f}" if horse['wetN'] and horse['dryN'] else '中立（比較なし）'
        loss = run['accelerationLossSec']
        delay = '0.01秒未満' if 0 < loss < .005 else f'{loss:.2f}秒'
        rows.append(f"""<tr><th scope="row">{num}　{escape(data['names'][key])}</th>
            <td>{horse['dryN']} / {horse['wetN']}</td><td>{response}</td>
            <td>{run['fatigue']:.2f}</td><td>{delay}</td>
            <td>{run['effectSec']:+.2f}秒</td></tr>""")
    return f"""<details class="ground">
      <summary>当日の馬場　{surface}・{escape(cond['going'])}　負荷 {estimate['load']:.2f} / 1　
        <span>先行レース {len(observed['prior'])}件</span>　<span>馬ごとの消耗と加速</span></summary>
      <p><strong>観測</strong>　{clock(cond['recordedAt'])}に{escape(cond['weather'])}　
       当日雨量 {rain['dailyMm'][-1]:g}mm（{clock(rain['asOf'])}時点）{spring}　
       含水率 ゴール前 {rates['goal']:.1f}%・4角 {rates['corner4']:.1f}%（{clock(moisture['measuredAt'])}）</p>
      <p><strong>先行成績</strong>　{comparison}</p>
      <p><strong>推定</strong>　{adjustment} {estimate['offsetSec600']:+.2f}秒 / 600m。
       負荷は大きいほど走りにくいと推定しています。</p>
      {evidence}
      <div class="scroll"><table aria-label="馬場による推定負担"><thead><tr>
      <th scope="col">馬名</th><th scope="col">過去走数　良 / 稍重～不良</th><th scope="col">道悪への反応</th>
      <th scope="col">消耗（0～1）</th><th scope="col">加速の遅れ</th><th scope="col">{individual}</th></tr></thead>
      <tbody>{''.join(rows)}</tbody></table></div>
      <p class="hint">道悪への反応はプラスほど負担が大きく、{basis}
       消耗以降は全展開 {data['samples']:,} 試行の中央値です。個別の補正は加速の遅れを含み、
       プラスが遅くなる方向です。{detail}</p>
    </details>"""


def render(data, race, *, notice, ground=''):
    if (race['id'] != data['race'] or not re.fullmatch(r'[0-9]{16}', race['id'])
            or race['distance'] != data['marks'][-1]):
        raise ValueError('開催IDまたは距離が試行と一致しません。')
    names = {str(h['number']): h['name'] for h in race['horses']}
    if len(names) != len(race['horses']) or names != data['names']:
        raise ValueError('出走馬の馬番・馬名が試行と一致しません。')
    meta = {k: race[k] for k in ('name', 'venue', 'surface', 'distance')}
    payload = {'data': data, 'meta': meta, 'notice': notice, 'tables': compact_tables(data)}
    raw = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    template = Path(__file__).with_name('regime_report.html').read_text(encoding='utf-8')
    before, after = template.split('__FORECAST_DATA__')
    return before.replace('__TRACK_EVIDENCE__', ground) + raw.replace('<', r'\u003c') + after


def build(source, forecast, output, *, notice):
    data = json.loads(source.read_bytes())
    files = {key: (forecast if key == 'forecasts.json' else forecast.with_name(key)).read_bytes()
             for key in regime_trials.FILES}
    regime_trials.verify_files(data, files)
    race, = [r for r in json.loads(files['forecasts.json'])['races'] if r['id'] == data['race']]
    html = render(data, race, notice=notice, ground=track_details(data, source.parent))
    if output.suffix.lower() != '.html':
        raise ValueError('保存先は .html を指定してください。')
    output.parent.mkdir(parents=True, exist_ok=True)
    f = NamedTemporaryFile('w', dir=output.parent, encoding='utf-8', delete=False)
    temp = Path(f.name)
    try:
        with f:
            f.write(html)
        temp.replace(output)
    finally:
        temp.unlink(missing_ok=True)
    print('展開別の着順・組み合わせ・道中を保存', output, flush=True)


def official_report(studio, code):
    work = studio / 'outputs/release' / code
    snapshot = json.loads((work / 'conditions.json').read_bytes())
    saved = Path(snapshot['conditions']['archive'])
    if (snapshot['raceId'] != code or saved.parent != Path('outputs/race-conditions') / code
            or not re.fullmatch(r'[0-9]{8}T[0-9]+', saved.name)):
        raise ValueError('開催IDと当日条件の保存先が一致しません。')
    source = studio / saved / 'regime-trials.json'
    if (source.read_bytes() != (work / 'v4/regime-trials' / f'{code}.json').read_bytes()
            or json.loads(source.read_bytes())['race'] != code):
        raise ValueError('展開試行の保存版が今回の正式予想と一致しません。')
    build(source, studio / saved / 'forecasts.json', studio.parent / 'work/展開別集計' / code / f'{saved.name}.html',
          notice=snapshot['conditions']['recordedAt'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='保存した regime-trials.json')
    parser.add_argument('output', type=Path, help='作成する HTML')
    parser.add_argument('--forecasts', type=Path, help='同じ保存版の forecasts.json')
    args = parser.parse_args()
    build(args.source, args.forecasts or args.source.with_name('forecasts.json'), args.output,
          notice='保存データから集計')
