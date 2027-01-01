"""LS 2026 の匿名集計から作る報告本文。試行・個票・ファイルは読まない。"""

import math


_SEEDS = ("42", "43", "44", "45")
_ARMS = ("A", "B", "C")
_ENDS = {f"end{m}": f"{m:,}m" for m in range(200, 2001, 200)}
_COURSE = {
    "turf": "芝", "dirt": "ダート",
    **{f"d{m}": f"{m:,}m" for m in range(1200, 2001, 200)},
    "small": "12頭以下", "large": "13頭以上", "corner12": "初角が1・2角", "corner3": "初角が3角",
}
_SPLIT = {
    "early": "600mまで", "middle": "中盤", "late": "残り600mより先",
    "inner": "馬番順の内", "outer": "馬番順の外",
    "few": "既往0〜2件", "many": "既往3件以上", "seen": "学習期に出走", "new": "学習期に出走なし",
}
_MATCH = {"both": "両角で正解", "first_only": "初角だけ正解",
          "fourth_only": "4角だけ正解", "neither": "両角で誤り"}
_LANE = {"lane_in": "内へ", "lane_same": "維持", "lane_out": "外へ"}
_RATE = {*_MATCH, *_LANE, "slow_rate", "speed_cover", "last_cover"}
_SIGNED = {"lead_gap", "lap_gap", "cum_gap", "distance_gap", "slope_pred", "slope_gap",
           "accel_pred", "fade_pred"}
_OBS = {name: name.removesuffix("_pred") + "_actual" for name in
        ("length_first_pred", "length_fourth_pred", "slope_pred", "accel_pred", "fade_pred", *_LANE)}
_OBS["slow_rate"] = "slow_actual"
_REF = {"joint": "copy", "flip": "copy", "pass_crps": "zero", "finish_tau": "fig",
        "win_log": "uniform", "top3_brier": "uniform"}
_REF_LABEL = {"copy": "初角複写", "zero": "同時通過", "fig": "能力順", "uniform": "均等"}
_THROUGH = {
    "joint": "両角の4分類", "flip": "逆転の有無",
    "tau_first": "初角の順位 τ-b", "tau_fourth": "4角の順位 τ-b",
    "length_first_mae": "初角の隊列長 MAE（馬身）",
    "length_fourth_mae": "4角の隊列長 MAE（馬身）",
    "pass_crps": "残り600mの通過差 CRPS（秒）", "last_crps": "上がり差 CRPS（秒）",
    "goal_crps": "ゴール差 CRPS（秒）", "bias": "馬番順の偏り（秒／頭）",
    "early_mae": "前半600mの先頭 MAE（秒）", "cell_log": "展開の対数損失（nat）",
}
# しきい値は登録の表示文言だけに用いる。丸めた表から再判定しない。
_LIMITS = {
    "flip": "差 ≤ 0", "tau_first": "差 ≥ −0.010", "tau_fourth": "差 ≥ −0.010",
    "length_first_mae": "差 ≤ ＋0.50馬身", "length_fourth_mae": "差 ≤ ＋0.50馬身",
    "pass_crps": "差 ≤ ＋0.010秒", "last_crps": "差 ≤ ＋0.010秒",
    "early_mae": "差 ≤ ＋0.05秒", "cell_log": "差 ≤ ＋0.05 nat",
}
_MAIN = {1: "crps", 2: "joint"}
_PACE = ("slow_rate", "slow_actual", "slow_brier")
_SIZES = ("races", "horses", "rows", "pairs")
_EMPTY = "未定義"


def _require(ok):
    if not ok:
        raise ValueError("匿名集計の項目・型・対応に不備があり、作表を中止しました")


def _keys(data, fields):
    _require(isinstance(data, dict) and data.keys() == set(fields))


def _count(value):
    _require(type(value) is int and value >= 0)
    return f"{value:,}"


def _number(value, signed, rate):
    if value is None:
        return _EMPTY
    _require(type(value) in (int, float) and math.isfinite(value))
    if rate:
        value *= 100
    sign = "−" if value < 0 else "+" if signed and value > 0 else ""
    x = abs(value)
    # 小さな差や恒等式の誤差は表示上の0と区別する。
    digits = 3 if rate else 6
    s = f"{x:.4g}" if 0 < x < 10 ** -digits else f"{x:.{digits}f}"
    return sign + s


def _value(x):
    return _number(x, False, False)


def _diff(x):
    return _number(x, True, False)


def _percent(x, signed):
    return _number(x, signed, True) + ("%" if x is not None else "")


def _interval(pair):
    _require(isinstance(pair, list) and len(pair) == 2 and None not in pair)
    lo, hi = map(_diff, pair)
    _require(pair[0] <= pair[1])
    return f"[{lo}, {hi}]"


def _table(headers, rows):
    def line(cells):
        _require(len(cells) == len(headers))
        _require(all(s and not any(c in s for c in "|\r\n") for s in cells))
        return "| " + " | ".join(cells) + " |"

    body = [line(row) for row in rows]
    _require(body)
    return "\n".join([line(headers), line(["---"] + ["---:"] * (len(headers) - 1)), *body])


def _detail(title, *blocks):
    return "\n\n".join([f"<details>\n<summary>{title}</summary>", *blocks, "</details>"])


def _sizes(item):
    return "／".join(_count(item[k]) for k in _SIZES)


def _mark(flag):
    _require(type(flag) is bool)
    return "○" if flag else "**×**"


class _Stage:
    """表示対象を名前で限定し、未掲載の指標・群や想定外の列を残さない。"""

    def __init__(self, number, data):
        _keys(data, ("stage", "metrics", "counts", "point", "interval", "verdict"))
        _require(type(data["stage"]) is int and data["stage"] == number)
        self.number = number
        self.main = _MAIN[number]
        self.metrics = data["metrics"]
        self.counts = data["counts"]
        self.verdict = data["verdict"]
        self.diagnostic = self.verdict == "diagnostic"
        self.point = data["point"]
        self.interval = data["interval"]
        self.arms = _ARMS if number == 2 else ("B", "C")
        self.deltas = ("C-A", "C-B", "B-A") if number == 2 else ("C-B",)
        self.used = {k: set() for k in self.metrics}
        required = set()
        bounds = set()
        if not self.diagnostic:
            bounds.add(self.main + ".C-B")
            if number == 2:
                bounds.update(("joint.C-A", "pass_crps.C-zero"))
                required.update(("bias.C", "joint.C-copy", "flip.C-copy"))
                required.update(f"{name}.C-{arm}" for name in _LIMITS for arm in ("A", "B"))
        _keys(self.point, required | bounds)
        _keys(self.interval, bounds)
        _require(self.verdict in ("advance", "hold", "reject") or (number == 2 and self.diagnostic))
        if not self.diagnostic:
            # 判定とその根拠が矛盾した入力はどちらも本文に出さない。
            _require((self.verdict == "reject") == (not all(self.point.values())))
            _require((self.verdict == "advance") ==
                     (all(self.point.values()) and all(self.interval.values())))

    def read(self, name, group):
        item = self.metrics[name][group]
        _keys(item, (*_SIZES, "value", "delta", "ci", "gain", "series"))
        _sizes(item)
        primary = name == self.main and group == "all"
        observed = name.endswith("_actual")
        arms, contrasts = (("obs",), ()) if observed else (self.arms, self.deltas)
        if name in _REF:
            arms = (*arms, _REF[name])
            contrasts = (*contrasts, "C-" + _REF[name])

        def check_columns(row):
            _keys(row["value"], arms)
            _keys(row["delta"], contrasts)
            for value in (*row["value"].values(), *row["delta"].values()):
                _require((value is None) == (item["races"] == 0))

        check_columns(item)
        _require(group != "all" or item["races"] > 0)
        ci = set(contrasts) if primary or (group == "all" and name in _THROUGH) else set()
        if name == "bias":
            ci.update(arms)
        _keys(item["ci"], ci)
        _keys(item["gain"], contrasts if primary else ())
        _keys(item["series"], _SEEDS if primary or name in _PACE else ())
        for row in item["series"].values():
            _keys(row, ("value", "delta"))
            check_columns(row)
        self.used[name].add(group)
        return item

    def finish(self):
        _require(self.metrics and all(groups and groups == self.metrics[k].keys()
                                      for k, groups in self.used.items()))

    def summary(self):
        if self.diagnostic:
            return ("**非採用の補助診断。** 段階1を通過しなかったため、通しの全表で判定を行わない。"
                    "登録値は参考に限り、Cの見送り・保留は覆さず、Bも繰り上げない。")
        if self.verdict == "reject":
            return "**見送り。** 点推定の条件に届かない項目がある。"
        if self.verdict == "hold":
            return "**保留。** 点推定の条件は満たしたが、必須の95%区間の上端が0以上のため、情報が足りない。"
        if self.number == 1:
            return "**通しの比較へ進む。** 改善率と95%区間の両方が条件を満たした。"
        return "**次の研究候補。** 未知開催での発走前検証を検討できる。正式な移管は別途判断する。"


def _values(stage, title, items, series):
    """同じ指標の実測または単純な参照を対応する行に併記する。"""
    rows = []
    refs = any(k in _REF for _, k, _ in items)
    observed = any(k in _OBS for _, k, _ in items)
    _require(not (refs and observed))
    head = [title, "戦／頭／行／組", *stage.arms, *(k.replace("-", "−") for k in stage.deltas)]
    if refs:
        head.append("参照値（C−参照）")
    if observed:
        head.append("実測")
    for label, name, group in items:
        item = stage.read(name, group)
        obs = None
        if name in _OBS:
            obs = stage.read(_OBS[name], group)
            _require(_sizes(obs) == _sizes(item))
        rate = name in _RATE
        signed = name in _SIGNED

        def show(x):
            return _percent(x, False) if rate else _number(x, signed, False)

        for seed in _SEEDS if series else (None,):
            data = item if seed is None else item["series"][seed]
            row = [label if seed is None else f"{label}・{seed}", _sizes(item)]
            row.extend(show(data["value"][a]) for a in stage.arms)
            row.extend(_number(data["delta"][k], True, rate) for k in stage.deltas)
            if refs:
                if name in _REF:
                    ref = _REF[name]
                    val = show(data["value"][ref])
                    diff = _diff(data["delta"]["C-" + ref])
                    row.append(f"{_REF_LABEL[ref]} {val}（{diff}）")
                else:
                    row.append("対象外")
            if observed:
                if obs is None:
                    row.append("対象外")
                else:
                    truth = obs if seed is None else obs["series"][seed]
                    row.append(show(truth["value"]["obs"]))
            rows.append(row)
    return _table(head, rows)


def _all(stage, labels):
    return _values(stage, "指標", [(v, k, "all") for k, v in labels.items()], False)


def _groups(stage, name, title, labels):
    return _values(stage, title, [(v, name, k) for k, v in labels.items()], False)


def _primary(stage):
    item = stage.read(stage.main, "all")
    head = ["比較", "差", "改善率", "差の95%区間", "点の条件", "上端の条件"]
    if not stage.diagnostic:
        head += ["点", "上端"]
    rows = []
    for key in stage.deltas + (("C-copy",) if stage.number == 2 else ()):
        field = stage.main + "." + key
        label = key.replace("-", "−").replace("copy", "初角複写")
        condition = {"C-copy": "差 < 0", "B-A": "参考"}.get(key, "改善率 ≥ 1%")
        bound = "上端 < 0" if key in ("C-A", "C-B") else "参考"
        row = [label, _diff(item["delta"][key]), _percent(item["gain"][key], True),
               _interval(item["ci"][key]), condition, bound]
        if not stage.diagnostic:
            row.extend(_mark(d[field]) if field in d else "参考" for d in (stage.point, stage.interval))
        rows.append(row)
    return _table(head, rows)


def _secondary(stage):
    head = ["指標", "登録条件", "C−A", "C−B"]
    rows = []
    for name, limit in _LIMITS.items():
        item = stage.read(name, "all")
        row = [_THROUGH[name], limit]
        for key in ("C-A", "C-B"):
            mark = "" if stage.diagnostic else " " + _mark(stage.point[f"{name}.{key}"])
            row.append(_diff(item["delta"][key]) + mark)
        rows.append(row)
    extra = [["逆転", "flip", "C-copy", "C−初角複写", "差 ≤ 0"],
             ["残り600mの通過差 CRPS", "pass_crps", "C-zero", "C−同時通過", "差 < 0秒"],
             ["馬番順の偏り", "bias", "C", "Cの絶対値", "≤ 0.020秒／頭"]]
    fixed = []
    fixed_head = ["指標", "対象", "値", "95%区間", "点の条件", "上端の条件"]
    if not stage.diagnostic:
        fixed_head.extend(("点", "上端"))
    for label, name, key, text, condition in extra:
        item = stage.read(name, "all")
        value = _value(item["value"]["C"]) if key == "C" else _diff(item["delta"][key])
        field = f"{name}.{key}"
        row = [label, text, value, _interval(item["ci"][key]), condition,
               "上端 < 0秒" if key == "C-zero" else "参考"]
        if not stage.diagnostic:
            row.append(_mark(stage.point[field]))
            row.append(_mark(stage.interval[field]) if field in stage.interval else "参考")
        fixed.append(row)
    return "\n\n".join((_table(head, rows), _table(fixed_head, fixed)))


def _overview(first, second):
    c = first.counts
    d = second.counts
    joint = second.read("joint", "all")["value"]
    subtitle = "通し　非採用の補助診断" if second.diagnostic else "段階2　発馬からゴールまでの比較"
    return [
        "## 段階1　直前の馬の情報で、次の200mの予測は良くなるか",
        first.summary(),
        f"**{_count(c['races'])}戦、延べ{_count(c['horses'])}頭、{_count(c['rows'])}行。** "
        "各馬が標識を通った時点までの実測から、次の200mにかかる秒数の分布を予測した。"
        "CRPSは小さいほどよい。各試行と実測の絶対差の平均から、"
        "試行同士の絶対差の平均の半分を引く。同じ試行を組にした場合も含め、128²通りを使う。",
        _all(first, {"crps": "**区間 CRPS（秒）**", "abs_term": "実測との差（秒）",
                     "spread_term": "差し引く項（秒）"}),
        _primary(first),
        "○は条件を満たし、×は未達。点推定を先に見て、全て満たした場合に必須区間の上端を問う。"
        "改善率は1から比較する二つの平均損失の比を引いた値で、正なら改善。判定には丸める前の値を使う。",
        f"## {subtitle}",
        second.summary(),
        f"**{_count(d['races'])}戦の全{_count(d['pairs'])}組。** 途中の実測を使わず、同じ2頭のどちらが"
        "初角と4角で前にいたかを同じ試行で数えた。両角とも一方が先の2通りと、途中で逆転する2通りがある。"
        "4分類のブライアスコアは各予測確率と実際の分類を表す0・1の差の二乗和で、0〜2の小さいほどよい。"
        "初角複写はCの初角順をそのまま4角の予測に使う。",
        _table(["主指標", "A", "B", "C", "初角複写"],
               [["両角の4分類", *(_value(joint[a]) for a in (*_ARMS, "copy"))]]),
        _primary(second),
        "### 通しの比較を補う登録条件" + ("（参考のみ）" if second.diagnostic else ""),
        "逆転は前後関係が入れ替わる確率の二値ブライアスコア。順位の一致度 τ-b は大きいほどよい。"
        "平均絶対誤差（MAE）、ブライアスコア、CRPS、対数損失は小さいほどよい。"
        "同時通過は全組の残り600mでの秒差を0と予測する参照。馬番順の偏りは外へ1頭分進むごとの"
        "通過秒の傾きについて、予測と実測の期間平均の差を絶対値にした。",
        _secondary(second),
    ]


def _scope(first, second):
    fields = ("days", *_SIZES, "missing", "missing_end")
    a, b = first.counts, second.counts
    _keys(a, (*fields, "affected"))
    _keys(b, (*fields, "reliability", "correct", "first_error", "slow", "cells"))
    for k in ("reliability", "correct", "first_error", "slow", "cells"):
        _keys(b[k], _ARMS)
    for counts in (a, b):
        _keys(counts["missing_end"], _ENDS)
    rows = [[name, *(_count(x[k]) for k in ("days", *_SIZES, "missing"))]
            for name, x in (("条件付き", a), ("通し", b))]
    return _detail(
        "対象件数、欠測、始点で自馬より先に通過していた全頭数",
        _table(["予測", "日", "戦", "延べ頭", "採点した馬別区間", "全組", "欠測区間"], rows),
        "全組は対象戦の出走馬から作る組数。段階1の採点単位は馬別区間。"
        "最初の200mは次の区間を予測するための観測に使うので、条件付きの採点には含まない。"
        "末尾の欠測は該当馬の該当区間だけを外す。"
        f"誰かの通過が欠けた始点で、他馬の予測に影響し得た有効行は{_count(a['affected'])}行。",
        _table(["区間終点", "条件付きの欠測", "通しの欠測"],
               [[label, _count(a["missing_end"][k]), _count(b["missing_end"][k])]
                for k, label in _ENDS.items()]),
        "先着頭数には、始点の標識を自馬より早く通過した全馬を数える。自馬と同時に通過した馬は含めない。"
        "このうち、自馬の直前の通過時刻にいた馬だけがCの追加情報の相手になる。"
        "始点の欠測有無は採点後の感度分析でのみ使う。",
        _groups(first, "crps", "条件付き CRPS（秒）",
                {"ahead0": "先着なし", "ahead1": "先着1頭", "ahead2": "先着2頭以上",
                 "clean": "全馬の通過あり", "affected": "通過に欠測あり"}),
    )


def _through_values(stage):
    ci = []
    for name, label in _THROUGH.items():
        if name != "joint":
            bounds = stage.read(name, "all")["ci"]
            ci.append([label, *(_interval(bounds[k]) for k in stage.deltas)])
    absolute = stage.read("bias", "all")["ci"]
    return _detail(
        "通しの各方式の値と差、開催日を再抽出した95%区間",
        "逆転の参照は初角複写、残り600mの通過差の参照は同時通過。参照値の括弧内はCとの差。"
        "馬番順の偏りは各方式で絶対値を取ってから方式間の差を出す。",
        _all(stage, {k: v for k, v in _THROUGH.items() if k != "joint"}),
        "2頭の秒差は馬番が小さい方から大きい方を引く。上がりは最後の600mの所要秒。"
        "実測には走破秒と推定上がりを使う。同じ走りの通過差と上がり差を足せばゴール差になるが、"
        "CRPS同士は加算できない。ゴール差のCRPSは誤差の相殺を見るための参考値。",
        _table(["差の95%区間", "C−A", "C−B", "B−A"], ci),
        "次の区間は各方式単独の偏り。開催日を引き直すごとに再び平均してから絶対値を取る。",
        _table(["95%区間（秒／頭）", *_ARMS],
               [["馬番順の偏り", *(_interval(absolute[a]) for a in _ARMS)]]),
        "初角は最初に通過順が記録された角を指す。実測は両角の通過表の順で、併走群内の順序は厳密な先着差とは限らない。"
        "次はどちらかの角で同じ併走群だった組を外した場合。どちらの参照も初角複写。",
        _values(stage, "併走を除く", [("両角の4分類", "joint", "clear"),
                                   ("逆転の有無", "flip", "clear")], False),
    )


def _breakdowns(first, second):
    return _detail(
        "二つの主指標を系列別、路盤・距離・頭数・初角別に比較",
        "系列は乱数の組。各系列で1戦につき128本を使い、同じ競走を4回分の戦数には数えない。",
        _values(first, "条件付き・系列", [("CRPS（秒）", "crps", "all")], True),
        _values(second, "通し・系列", [("両角の4分類", "joint", "all")], True),
        _groups(first, "crps", "条件付き CRPS（秒）", _COURSE),
        _groups(second, "joint", "通しの4分類", _COURSE),
    )


def _laps(first, second):
    common = []
    against = []
    for key, label in _ENDS.items():
        through = second.read("crps", key)
        if key == "end200":
            cond = ["対象外"] * 3
        else:
            item = first.read("crps", key)
            _require(_sizes(item) == _sizes(through))
            cond = [_value(item["value"]["B"]), _value(item["value"]["C"]), _diff(item["delta"]["C-B"])]
        values, delta = through["value"], through["delta"]
        common.append([label, _sizes(through), *cond, _value(values["B"]), _value(values["C"]),
                       _diff(delta["C-B"])])
        against.append([label, _sizes(through), _value(values["A"]), _diff(delta["C-A"]), _diff(delta["B-A"])])
    return _detail(
        "各200mの時計の予測、区間・馬の違い、速度と上がりの幅",
        "区間終点ごとのCRPS（秒）。条件付きは観測済みの途中経過を使う。通しは発馬から自分で走った"
        "経過しか使わない。400m終点からは対応する同じ行で比較する。",
        _table(["終点", "戦／頭／行／組", "条件付きB", "条件付きC", "C−B", "通しB", "通しC", "C−B"], common),
        _table(["終点", "戦／頭／行／組", "通しA", "通しC−A", "通しB−A"], against),
        "中盤は区間終点が600m超で残り600m地点まで。馬番順は欠番を詰め、"
        "頭数の半分以下を内、それより大きい番号を外とした。既往は基礎モデルの観測数。"
        "学習期の出走は上半期の学習対象に同じ馬が含まれたかを表す。",
        "次の2表の「600mまで」で、条件付きは400m・600m終点の2区間、"
        "通しは発馬から最初の200mも含む3区間を集計した。",
        _groups(first, "crps", "条件付き CRPS（秒）", {"all": "全体", **_SPLIT}),
        _groups(second, "crps", "通し CRPS（秒）", {"all": "全体", **_SPLIT}),
        "速度は200mを区間秒で割った値。幅は試行の第75百分位と第25百分位の差。被覆率は両端を含む"
        "その範囲に実測が入った割合で、数値が大きいほど正確だとは限らない。",
        _all(first, {"speed_width": "条件付きの速度幅（m/s）", "speed_cover": "速度の被覆率"}),
        _all(second, {"speed_width": "通しの速度幅（m/s）", "speed_cover": "速度の被覆率",
                      "last_width": "上がりの幅（秒）", "last_cover": "上がりの被覆率"}),
    )


def _corners(stage):
    counts = stage.counts
    for a in _ARMS:
        _keys(counts["correct"][a], _MATCH)
        _require(len(counts["reliability"][a]) == 10)
    bands = []
    for idx in range(10):
        text = f"{10 * idx}〜{10 * (idx + 1)}%"
        row = [text]
        for a in _ARMS:
            band = counts["reliability"][a][idx]
            _keys(band, ("count", "pred", "actual"))
            row.append(_count(band["count"]))
            for k in ("pred", "actual"):
                _require((band[k] is None) == (band["count"] == 0))
            row.append("／".join(_percent(band[k], False) for k in ("pred", "actual")))
        bands.append(row)
    return _detail(
        "両角の前後の正誤、逆転確率と実現率、隊列長",
        "2頭の前後の一致を両角で調べた。予測の同秒は馬番順。割合は組ごとに試行を平均し、"
        "競走内の組を等重み、最後に競走を等重みとする。件数は組×4系列×128試行の延べ数で、"
        "この延べ数から直接求めた率とは重みが異なる。",
        _all(stage, _MATCH),
        _table(["延べ件数", *_ARMS],
               [[label, *(_count(counts["correct"][a][k]) for a in _ARMS)] for k, label in _MATCH.items()]),
        "各方式の予測した逆転確率の帯ごとに、組×系列を1件として平均。下端を含み、上端は100%だけを含む。"
        "同じ帯でも各方式で該当する組が異なる。各欄は予測した確率の平均／実際に逆転した割合。",
        _table(["逆転確率", "A件数", "A予測／実現", "B件数", "B予測／実現", "C件数", "C予測／実現"], bands),
        "隊列長は先頭から頭数の80%を切り上げた順位までの馬身。予測は隣り合う通過秒差を角ごとの"
        "記号幅に近似して馬身に換算した試行中央値、実測は通過表記号からの換算値。各戦の値を平均した。",
        _all(stage, {"length_first_pred": "初角（馬身）", "length_fourth_pred": "4角（馬身）"}),
    )


def _pace(stage):
    cells = stage.counts["cells"]
    slow = stage.counts["slow"]
    fields = ("total", "filled", "empty", "trials", "representatives")
    for arm in _ARMS:
        _keys(cells[arm], fields)
        _keys(slow[arm], _SEEDS)
        for row in slow[arm].values():
            _keys(row, ("miss", "false_alarm"))
    return _detail(
        "馬番順の傾き、展開別の試行と代表、スローの予測",
        "各競走で馬番順に対して残り600mの通過秒を直線回帰。予測は各馬の試行平均を使った。"
        "正の傾きは外の馬ほど通過秒が大きいことを示す。傾きの差には符号を残した。",
        _all(stage, {"slope_pred": "傾き（秒／頭）", "slope_gap": "予測−実測（秒／頭）"}),
        "出走頭数をnとし、初角の先頭馬と同じ試行の前半600m時計の3区分を組み合わせる。"
        "発走前の境界で下端未満、両端を含む中央、上端超に分け、1戦1系列で3n通り。"
        "表は全戦・全系列の合計。実現は試行が1本以上ある組み合わせを指す。",
        _table(["方式", "全組合せ", "実現", "空", "試行本数", "代表数"],
               [[a, *(_count(cells[a][k]) for k in fields)] for a in _ARMS]),
        "該当本数がmなら確率はm/128。その中の各馬の4角3番手以内確率はmを分母とする。代表は"
        "順位の動きが群平均に最も近い元の1本。空なら確率0で、条件付き確率と代表はない。"
        "展開の対数損失だけは (m＋1/(3n))/129 を用い、実測の先頭が複数なら負の自然対数を馬平均する。",
        "スローは前半600mの先頭時計とコース標準との差が共通尺度の上限以上の場合。"
        "展開用の3区分とは境界が異なる。試行割合は128本のうちスローになった比率の平均で、"
        "ブライアスコアは各戦の割合と実測の0・1との二乗差の平均。",
        _all(stage, {"slow_rate": "スローの試行割合", "slow_brier": "ブライアスコア"}),
        _values(stage, "指標・系列", [("試行割合", "slow_rate", "all"),
                                   ("ブライアスコア", "slow_brier", "all")], True),
        "見逃しと誤報は試行の時計の中央値から各戦を一つに分類して数えた。"
        "見逃しは実測だけ、誤報は予測だけがスローだった戦数。",
        _table(["系列", "A見逃し", "A誤報", "B見逃し", "B誤報", "C見逃し", "C誤報"],
               [[s, *(_count(slow[a][s][k]) for a in _ARMS for k in ("miss", "false_alarm"))] for s in _SEEDS]),
    )


def _finish(stage):
    return _detail(
        "最後の600mの速度変化と着順の参考指標",
        "終盤の3区間の速度を順に1、2、3とし、加速は2と1の差、失速は2と3の差。"
        "正ならそれぞれ加速・失速を表す。各試行で差を求めてから中央値を取り、馬ごとの値を平均した。"
        "末尾の個別ラップが欠けた馬は該当量だけを外した。",
        _all(stage, {"accel_pred": "残り400〜200mの加速（m/s）", "accel_mae": "加速のMAE（m/s）",
                     "fade_pred": "最後の200mの失速（m/s）", "fade_mae": "失速のMAE（m/s）"}),
        "着順の一致度 τ-a は各馬の試行平均順位と確定着順を比べる。同順位の寄与は0、分母は全組。"
        "大きいほど一致し、参照は発走前の能力順。勝者の対数損失と3着以内のブライアスコアは小さいほどよい。"
        "n頭なら全馬均等の確率は順に1/nと3/nで、予測には該当本数にこの値を足して129で割った確率を使う。"
        "3着同着は全て含む。着順は採否に使わない。",
        _all(stage, {"finish_tau": "着順 τ-a", "win_log": "勝者の対数損失（nat）",
                     "top3_brier": "3着以内のブライアスコア"}),
    )


def _trace(stage):
    blocks = [
        "時計のずれは試行中央値−実測で、正なら予測が遅い。MAEは各差の絶対値を平均したもの。"
        "先頭区間は連続する標識の先頭時計の差。途中で先頭馬が替わり得る。"
        "公式の先頭時計と、各馬の観測済みの個別ラップから得た区間秒・累積秒を分けた。"
    ]
    for name, label in (("lead", "先頭の区間"), ("lap", "各馬の区間"), ("cum", "各馬の累積")):
        blocks.append(_groups(stage, name + "_gap", label + "・ずれ（秒）", _ENDS))
        blocks.append(_groups(stage, name + "_mae", label + "・MAE（秒）", _ENDS))
    errors = stage.counts["first_error"]
    labels = {**_ENDS, "none": "該当なし", "missing": "末尾未観測"}
    for a in _ARMS:
        _keys(errors[a], _SEEDS)
        for s in _SEEDS:
            _keys(errors[a][s], labels)
    blocks.extend([
        "各馬の区間絶対誤差が初めて0.5秒以上となった終点を数えた。0.5秒は表示刻みの5倍を置いた"
        "診断用の目印。観測済み区間で該当すればそこを数え、なければ全区間観測と末尾未観測を分けた。"
        "各欄は系列42／43／44／45の順の延べ頭数。",
        _table(["初めてずれた区間の終点", "A", "B", "C"],
               [[label, *("／".join(_count(errors[a][s][k]) for s in _SEEDS) for a in _ARMS)]
                for k, label in labels.items()]),
    ])
    return _detail("先頭・各馬の時計のずれと、初めて区間誤差が0.5秒に達した時点", *blocks)


def _travel(stage):
    blocks = [
        "横移動は前の標識からの位置番号の減少・不変・増加。観測では内側の−1も位置として数え、"
        "予測では標識を通った秒の更新後の仮想進路を使う。位置番号を距離には変換しない。"
        "発馬時の実測位置を置けないので400m終点から数える。率は試行確率と観測の実現率を示す。",
    ]
    later = {k: v for k, v in _ENDS.items() if k != "end200"}
    for name, label in _LANE.items():
        blocks.append(_groups(stage, name, label + "・終点", later))
    blocks.extend([
        "ブライアスコアは三つの方向の確率と実際の移動を表す0・1の二乗差の和。小さいほどよい。",
        _groups(stage, "lane_brier", "横移動の3分類", later),
        "実走距離は曲線の外回りを含み、標識をまたぐ分を按分した。ずれは試行中央値−記録値。"
        "距離・横移動の記録は個別ラップとは別に有効性を判定した。",
        _groups(stage, "distance_gap", "実走距離のずれ（m）", _ENDS),
        _groups(stage, "distance_mae", "実走距離のMAE（m）", _ENDS),
    ])
    return _detail("横移動の予測と実現率、実走距離", *blocks)


_CONSTRAINTS = {
    "all": "全体", "brake": "制動あり", "no_brake": "制動なし",
    "outside": "外回りあり", "no_outside": "外回りなし",
    "both": "両方あり", "brake_only": "制動だけ", "outside_only": "外回りだけ", "neither": "両方なし",
}


def _consistency(period, record):
    _keys(record, ("races", "series", "B", "C"))
    races, series = _count(record["races"]), _count(record["series"])
    terms = ("carry", "clip", "accel", "follow")
    errors = []
    rows = []
    for a in ("B", "C"):
        r = record[a]
        _keys(r, ("max_error_s", "groups"))
        _keys(r["groups"], _CONSTRAINTS)
        _require(r["max_error_s"] is not None)
        errors.append(a + " " + _value(r["max_error_s"]) + "秒")
        for group, label in _CONSTRAINTS.items():
            stats = r["groups"][group]
            fields = ("mean_s", "mae_s", "p95_s", *terms, "warning")
            _keys(stats, ("count", *fields))
            n = _count(stats["count"])
            for k in fields:
                _require((stats[k] is None) == (stats["count"] == 0))
            _require(type(stats["warning"]) is bool or stats["warning"] is None)
            notice = " **注意**" if stats["warning"] else ""
            rows.append([a + "・" + label + notice, n, _diff(stats["mean_s"]),
                         _value(stats["mae_s"]), _value(stats["p95_s"]), *(_diff(stats[k]) for k in terms)])
    return (
        f"**{period}　{races}戦・{series}系列**　実現秒と目標秒の差から4項の和を引いた最大絶対誤差は"
        + "、".join(errors) + "。登録上限は10⁻¹⁰秒。",
        _table(["方式・区分", "延べ区間", "平均差", "絶対差平均", "絶対差95百分位",
                "持越し", "速度制限", "加減速", "前馬制動"], rows),
    )


def _constraints(stage, train, run, ranges):
    groups = {"all": "全体", "inner": "内", "outer": "外"}
    measures = {"denied": "進路拒否（回）", "brake": "制動（回）",
                "brake_m": "制動量（m）", "outside_m": "余分な距離（m）"}
    items = [(f"{label}・{where}", k, group) for k, label in measures.items() for group, where in groups.items()]
    phases = {"fit": "上半期の回帰", "train": "上半期の通し", "conditional": "下半期の条件付き",
              "run": "下半期の通し"}
    _keys(ranges, phases)
    range_rows = []
    for key, phase in phases.items():
        r = ranges[key]
        _keys(r, ("B", "C"))
        for a in ("B", "C"):
            _keys(r[a], ("outside", "clipped"))
        range_rows.append([phase, *(_count(r[a][k]) for a in ("B", "C") for k in ("outside", "clipped"))])
    return _detail(
        "進路の競合、制動と外回り、目標秒と走行後の秒の差、学習範囲外の入力",
        "下半期の通し。各馬の一走の合計を試行平均し、全体と馬番順の内外に分けた。"
        "進路変更を拒まれた回数と前が詰まって制動した回数は、該当する秒刻みの数。"
        "制動回数は、前馬との間隔を守るために1秒分の前進距離が10⁻⁹mを超えて短くなった刻みを数える。"
        "同じ区間に重なっただけで誤差の原因とは断定できない。",
        _values(stage, "一走あたり", items, False),
        "以下はB・Cで始点が200m以降の区間を、試行を含め1件ずつ等重みで数えた。"
        "実現秒はシミュレーション内の所要秒。平均差は実現秒−目標秒で、正なら目標より遅い。"
        "右の4列は前の速度目標の持越し、速度範囲の制限、実速の加減速制約、前馬による制動の平均寄与。"
        "時間の単位は全て秒。区間の制動量が0mを超えれば「制動あり」、"
        "外回り距離が0mを超えれば「外回りあり」とした。ここでは回数の判定に使う10⁻⁹mの境界を使わない。"
        "各方式の最後の4行は二つの条件の組み合わせを重複なく分けたもの。",
        "**注意**は平均差の絶対値が0.20秒超、または絶対差平均が0.40秒超の表示。"
        "仮説の採否や再調整には使わない。平均差が小さくても学習した混雑の影響に制動が重なる可能性は残る。",
        *_consistency("上半期", train),
        *_consistency("下半期", run),
        "学習期の最小・最大を外れた入力と、標準化後に±4で打ち切った入力の延べ要素数。"
        "分母は下表の延べ行数にBは30列、Cは32列を掛けた全入力要素数。"
        "通しは試行ごとに数えた。条件付きは同じ馬・始点の入力を各系列で1回ずつ数え、"
        "採点した9,171行に、始点まで観測できて次のラップが欠測の1行を加えた。",
        _table(["入力", "登録上の延べ行数の内訳", "B全要素数（30列）", "C全要素数（32列）"],
               [[name, expression, _count(n * 30), _count(n * 32)] for name, expression, n in (
                   (phases["fit"], "11,261行", 11_261),
                   (phases["train"], "11,261行×128本", 11_261 * 128),
                   (phases["conditional"], "9,172行×4系列", 9_172 * 4),
                   (phases["run"], "9,174行×4系列×128本", 9_174 * 4 * 128),
               )]),
        _table(["入力", "B範囲外", "B打ち切り", "C範囲外", "C打ち切り"], range_rows),
    )


def render(stage1, stage2, train_consistency, run_consistency, ranges) -> str:
    """匿名の5辞書を読み、報告書にそのまま差し込む Markdown だけを返す。"""
    first = _Stage(1, stage1)
    second = _Stage(2, stage2)
    _require((first.verdict != "advance") == second.diagnostic)
    blocks = _overview(first, second)
    blocks.extend([
        "## 比較の内訳と診断",
        ("**通しの全項目は非採用の補助診断。** " if second.diagnostic else "")
        + "以下の詳細で判定を変更しない。対象は戦数／延べ頭数／行数／組数の順。"
        "行は馬別区間、先頭時計だけは戦別区間を数える。組の表の頭数はその組に登場した馬を"
        "戦内で重複なく数えた。使わない単位は0。系列や試行を分母に含む場合は個別に記す。",
        "馬別区間は各馬の有効区間を平均し、戦内で馬または組を等重み、最後に該当戦を等重みとした。"
        "件数0の群や分母0の率は「未定義」、参照・実測・予測の設定がない欄は「対象外」。"
        "方式間の差は左の方式から右の方式を引き、%で示す率の差はパーセントポイント。",
        _scope(first, second),
        _through_values(second),
        _breakdowns(first, second),
        _laps(first, second),
        _corners(second),
        _pace(second),
        _finish(second),
        _trace(second),
        _travel(second),
        _constraints(second, train_consistency, run_consistency, ranges),
    ])
    first.finish()
    second.finish()
    return "\n\n".join(blocks) + "\n"
