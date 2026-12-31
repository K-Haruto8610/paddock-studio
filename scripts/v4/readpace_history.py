"""研究専用。前日までの個別区間から出脚、並走圧、騎手が控えた可能性を測る。

保存元・出走表の照合と入出力は tests/check_readpace_history.py で行う。
このモジュールには着順・指数・先頭の公式時計を渡さない。
"""
from collections import defaultdict
from dataclasses import dataclass
from itertools import groupby
from math import fsum

PLAN = "e51dcdb0ebe24df73470e9d93e1076d183bbc2ee"
# 値の列、観測数の列、収縮のため分母に加える定数。
ITEMS = (("start", "n_start", 2), ("pressure", "n_pressure", 2), ("yield_score", "n_yield", 5))


def require(ok, message):
    if not ok:
        raise ValueError(message)


@dataclass(frozen=True)
class Entry:
    code: str
    number: int
    horse: str
    jockey: str
    distance: int
    surface: int


def split_times(distance, segments):
    """ラップの単位は0.1秒。後の区間の欠測を前の標識に波及させない。"""
    marks = list(range(distance % 200 or 200, distance + 1, 200))
    require(len(marks) >= 3 and [s["end_m"] for s in segments] == marks, "区間終点の不一致")
    times, elapsed = [], 0
    for cell in segments:
        require(type(cell["position"]) is int and cell["zone"] in ("内", "中", "外"), "横位置")
        seconds = cell["lap_s"]
        if seconds is None:
            elapsed = None
        else:
            require(type(seconds) in (float, int) and seconds > 0 and (seconds * 10.0).is_integer(), "区間時計")
            if elapsed is not None:
                elapsed += int(seconds * 10)
        times.append(elapsed)
    return times[:3]


def observations(distance, runners):
    """当時の馬番ごとの (出脚, 並走圧, 譲り)。未観測は None のまま残す。"""
    times = {n: split_times(distance, runs) for n, runs in runners.items()}
    first = [t[0] for t in times.values() if t[0] is not None]
    second = {n: t[1] for n, t in times.items() if t[1] is not None}
    leaders = [n for n, t in second.items() if t <= min(second.values()) + 3]
    result = {}
    for n, (t1, t2, t3) in times.items():
        start, pressure, give = None, None, None
        if t1 is not None and len(first) > 1:
            # 遅い馬の数 − 速い馬の数を他馬の頭数で割ると同着中間順位の式と一致する。
            start = (sum(t > t1 for t in first) - sum(t < t1 for t in first)) / (len(first) - 1)
        if t2 is not None and len(second) > 1:
            pressure = 0
            if n in leaders:
                pairs = [(abs(t2 - second[j]), abs(runners[n][1]["position"] - runners[j][1]["position"]), j)
                         for j in leaders if j != n]
                partners = [p for p in pairs if p[0] <= 1 and p[1] <= 2]
                if partners:
                    pressure = 1
                    j = min(partners)[2]
                    if t3 is not None and times[j][2] is not None:
                        d2, d3 = t2 - second[j], t3 - times[j][2]
                        yielding = n if d3 >= 2 else j
                        zones = ["内中外".index(s["zone"]) for s in runners[yielding][1:3]]
                        if d3 >= 2 and d3 - d2 >= 2 and zones[1] <= zones[0]:
                            give = 1
                        elif d3 <= -2 and d3 - d2 <= -2 and zones[1] <= zones[0]:
                            give = -1
                        else:
                            give = 0
        result[n] = (start, pressure, give)
    return result


def summarize(current, previous, item, penalty):
    used, skipped, values = [], [], []
    for old, obs in previous:
        require(old.code[:8] < current.code[:8], "対象日以後の履歴")
        if item == 2 and old.horse == current.horse:
            skipped.append([old.code, old.number, "same_horse"])
        elif obs[item] is None:
            reason = "no_partner" if item == 2 and obs[1] == 0 else "not_observed"
            skipped.append([old.code, old.number, reason])
        else:
            weight = 1.0 if old.surface == current.surface else 0.5
            if abs(old.distance - current.distance) > 400:
                weight *= 0.5
            used.append([old.code, old.number, weight])
            values.append(weight * obs[item])
    total = sum(r[2] for r in used)
    audit = dict(n=len(used), weight=total, through=used[-1][0][:8] if used else "",
                 used=used, skipped=skipped, no_prior=not previous)
    return fsum(values) / (penalty + total), audit


def history(entries, segments, targets):
    """各日の全予測用の入力を確定した後だけ、当日の各馬の区間を履歴へ加える。"""
    require(set(entries) == set(segments) and targets and set(targets) <= entries.keys(), "履歴の範囲")
    horses, riders = defaultdict(list), defaultdict(list)
    result, details = {}, {}
    for _, group in groupby(sorted(entries), key=lambda c: c[:8]):
        day = list(group)
        for code in day:
            if code not in targets:
                continue
            field = entries[code]
            row = dict(code=code, nums=[h.number for h in field], horses=[h.horse for h in field],
                       jockeys=[h.jockey for h in field])
            details[code] = {}
            for item, (key, count, penalty) in enumerate(ITEMS):
                row[key], row[count], details[code][key] = [], [], []
                for h in field:
                    previous = riders[h.jockey] if item == 2 else horses[h.horse]
                    value, evidence = summarize(h, previous, item, penalty)
                    row[key].append(value)
                    row[count].append(evidence["n"])
                    details[code][key].append(evidence)
            result[code] = row
        for code in day:
            field = entries[code]
            require([e.number for e in field] == sorted(segments[code]) and field
                    and all(e.code == code and e.distance == field[0].distance and e.surface == field[0].surface
                            for e in field), "馬番または競走の不一致")
            obs = observations(field[0].distance, segments[code])
            for h in field:
                horses[h.horse].append((h, obs[h.number]))
                riders[h.jockey].append((h, obs[h.number]))
    return result, details
