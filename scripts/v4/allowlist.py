"""v4 A0 の許可リスト（docs/race-simulator-v4-design.md 6.2・7.2）と、その検査。

遷移表（outputs/v4/transitions.pkl）に入れてよい列を家族ごとに列挙する。check() は、許可リストにない列、または禁止の名前
（オッズ・人気・払戻・賞金・馬体重の当日値と増減・脚質判定・day_clock・外部の予想値）に当たる列が 1 つでもあれば止める。
家族の中身は 7.2 の表のとおり。7.2 の表にない列は、6.0 で「文脈の列に入れる」とされた見習いの区分と、6.3 の S0 の状態の
「過去走のスタイル」だけを足した。予約の列（figure_pre・figure_sd、B1 の後に入る）は、無くても検査を通す。
"""
import re

FAMILIES = {
    # 識別：RACE_CODE、UMABAN、馬 ID、騎手、調教師、date、区間の番号と区分、騎乗 ID（置換の単位）
    'id': ['RACE_CODE', 'UMABAN', 'horse', 'jockey', 'trainer', 'date', 'seg_no', 'seg_cat', 'seg_from', 'seg_to', 'ride_id'],
    # 状態（始点、6.3 の規則）
    'state': [
        'rank_start',        # 正規化順位
        'gap_start',         # 先頭からの秒差
        'gap_ahead',         # 前の馬との秒差（始点で先に通過した馬のうち直前の馬）
        'n_ahead_03',        # 前 0.3 秒以内の頭数（始点で先に通過した馬だけ）
        'gap_behind_prev',   # 後ろの馬との差（ひとつ前の観測点）
        'lane_start',        # 併走群の中の位置（補助）
        'dist_remaining',    # 残り距離
        'seg_len',           # 区間の長さ
        'pace_actual',       # 実測のペース（始点より手前の標識までの先頭の累積時刻 − コース標準）
        'pace_actual_z',     # 実測のペースを標識ごとの中央値・IQR で標準化した値（判断 4。3 分位はこれで作る）
        'pace_mark',         # その標識の位置（スタートからの m）
        'pace_expected',     # 予想のペース（全レース版のペース期待 pe_public、pace_expect.py）
        'effort_proxy',      # 自分の先行努力の代理（始点の秒差 − 過去走の同区分の平均）
        'past_first_rank',   # 過去走のスタイル（S0 の状態）：最初の観測点の正規化順位の指数加重平均
        'past_lead_rate',    # 過去走のスタイル：最初の観測点で先頭だった割合
        'past_first_n',      # 過去走のスタイル：数えた過去走の数
    ],
    # 文脈
    'context': ['distance', 'surface', 'venue', 'track', 'kind', 'going', 'cls', 'field', 'waku', 'minarai',
                'weight', 'age', 'sex', 'blinker',   # 判断 3：斤量・年齢・性・ブリンカー（そのレースでの着用）。発走前に分かる
                'seg_max_curv', 'seg_grad', 'seg_grad_avail'],
    # 能力（前日まで）
    'ability': ['rating_pre'] + [f'past_{k}{c}' for k in 'rgl' for c in (1, 2, 3, 4)] + ['past_last3', 'bw_prior', 'bw_prior_imputed'],
    # 行動（終点 − 始点）
    'action': ['d_rank', 'd_gap'],
    # 行動の離散ラベル（前進 +1 ／維持 0 ／後退 −1、Δ秒差の ±0.2 秒。感度は ±0.1・±0.3）
    'label': ['act_02', 'act_01', 'act_03'],
}
RESERVED = {'ability': ['figure_pre', 'figure_sd']}  # B1 の後に入る（6.2 の定義どおり観測前の予測分布）
FORBIDDEN = re.compile(r'odds|ninki|popular|harai|payout|prize|shokin|zogen|bataiju|bw_today|kyakushitsu|clock_full|clock_prior'
                       r'|day_clock|mining|yoso', re.I)


def allowed():
    out = {}
    for fam, cols in FAMILIES.items():
        for c in cols + RESERVED.get(fam, []):
            if c in out:
                raise ValueError(f'{c} listed in two families')
            out[c] = fam
    return out


def check(columns):
    """許可リストの検査。違反があれば SystemExit。戻り値は {家族: 実際にある列}。"""
    allow = allowed()
    columns = list(columns)
    bad = [c for c in columns if c not in allow]
    banned = [c for c in columns if FORBIDDEN.search(c)]
    if bad or banned:
        raise SystemExit(f'allowlist violation: not listed {bad}, forbidden names {banned}')
    present = {}
    for c in columns:
        present.setdefault(allow[c], []).append(c)
    missing = [c for fam, cols in FAMILIES.items() for c in cols if c not in columns]
    return {'families': present, 'listed_but_absent': missing, 'reserved_absent': [c for cs in RESERVED.values() for c in cs if c not in columns]}


def self_test():
    """検査そのものが止まることの確認：許可にない列・禁止の名前の列を足すと止まる。"""
    base = list(allowed())
    for extra in ('TANSHO_ODDS', 'bataiju_today', 'zogen_sa', 'clock_full', 'something_else'):
        try:
            check(base + [extra])
        except SystemExit:
            continue
        raise AssertionError(f'allowlist check did not stop on {extra}')
    return True
