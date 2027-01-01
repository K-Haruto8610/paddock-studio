"""LS 2026 の2段階の採点専用。全予測固定後に learned_transfer から段階別に呼び出す。"""
import json

import numpy as np

from learned_metrics import Race, aligned, array, score_cells
from learned_stats import ARMS, K, SEEDS, require, summarize

COHORT = "8803ab659978bd52a3221386891fb015628fbdaac615131ee262f371fd7fa5eb"


def cohort(manifest, bundle, obs, runs):
    from learned_env import rb

    cards = bundle["cards"]
    require(set(cards) == set(manifest["races"]) == set(manifest["codes"]) == set(runs.RACE_CODE)
            and len(manifest["codes"]) == len(cards) == 205
            and rb.ids_hash(manifest["codes"]) == manifest["ids_sha256"] == COHORT, "対象ID")
    train = sorted(c for c in cards if c[:8] < "20260701")
    codes = sorted(c for c in cards if c[:8] >= "20260701")
    require(len(codes) == 94 and set(codes) == set(obs)
            and len({c[:8] for c in codes}) == 46 and len({c[:8] for c in train}) == 52,
            "上下半期の対応")
    seen = {str(horse) for c in train for horse in cards[c]["field"]["horse"]}
    return codes, seen


def context(manifest, bundle, code, obs, runs, seen):
    """段階1では通しの試行を開かない。JV は馬の対応と初角別の群に用いる。"""
    from learned_env import sm

    meta = manifest["races"][code]
    field = bundle["cards"][code]["field"].sort_values("UMABAN").reset_index(drop=True)
    race = field.attrs["race"]
    runners = runs[runs.RACE_CODE == code].sort_values("UMABAN").reset_index(drop=True)
    nums = field.UMABAN.tolist()
    horses = field.horse.astype(str).tolist()
    require(str(race.date) == code[:8] == meta["before"] and field.RACE_CODE.eq(code).all()
            and runners.date.eq(code[:8]).all() and race.field == len(nums)
            and race.distance == meta["distance"] == 200 * len(obs["lap"])
            and race.surface == meta["surface"]
            and nums == meta["nums"] == runners.UMABAN.tolist()
            and horses == runners.horse.astype(str).tolist()
            and runners.normal.eq(True).fillna(False).all(), f"{code} の出走対応")
    points = bundle["sim"].tmpl[(race.venue, race.track, race.distance)]["points"]
    corners = sm.corner_of(dict(points=points))
    recorded = [c for c in (1, 2, 3, 4) if runners[f"c{c}_order"].notna().any()]
    require(recorded and recorded[0] in (1, 2, 3) and 4 in recorded and 4 in corners
            and recorded[0] == min(corners) and corners[recorded[0]] == points[1][0]
            and corners[recorded[0]] != corners[4], f"{code} の初角・4角の照合")
    args = (obs, nums, horses, field.n_obs.to_numpy(), [x in seen for x in horses],
            int(race.surface), recorded[0])
    return args, field, runners, corners


def actuals(code, race, runners, field, first, corners):
    """実測は確定通過表・公式先頭時計と JV の走破秒・推定上がりを使う。"""
    from learned_env import ce

    n = len(runners)
    meta = field.attrs["race"]
    m = int(meta.distance) // 200
    require(race.name == code and str(race.date) == code[:8] and race.field == n
            and all(race[k] == meta[k] for k in ("distance", "track", "venue", "surface")),
            "JV 競走の同一性")
    lead = array(race.lead, (m,), "公式先頭時計")
    early = float(race.early3)
    require(np.all(np.diff(lead, prepend=0.) > 0) and abs(lead[2] - early) <= 1e-10, "公式の前半600m")
    goal = array(runners.soha, (n,), "走破秒")
    last = array(runners.last3, (n,), "上がり秒")
    at600 = goal - last
    aligned(runners.t600, at600, "実測の残り600m通過")
    fin = array(runners.fin, (n,), "着順")
    require(np.all((fin >= 1) & (fin <= n) & (fin == np.floor(fin))) and np.sum(fin == 1) == 1
            and np.all(at600 > 0) and np.all(last > 0), "勝者・着順・走破秒")
    fig = array(field.fig_pre_ctx, (n,), "発走前能力")
    observed_first, leaders = ce.lead_sets(runners, code)
    require(observed_first == first and leaders and leaders <= set(runners.UMABAN), "初角先頭集合")
    i, j = np.triu_indices(n, 1)
    clear = np.ones(len(i), dtype=bool)
    orders, lengths = [], {}
    for c in (first, 4):
        order = array(runners[f"c{c}_order"], (n,), "表記順")
        within = array(runners[f"l{c}"], (n,), "併走群内番号")
        require(np.array_equal(np.sort(order), np.arange(n))
                and np.all((within >= 0) & (within <= order) & (within == np.floor(within))),
                "角の表記と併走の番号")
        group = order - within
        clear &= group[i] != group[j]
        orders.append(order)
        observed = array(ce.actual_lengths(runners, code, c).to_numpy(), (n,), "実測隊列長")
        lengths[c] = float(np.sort(observed)[int(np.ceil(.8 * n)) - 1])
    return dict(lead=lead, early=early, at600=at600, last=last, goal=goal,
                fig=fig, fin=fin, first=first, corners=corners, clear=clear, orders=orders,
                leaders=runners.UMABAN.isin(leaders).to_numpy(dtype=bool), lengths=lengths)


def through(score, record, card, code, seed, arm, actual, obs):
    from learned_env import ce, rb, sm

    n, m = score.n, score.m
    res = record["res"]
    require(record["arm"] == arm and record["seed"] == seed and record["code"] == res["code"] == code
            and np.array_equal(res["nums"], score.detail["nums"])
            and np.array_equal(res["horses"], score.detail["horse"])
            and res["D"] == m * 200 and res["K"] == K
            and np.array_equal(res["marks"], np.arange(1, m + 1) * 200), "保存した一走と採点の対応")
    times = array(record["times"], (K, m, n), "馬別通過秒")
    require(np.all(np.diff(times, axis=1, prepend=0.) > 0), "馬別通過の逆転")
    lead = times.min(axis=2)
    aligned(res["lead"], lead, "先頭時計")
    aligned(res["lead600"], lead[:, 2], "前半600m")
    aligned(res["T"], times[:, -1], "ゴール秒")
    aligned(res["t600"], times[:, -4], "残り600m")
    aligned(res["last3"], times[:, -1] - times[:, -4], "上がり")
    order = np.argsort(times[:, -1], axis=1, kind="stable")
    require(np.array_equal(order, record["finish_order"]), "着順と走破秒")
    first = actual["first"]
    corners = sm.corner_of(res)
    require(corners == actual["corners"] and corners[first] == res["points"][1][0], "観測する角")
    point = []
    for c, name in ((first, "first"), (4, "fourth")):
        key = corners[c]
        t = array(record["point_times"][key], (K, n), "角の通過秒")
        point.append(t)
        gap = t - t.min(axis=1, keepdims=True)
        aligned(res["gap"][key], gap, "角の先頭差")
        k80 = int(np.ceil(.8 * n)) - 1
        lengths = array(ce.l80_lengths(gap, c, k80), (K,), "隊列長")
        pred, obs_length = np.median(lengths), actual["lengths"][c]
        score.scalar(f"length_{name}_pred", arm, pred)
        score.scalar(f"length_{name}_actual", "obs", obs_length)
        score.scalar(f"length_{name}_mae", arm, abs(pred - obs_length))
    require(np.all(point[0] < point[1]), "初角と4角の通過順")
    std, bands, cuts = card["std600"], card["scale"]["bands"], card["cuts"]
    aligned(record["std600"], std, "標準時計")
    aligned(record["scale"]["bands"], bands, "S の物差し")
    aligned(record["cuts"], cuts, "展開区分")
    aligned(res["P"], lead[:, 2] - std, "前半600mと標準時計の差")
    loss, cells = score_cells(record, *point, lead[:, 2], actual["early"], actual["leaders"], cuts)
    # 群の元試行番号を維持した部分集合で既存の代表を照合する。
    for idx in np.flatnonzero(record["counts"]):
        ix = np.flatnonzero(record["ids"] == idx)
        representative = ix[sm.medoid(rb.subset(res, ix))]
        require(representative == record["representatives"].flat[idx], "展開の代表試行")
    score.counts["cells"][arm] = cells
    score.scalar("cell_log", arm, loss)
    score.corners(arm, *point, actual)
    score.clocks(arm, times, actual)
    score.finish(arm, order, actual["fin"], actual["fig"])
    score.leaders(arm, lead, actual, std, bands)
    score.motion(arm, record, times, obs)


def save(out, stage, records, eligible):
    """CLI に返す集計には競走・馬の識別子や試行を渡さない。"""
    summary = summarize(stage, records, eligible)
    json.dumps(summary, allow_nan=False)
    with (out / f"race{stage}.json").open("x", encoding="utf-8") as fh:
        json.dump(records, fh, allow_nan=False, separators=(",", ":"))
        fh.write("\n")
    return summary


def stage1(out, manifest, bundle, obs, runs):
    from learned_check import load_trial

    records = {}
    codes, seen = cohort(manifest, bundle, obs, runs)
    for code in codes:
        args, _, _, _ = context(manifest, bundle, code, obs[code], runs, seen)
        records[code] = {}
        for seed in SEEDS:
            prediction = load_trial(out, code, int(seed), "conditional")
            score = Race(1, *args)
            score.conditional(prediction)
            records[code][seed] = score.record()
    return save(out, 1, records, True)


def stage2(out, manifest, bundle, obs, races, runs, stage1):
    from learned_check import load_trial, read_json

    # CLI が独立照合の固定と同一性を確認した後にだけ呼び出す。
    require(stage1 == read_json(out, "stage1.json") and stage1["stage"] == 1
            and stage1["verdict"] in ("advance", "reject", "hold"), "段階1の保存・判定")
    require(read_json(out, "audit1.json")["ok"] is True, "段階1の独立照合")
    records = {}
    codes, seen = cohort(manifest, bundle, obs, runs)
    for code in codes:
        args, field, runners, corners = context(manifest, bundle, code, obs[code], runs, seen)
        actual = actuals(code, races.loc[code], runners, field, args[-1], corners)
        records[code] = {}
        for seed in SEEDS:
            score = Race(2, *args)
            for arm in ARMS[2]:
                record = load_trial(out, code, int(seed), arm)
                through(score, record, bundle["cards"][code], code, int(seed), arm, actual, obs[code])
            records[code][seed] = score.record()
    return save(out, 2, records, stage1["verdict"] == "advance")
