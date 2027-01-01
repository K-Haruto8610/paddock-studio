"""登録した A/B/C の一走、標識の記録、展開の原試行と整合検査。実測は受け取らない。"""
from copy import copy
from hashlib import sha256
import sys
from threading import Lock

from learned_env import rb, sm
import numpy as np
import learned_model as lm
from learned_motion import (Archive, PARTS, PEERS, State, TOL, departure, match,
                            request, require, start, step)

K = 128
SEEDS = (42, 43, 44, 45)
_MONITOR = Lock()


def _equal(a, b, label):
    """入力順の交換、原走の再生、既存の対照との照合に共通の許容差。"""
    if isinstance(a, dict):
        require(isinstance(b, dict) and a.keys() == b.keys(), label)
        for key in a:
            _equal(a[key], b[key], f"{label}.{key}")
    elif isinstance(a, (list, tuple)):
        require(type(a) is type(b) and len(a) == len(b), label)
        for left, right in zip(a, b, strict=True):
            _equal(left, right, label)
    elif isinstance(a, np.ndarray):
        require(isinstance(b, np.ndarray) and a.shape == b.shape and a.dtype.kind == b.dtype.kind, label)
        if np.issubdtype(a.dtype, np.floating):
            missing = np.isnan(a)
            require(np.array_equal(missing, np.isnan(b)), label)
            match(a[~missing], b[~missing], label)
        else:
            require(np.array_equal(a, b), label)
    elif hasattr(a, "equals"):  # 発走前の race は Series
        require(a.equals(b), label)
    elif isinstance(a, (float, np.floating)):
        match(a, b, label)
    else:
        require(a == b, label)


def _control(bundle, card, code, seed, book):
    """#58 本体には介入せず、step が値を返す時点の確定済み状態を読む。"""
    sim = copy(bundle["sim"])
    sim.dynamics, sim.spread = "sustain", "intent"
    prev = start(K, len(book.nums))

    def observer(frame_code, offset, result):
        nonlocal prev
        frame = sys._getframe(1)
        require(frame.f_code is frame_code is sm.Motion.step.__code__, "A の観測元")
        local = frame.f_locals
        motion = local["self"]
        require(np.array_equal(motion.nums, book.nums) and motion.distance == book.distance,
                "A の運動対象")
        old = State(local["x"], local["lane"], local["v"], prev.prev, local["energy"])
        active = old.x < motion.distance
        new = State(motion.x, motion.lane, motion.v, np.where(active, result["advance"], prev.prev),
                    motion.reserve)
        ratio = local["ratio"]
        free = np.where(active, result["wantedSpeed"] / ratio, 0.)
        # q,h の分解は A で使わない。
        book.observe(old, new, dict(result, ratio=ratio, w=free, q=free, h=free))
        prev = new

    # rb.predict の乱数起点を指定して必ず戻す。並列実行は競走単位で別プロセス。
    with _MONITOR:
        m = sys.monitoring
        fn = sm.Motion.step.__code__
        event = m.events.PY_RETURN
        tool = 3
        m.use_tool_id(tool, "learned transfer A")
        original = rb.SEED
        try:
            m.register_callback(tool, event, observer)
            m.set_local_events(tool, fn, event)
            rb.SEED = seed
            source = rb.predict(sim, code, card, bundle["model"])
        finally:
            rb.SEED = original
            m.set_local_events(tool, fn, 0)
            m.register_callback(tool, event, None)
            m.free_tool_id(tool)
    require("dynamics" not in vars(sim) and "spread" not in vars(sim), "A の指定が未消費")
    book.finish(prev)
    res = source["res"]
    match(res["motion"]["restart"], book.restart, "A の再加速")
    return res, source["ids"], source["prob"]


def _start_values(prep, draws):
    """保存と識別子で列順・配列順を共用。スカラー H も shape (1,) で残す。"""
    values = (prep["std"], prep["M"], prep["F"], prep["I"], prep["f"], prep["rating_pre"],
              prep["H"], draws["P"], draws["u"], draws["noise"])
    return tuple(np.ascontiguousarray(v, dtype=np.float64) for v in values)


def _start_key(code, seed, prep, draws):
    """実際に呼んだ推論の共通入力、発馬式と全標本を B/C 間で対応付ける。"""
    f = prep["field"]
    h = sha256(repr((code, seed, f.attrs["race"].to_dict(), f.to_dict("list"))).encode("utf-8"))
    for value in _start_values(prep, draws):
        h.update(value.tobytes("C"))
    return h.hexdigest()


def _as_result(code, prep, book, final, template, std600):
    data, marks = book.data, book.marks
    f = prep["field"]
    times, pts = data["times"], data["point_times"]
    lead = times.min(2)
    gap = {name: t - t.min(axis=1, keepdims=True) for name, t in pts.items()}
    lane = {name: a for name, a in data["point_lanes"].items()
            if any(part.startswith("c") for part in name.split("+"))}
    gaps = times - lead[:, :, None]
    res = dict(code=code, race=f.attrs["race"], D=float(marks[-1]), K=K,
               nums=book.nums, horses=f.horse.astype(str).tolist(), jockeys=f.jockey.astype(str).tolist(),
               points=book.points, gap=gap, lane=lane, lead=lead, P=lead[:, 2] - std600,
               lead600=lead[:, 2], marks=marks, mark_gap={p: gaps[:, j] for j, p in enumerate(marks)},
               pe=float(f.pace_expected.iloc[0]), template={k: template[k] for k in ("races", "share")},
               field_avg=prep["field_avg"],
               motion=dict(reserve=final.reserve, outside=data["outside_m"].sum(1), restart=book.restart))
    return sm.crossings.finish(res)


def _learned(bundle, code, models, arm, seed, template, marks, nums, sample):
    prep = lm.prepare(bundle, code)
    f = prep["field"]
    race = f.attrs["race"]
    require(race.date == code[:8] and f.RACE_CODE.eq(code).all()
            and f.equals(bundle["cards"][code]["field"].sort_values("UMABAN").reset_index(drop=True))
            and np.array_equal(nums, f.UMABAN), "B/C の発走前入力・時点・馬番")
    std600 = bundle["cards"][code]["std600"]
    match(prep["std"][2], std600, "標準秒")
    draws = lm.draws(bundle, code, prep, seed)
    n = len(nums)
    require(draws["P"].shape == (K,) and draws["u"].shape == (K, n)
            and draws["noise"].shape == (K, len(marks) - 1, n)
            and np.isfinite(draws["noise"]).all(), "抽選表")
    key = _start_key(code, seed, prep, draws)
    opening = departure(prep["std"][0], draws)
    course = sm.local_course(race.venue, race.track, float(race.distance))

    def choose(times, k, j, i):
        return lm.predict_at(prep, models, arm, times, draws["noise"], k, j, i)

    book = Archive(nums, K, marks, list(template["points"]), choose=choose, sample=sample)
    state = start(K, n)
    for _ in range(int(race.distance)):
        if (state.x == race.distance).all():
            break
        q = request(state.x, opening, book.cruise)
        require(np.isfinite(q).all() and (q[state.x < race.distance] > 0.).all(), "未設定の希望速度")
        fresh, ev = step(state, nums, float(race.distance), q, sm.local_curvature(course, state.x))
        book.observe(state, fresh, ev)
        state = fresh
    book.finish(state)
    require(_start_key(code, seed, prep, draws) == key, "発走後に入力または抽選が変化")
    book.data["start_values"] = _start_values(prep, draws)
    return _as_result(code, prep, book, state, template, std600), book, key


def _cells(res, cuts):
    lo, hi = cuts
    require(np.isfinite([lo, hi]).all() and lo < hi, "時計区分")
    first = res["gap"][res["points"][1][0]].argmin(1)
    t = res["lead600"]
    ids = 3 * first + np.where(t < lo, 0, np.where(t > hi, 2, 1))
    n = len(res["nums"])
    counts = np.bincount(ids, minlength=n * 3).reshape(n, 3)
    reps = np.full((n, 3), -1, dtype=int)
    top3 = np.full((n, 3, n), np.nan)
    last = res["gap"][sm.corner_of(res)[4]]
    third = np.argsort(np.argsort(last, axis=1, kind="stable"), axis=1) < 3
    for cell in np.flatnonzero(counts):
        ix = np.flatnonzero(ids == cell)
        a, b = divmod(int(cell), 3)
        reps[a, b] = ix[sm.medoid(rb.subset(res, ix))]
        top3[a, b] = third[ix].mean(0)
    return dict(ids=ids, counts=counts, prob=counts / res["K"], representatives=reps, top3=top3)


def _simulate(bundle, code, models, seed, arm, sample):
    require(isinstance(code, str) and len(code) == 16 and code.isdecimal()
            and type(seed) is int and seed in SEEDS and arm in ("A", "B", "C"), "走行の鍵")
    sim = bundle["sim"]
    require(not set(vars(sim)) & {"dynamics", "spread", "slow", "slow_prior", "load", "locality",
                                  "lane_bias", "simulate", "_rc_original", "observer"},
            "入力に残った研究用設定")
    card = bundle["cards"][code]
    f = card["field"].sort_values("UMABAN").reset_index(drop=True)
    nums = f.UMABAN.to_numpy(dtype=int)
    race = f.attrs["race"]
    require("track" not in f.attrs and race.distance in rb.DISTANCES and race.date == code[:8]
            and np.array_equal(nums, f.UMABAN) and f.RACE_CODE.eq(code).all()
            and f.field.eq(len(nums)).all() and 3 <= len(nums) <= 18, "対象と時点")
    template = sim.tmpl[race.venue, race.track, race.distance]
    marks = sm.lead_marks(float(race.distance))
    record = dict(code=code, seed=seed, arm=arm, h=sim.h, cuts=card["cuts"], scale=card["scale"],
                  std600=card["std600"])
    if arm == "A":
        book = Archive(nums, K, marks, list(template["points"]), choose=None, sample=sample)
        res, ids, record["control_prob"] = _control(bundle, dict(card, field=f), code, seed, book)
    else:
        res, book, record["start_key"] = _learned(bundle, code, models, arm, seed, template, marks, nums, sample)
    record.update(book.data)
    record.update(res=res, finish_order=np.argsort(res["T"], axis=1, kind="stable"))
    record.update(_cells(res, record["cuts"]))
    if arm == "A":
        require(np.array_equal(ids, record["ids"]), "A のセル")
    verify_record(record)
    return record, book.trace


def simulate(bundle, code, models, seed, arm):
    return _simulate(bundle, code, models, seed, arm, None)[0]


def replay(bundle, models, record, k):
    """原試行 k を含む全128本を再生成して保存値と照合。抽選の抜き直しをしない。"""
    require(isinstance(k, (int, np.integer)) and 0 <= k < K, "原試行番号")
    new, steps = _simulate(bundle, record["code"], models, record["seed"], record["arm"], int(k))
    _equal(record, new, "再生")
    return steps


def _geometry(record):
    res, times = record["res"], record["times"]
    k, m, n = times.shape
    require(k == K and res["K"] == K and len(res["nums"]) == n and n >= 3
            and (np.diff(res["nums"]) > 0).all() and res["code"] == record["code"]
            and res["race"].date == record["code"][:8] and record["seed"] in SEEDS
            and record["arm"] in ("A", "B", "C") and res["D"] == 200 * m
            and np.array_equal(res["marks"], np.arange(1, m + 1) * 200), "走行と標識の対応")
    require(np.isfinite(times).all() and (np.diff(times, axis=1, prepend=0.) > 0.).all(), "通過時刻")
    for key in ("lanes", "distance", "speed", "reserve", "brake", "brake_m", "denied", "outside_m"):
        arr = record[key]
        require(arr.shape == times.shape and np.isfinite(arr).all() and (arr >= 0.).all(), key)
        if key in ("lanes", "brake", "denied"):
            require(np.issubdtype(arr.dtype, np.integer), "非整数 " + key)
    require((record["lanes"] < n).all() and (record["speed"] > 0.).all()
            and (record["reserve"] <= 1.).all() and (np.diff(record["reserve"], axis=1) <= 0.).all(),
            "進路・速度・余力")
    match(record["distance"] - record["outside_m"], np.full_like(times, 200.), "区間距離")
    match(res["motion"]["outside"], record["outside_m"].sum(1), "外回り累計")
    match(res["motion"]["reserve"], record["reserve"][:, -1], "終点余力")
    require(np.isfinite(res["motion"]["restart"]).all() and (res["motion"]["restart"] >= 0.).all(),
            "再加速")
    match(res["lead"], times.min(2), "先頭の各標識")
    match(res["lead600"], times[:, 2].min(1), "最早600m")
    match(res["P"], res["lead600"] - record["std600"], "標準差")
    require(set(res["mark_gap"]) == set(res["marks"]), "標識の不足")
    timeline = {p: (times[:, j], record["lanes"][:, j]) for j, p in enumerate(res["marks"])}
    for j, p in enumerate(res["marks"]):
        match(res["mark_gap"][p], times[:, j] - res["lead"][:, j, None], "標識の時計復元")
    names = [name for name, _ in res["points"][1:]]
    require(set(names) == set(record["point_times"]) == set(record["point_lanes"]) == set(res["gap"])
            and len(set(names)) == len(names) and set(sm.corner_of(res).values()) == set(res["lane"]),
            "観測点の不足")
    for name, p in res["points"][1:]:
        t, lane = record["point_times"][name], record["point_lanes"][name]
        require(t.shape == lane.shape == (k, n) and ((lane >= 0) & (lane < n)).all(), "観測点の進路")
        match(res["gap"][name], t - t.min(1, keepdims=True), "観測点の時計復元")
        if name in res["lane"]:
            require(np.array_equal(lane, res["lane"][name]), "角の進路")
        if p in timeline:
            _equal(timeline[p], (t, lane), "標識と観測点の不一致")
        timeline[p] = t, lane
    ordered = np.stack([timeline[p][0] for p in sorted(timeline)])
    require((np.diff(ordered, axis=0, prepend=0.) > 0.).all(), "観測点の時刻逆転")
    for key, t in (("T", times[:, -1]), ("t600", times[:, -4]), ("last3", times[:, -1] - times[:, -4])):
        match(res[key], t, key)
    a, b = np.triu_indices(n, 1)
    finish = times[:, -1, a] - times[:, -1, b]
    match(finish, res["t600"][:, a] - res["t600"][:, b] + res["last3"][:, a] - res["last3"][:, b],
          "ペアの通過差＋上がり差")
    require(np.array_equal(record["finish_order"], np.argsort(times[:, -1], axis=1, kind="stable")),
            "同一走行の着順")
    events = record["events"]
    ticks = events["front"].shape[0]
    require(set(events) == set(PEERS) and times[:, -1].max() <= ticks + TOL
            and times[:, -1].max() > ticks - 1, "相手記録の刻み数")
    for key, values in events.items():
        require(values.shape == (ticks, k, n) and np.isin(values, np.r_[0, res["nums"]]).all()
                and not (values == res["nums"]).any(), "秒別の相手 " + key)
        if key in ("brake", "denied"):
            require(np.array_equal((values != 0).sum(0), record[key].sum(1)), "拒否・制動の件数")


def _check_cells(r):
    """各セルを標識と角の原時刻から改めて抽出し、4角の頭数と原試行を照合。"""
    res = r["res"]
    corner = sm.corner_of(res)
    first, last = corner[min(corner)], corner[4]
    require(first == res["points"][1][0] and first != last, "初角と4角")
    order = r["point_times"][first].argmin(1)
    lo, hi = r["cuts"]
    t = r["times"][:, 2].min(1)
    ids = order * 3 + (t >= lo).astype(int) + (t > hi).astype(int)
    counts, prob = r["counts"], r["prob"]
    n = len(res["nums"])
    require(counts.shape == prob.shape == r["representatives"].shape == (n, 3)
            and r["top3"].shape == (n, 3, n) and np.array_equal(r["ids"], ids)
            and counts.sum() == K and abs(prob.sum() - 1.) <= TOL, "本数と確率和")
    match(prob, counts / K, "平滑化前の割合")
    at4 = np.argsort(r["point_times"][last], axis=1, kind="stable")[:, :3]
    for a, b in np.ndindex(n, 3):
        ix = np.flatnonzero(ids == 3 * a + b)
        rep, top = r["representatives"][a, b], r["top3"][a, b]
        require(counts[a, b] == len(ix), "セル本数")
        if not len(ix):
            require(rep == -1 and np.isnan(top).all(), "未実現セルの補完")
            continue
        within = rb.subset(res, ix)
        require(rep == ix[sm.medoid(within)] and ids[rep] == a * 3 + b, "原試行の代表")
        match(top, np.bincount(at4[ix].ravel(), minlength=n) / len(ix), "条件付き4角3番手以内")
        match(within["T"][np.searchsorted(ix, rep)], r["times"][rep, -1], "代表のゴール")


def _check_targets(r):
    t = r["times"]
    target = r["target"]
    require(t.shape == target.shape and np.isnan(target[:, 0]).all() and (target[:, 1:] > 0).all()
            and np.isfinite(target[:, 1:]).all(), "抽選数・目標時点")
    parts = r["parts"]
    require(set(parts) == set(PARTS)
            and all(p.shape == t.shape and np.isnan(p[:, 0]).all() for p in parts.values()),
            "時計の内訳")
    delta = np.diff(t, axis=1) - target[:, 1:]
    total = sum(parts[key][:, 1:] for key in PARTS)
    match(delta, total, "目標と実現の恒等式")
    require((r["brake_m"] >= 0.).all() and (r["outside_m"] >= 0.).all()
            and (parts["follow"][:, 1:] >= 0.).all(), "負の制動・外回り")
    match(parts["follow"][:, 1:], r["brake_m"][:, 1:] * target[:, 1:] / 200., "制動量と秒の照合")
    require(all(type(r["ranges"][key]) is int and r["ranges"][key] >= 0
                for key in ("outside", "clipped")), "範囲外・打ち切り件数")
    return delta, float(np.abs(delta - total).max())


def _check_peers(r):
    # すべての丸め前の時計を固定した後からも、当時読めた直前の全馬が復元できる。
    clocks = np.floor(10. * r["times"][:, :-1] + .5).astype(int)
    candidates = clocks[:, :, None, :]
    prev = np.where(candidates < clocks[..., None], candidates, -1).max(3, keepdims=True)
    flags = np.left_shift(np.uint32(1), np.arange(clocks.shape[-1], dtype=np.uint32))
    peers = ((candidates == prev) * flags).sum(3, dtype=np.uint32)
    require(np.array_equal(peers, r["rivals"]), "判断時に利用可能な相手")


def verify_record(record):
    _geometry(record)
    _check_cells(record)
    if record["arm"] != "A":
        _check_targets(record)
        _check_peers(record)


def verify_control(records, reference):
    """E が系列ごとに登録版の SHA-256 と照合して読み込んだ #62 の生記録。"""
    codes = {c for c in reference if "20260701" <= c[:8] <= "20261220"}
    require(len(codes) == 94 and set(records) == codes and len({r["seed"] for r in records.values()}) == 1,
            "対照の対象94戦・系列")
    for code, r in records.items():
        require(r["code"] == code and r["arm"] == "A" and r["seed"] in SEEDS, "対照の鍵")
        ref = reference[code]
        for key in ("res", "ids", "cuts", "scale", "std600", "h"):
            _equal(r[key], ref[key], f"A {code} {key}")
        _equal(r["control_prob"], ref["prob"], f"A {code} 表示用確率")
        for cell in ref["display"]:
            index = int(cell["cell"])
            sample = cell["sample"]
            require(r["counts"].flat[index] == cell["count"]
                    and r["representatives"].flat[index] == (-1 if sample is None else sample),
                    "対照の実現セルと代表の試行番号")


def _aggregate(items, arm):
    """標識の各区間を等重みで集計。診断用の警告は判定に使わない。"""
    data = []
    violations = 0.
    for item in items:
        r = item[arm]
        delta, err = _check_targets(r)
        violations = max(violations, err)
        # 診断の制動ありは区間制動量が正なら含む。#58 の回数は前進速度の低下が
        # 1e-9 m/s を超えた刻みだけなので、丸め程度の制動では件数が0でも量が残り得る。
        data.append((delta.ravel(), (r["brake_m"][:, 1:] > 0.).ravel(),
                     (r["outside_m"][:, 1:] > 0.).ravel(), *(r["parts"][p][:, 1:].ravel() for p in PARTS)))
    delta, brake, outer, *parts = [np.concatenate(v) for v in zip(*data, strict=True)]
    groups = {}
    masks = {"all": np.ones(len(delta), bool), "brake": brake, "no_brake": ~brake,
             "outside": outer, "no_outside": ~outer, "both": brake & outer,
             "brake_only": brake & ~outer, "outside_only": outer & ~brake, "neither": ~brake & ~outer}
    for name, mask in masks.items():
        d = delta[mask]
        row = dict(count=int(d.size), mean_s=None, mae_s=None, p95_s=None, warning=None,
                   **dict.fromkeys(PARTS))
        if d.size:
            row.update(mean_s=float(d.mean()), mae_s=float(abs(d).mean()),
                       p95_s=float(np.quantile(abs(d), .95, method="linear")))
            row.update({p: float(value[mask].mean()) for p, value in zip(PARTS, parts, strict=True)})
            row["warning"] = abs(row["mean_s"]) > .20 or row["mae_s"] > .40
        groups[name] = row
    return dict(max_error_s=violations, groups=groups)


def _check_start(b, c):
    require(b["start_key"] == c["start_key"] and b["times"].shape == c["times"].shape
            and b["times"].shape[0] == K, "B/C の発馬・抽選表")
    # 先頭が200mを通過した次の秒からは、後続馬への物理的な影響が変わり得る。
    match(b["times"][:, 0].min(1), c["times"][:, 0].min(1), "B/C の各試行の最早200m")


def check_training(records):
    upper = len(records) == 111
    if upper:
        codes = sorted(records)
        require(all("20260104" <= c[:8] < "20260701" for c in codes), "上半期の対象")
        seeds = (42,)
    else:
        codes = sorted({c for c, s in records})
        seeds = SEEDS
        require(len(records) == 94 * 4 and len(codes) == 94
                and all("20260701" <= c[:8] <= "20261220" for c in codes), "下半期の対象と系列")
    items = []
    for c in codes:
        for s in seeds:
            item = records[c if upper else (c, s)]
            b, other = item["B"], item["C"]
            _check_start(b, other)
            for arm, run in (("B", b), ("C", other)):
                require((run["code"], run["seed"], run["arm"]) == (c, s, arm), "整合検査の走行鍵")
            items.append(item)
    report = dict(races=len(codes), series=len(seeds))
    for arm in ("B", "C"):
        report[arm] = _aggregate(items, arm)
        require(report[arm]["groups"]["all"]["count"] == K * len(seeds) * (11261 if upper else 10512 - 1338),
                "整合検査の有効区間数")
    return report


def check_sample(bundle, code, models):
    """入口の馬番整列を含む順序不変性・共通初動と、将来の通過を隠した推論を検査。"""
    require(code == min(bundle["cards"]) and code[:8] < "20260701", "検査対象の先頭1戦")
    card = bundle["cards"][code]
    field = card["field"].sort_values("UMABAN").reset_index(drop=True)
    normal = dict(bundle, cards={code: dict(card, field=field)})
    reverse = dict(bundle, cards={code: dict(card, field=field.iloc[::-1].reset_index(drop=True))})
    records = {}
    for arm in ("A", "B", "C"):
        r = records[arm] = simulate(normal, code, models, 42, arm)
        _equal(r, simulate(reverse, code, models, 42, arm), arm + " 出馬表順")
    _check_start(records["B"], records["C"])
    prep = lm.prepare(normal, code)
    draws = lm.draws(normal, code, prep, 42)
    # 各走りの全馬・全始点を、後の時刻も含む記録から再計算して逐次判断と比べる。
    for arm in ("B", "C"):
        r = records[arm]
        times = r["times"]
        k, j, i = np.indices(times[:, :-1].shape).reshape(3, -1)
        pred = lm.predict_at(prep, models, arm, times, draws["noise"], k, j, i)
        match(pred["target"], r["target"][k, j + 1, i], "未来の追加による変化")
        for name in r["ranges"]:
            require(int(pred[name].sum()) == r["ranges"][name], "同一標本の使用")
    return dict(arms=3, trials=K, seed=42)
