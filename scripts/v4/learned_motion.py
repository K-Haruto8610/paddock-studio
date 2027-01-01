"""発馬からの共通時刻の運動と、A/B/C を同じ尺度で記録する観測器。"""
from typing import NamedTuple

from learned_env import sm
import numpy as np


TOL = 1e-10
PARTS = ("carry", "clip", "accel", "follow")
PEERS = ("front", "denied", "brake", "rival")


def require(ok, text):
    if not ok:
        raise ValueError(text)


def match(a, b, text):
    a, b = np.asarray(a), np.asarray(b)
    require(a.shape == b.shape and np.isfinite(a).all() and np.isfinite(b).all()
            and np.allclose(a, b, rtol=0, atol=TOL), text)


class State(NamedTuple):
    x: np.ndarray
    lane: np.ndarray
    v: np.ndarray          # 弧長に沿う実速
    prev: np.ndarray       # 直前の内柵換算の前進速度
    reserve: np.ndarray


def start(k, n):
    shape = (k, n)
    return State(np.zeros(shape), np.broadcast_to(np.arange(n), shape).copy(),
                 np.zeros(shape), np.zeros(shape), np.ones(shape))


def departure(s1, draws):
    """発走時の q の定数部と位置依存項の分子。馬ごとに最初の200mまで使う。"""
    den = 3. * (s1 - 1.) + np.clip(draws["P"], -4., 4.)
    require(np.isfinite(draws["P"]).all() and (den > 0).all(), "発馬の分母")
    u = draws["u"]
    require(np.isfinite(u).all(), "発馬の速度差")
    return 600. / den[:, None], u - u.max(axis=1, keepdims=True)


def request(x, opening, cruise):
    base, diff = opening
    return np.where(x < 200., base + diff / (1. + (x / 100.) ** 2), cruise)


def advance(old, nums, distance, h, taken, ratio):
    """進路確定後の加減速・制動・余力。完走馬を前走馬にも加えない。"""
    x, _, v, _, e = old
    moving = x < distance
    cap = np.where(x < 20., 6., .35 + .85 * e)
    free = np.where(moving, (v + np.clip(ratio * h - v, -2., cap)) / ratio, 0.)
    z, brake = sm.follow_limits(x, taken, free, moving, nums)
    require(np.isfinite(z).all() and (z[moving] > 0.).all(), "制動後の速度")
    move = np.minimum(z, distance - x)
    tau = np.divide(move, z, out=np.zeros_like(x), where=moving)
    speed = np.where(moving, ratio * z, v)
    restart = np.where(x >= 20., np.maximum(speed - v, 0.) * tau, 0.)
    outside = (ratio - 1.) * move
    reserve = np.maximum(0., e - .42 * move / distance - .004 * outside - .013 * restart)
    new = State(np.minimum(distance, x + z), taken, speed, np.where(moving, z, old.prev), reserve)
    return new, dict(w=free, advance=z, brake=brake, restart=restart, outside=outside,
                     ratio=ratio, h=h, cap=cap)


def step(old, nums, distance, q, curvature):
    """走行中の前馬と比較して進路を希望し、#58 と同じ占有・制動規則を適用。"""
    x, lane, _, prev, e = old
    active = x < distance
    h = np.clip(q, 10., 22.)
    dx = x[:, None, :] - x[:, :, None]
    same = lane[:, None, :] == lane[:, :, None]
    mask = active[:, :, None] & active[:, None, :] & same & (dx > 0.)
    front = sm._nearest(dx, mask, nums)
    h0, d = sm._at(prev, front), sm._at(x, front) - x
    outward = (front >= 0) & (d < 6. + np.maximum(h - h0, 0.)) & (h > h0) & (e > .3)
    want = np.clip(lane + np.where(outward, 1, -1), 0, len(nums) - 1)
    want = np.where(active, want, lane)
    taken, denied = sm.resolve_lanes(x, lane, want, active, outward + .1 * e, nums)
    ratio = 1. + curvature * sm.SLOT_M * (lane + taken) / 2.
    new, event = advance(old, nums, distance, h, taken, ratio)
    event.update(q=q, wanted=want, front=front, denied=denied, rival=np.full_like(front, -1))
    return new, event


def check_lanes(old, new, distance):
    """移動の決定時点と更新後で検査。切り詰めた完走馬の x は比較しない。"""
    active = old.x < distance
    change = (old.lane != new.lane) & active
    require(((new.lane >= 0) & (new.lane < old.x.shape[1])).all()
            and (np.abs(new.lane - old.lane) <= 1).all(), "進路の範囲")
    dx = old.x[:, None, :] - old.x[:, :, None]
    pair = active[:, :, None] & active[:, None, :]
    pair &= ~np.eye(old.x.shape[1], dtype=bool)
    near = pair & (np.abs(dx) < 5.) & change[:, :, None]
    into = new.lane[:, :, None]
    require(not (near & ((into == old.lane[:, None, :]) | (into == new.lane[:, None, :]))).any(),
            "占有中または競合する進路への移動・交換")
    before = pair & (into == old.lane[:, None, :]) & ~change[:, :, None]
    same = pair & (into == new.lane[:, None, :])
    require(not ((before | same) & (np.abs(dx) < sm.CLEARANCE - TOL)).any(), "進路確定時の間隔")
    # 各組を前から後ろの一方向で検査することで、更新後の追い越しも検出。
    together = same & (dx > 0.) & (new.x[:, None, :] < distance) & (new.x[:, :, None] < distance)
    require(not (together & (new.x[:, None, :] - new.x[:, :, None] < sm.CLEARANCE - TOL)).any(),
            "前進後の間隔")


def _allocation(record, ix, delta, q, h, w, z, ratio):
    """刻みのうち区間 ix で進んだ内柵沿いの距離 delta だけを計上。"""
    tau = delta / z
    record["distance"][ix] += delta * ratio
    record["outside_m"][ix] += delta * (ratio - 1.)
    record["brake_m"][ix] += tau * (w - z)
    if "parts" in record:
        # 端数の持越しも、直前の目標 q と当該区間の q* で分離する。
        # 初動は区間の目標秒がなく、各寄与も NaN として保存する。
        goal = 200. / record["target"][ix]
        for key, loss in zip(PARTS, (goal - q, q - h, h - w, w - z), strict=True):
            record["parts"][key][ix] += tau * loss / goal


class Archive:
    """標識の実時計、負担および秒別の相手馬番を全試行で記録する。"""

    def __init__(self, nums, k, marks, points, *, choose, sample):
        self.nums = np.asarray(nums)
        self.marks = np.asarray(marks, dtype=float)
        self.points = points
        self.distance = self.marks[-1]
        self.choose = choose
        self.sample = sample
        self.trace = []
        self.tick = 0
        dims = (k, len(marks), len(nums))
        shape = (k, len(nums))
        require(np.array_equal(self.marks, np.arange(200., self.distance + 1., 200.))
                and points[0][1] == 0. and points[-1][1] == self.distance
                and (np.diff([x for _, x in points]) > 0).all()
                and len(set(key for key, _ in points)) == len(points), "通過地点の定義")
        require((np.diff(self.nums) > 0).all() and (self.nums > 0).all() and (self.nums <= 127).all(),
                "馬番の順序または範囲")
        self.data = dict(times=np.full(dims, np.inf), lanes=np.full(dims, -1, dtype=np.int16),
                         speed=np.zeros(dims), reserve=np.zeros(dims),
                         distance=np.zeros(dims), outside_m=np.zeros(dims), brake_m=np.zeros(dims),
                         brake=np.zeros(dims, dtype=np.int32), denied=np.zeros(dims, dtype=np.int32),
                         point_times={key: np.full(shape, np.inf) for key, _ in points[1:]},
                         point_lanes={key: np.full(shape, -1, dtype=np.int16) for key, _ in points[1:]},
                         events={key: [] for key in PEERS})
        self.restart = np.zeros(shape)
        self.cruise = np.zeros(shape)
        if choose is not None:
            parts = {key: np.zeros(dims) for key in PARTS}
            for v in parts.values():
                v[:, 0] = np.nan
            self.data.update(target=np.full(dims, np.nan), parts=parts,
                             rivals=np.zeros((k, len(marks) - 1, len(nums)), dtype=np.uint32),
                             ranges={"outside": 0, "clipped": 0})

    def _peers(self, ev, active):
        """#58 の列番号を馬番に変換。0 は該当馬なし。"""
        n = len(self.nums)
        for key in PEERS:
            col = ev[key]
            require(np.issubdtype(col.dtype, np.integer) and col.shape == active.shape
                    and ((col >= -1) & (col < n)).all(), "相手列 " + key)
            k, i = np.nonzero(col >= 0)
            j = col[k, i]
            require((i != j).all() and (active[k, i] & active[k, j]).all(), "相手の時点 " + key)
            values = np.zeros(active.shape, np.int8)
            values[k, i] = self.nums[j]
            self.data["events"][key].append(values)

    def _pass(self, old, new, z, j):
        data = self.data
        for key, pos in self.points[1:]:
            k, i = np.nonzero((old.x < pos) & (new.x >= pos))
            if not k.size:
                continue
            t = data["point_times"][key]
            require(np.isposinf(t[k, i]).all(), "既通過の上書き")
            t[k, i] = self.tick + (pos - old.x[k, i]) / z[k, i]
            data["point_lanes"][key][k, i] = new.lane[k, i]

        k, i = np.nonzero((old.x < self.distance) & (new.x >= self.marks[j]))
        ix = (k, j[k, i], i)
        require(np.isposinf(data["times"][ix]).all(), "既通過の標識の上書き")
        data["times"][ix] = self.tick + (self.marks[ix[1]] - old.x[k, i]) / z[k, i]
        data["lanes"][ix] = new.lane[k, i]
        data["speed"][ix] = new.v[k, i]
        data["reserve"][ix] = new.reserve[k, i]
        # すべての馬を同時に動かしてから、標識をまたいだ馬の判断だけを呼ぶ。
        if self.choose is not None:
            before_goal = ix[1] < len(self.marks) - 1
            if before_goal.any():
                self._choose(*(a[before_goal] for a in ix))

    def _choose(self, k, j, i):
        data = self.data
        following = (k, j + 1, i)
        require(np.isnan(data["target"][following]).all(), "標本の再使用")
        times = data["times"].view()
        times.flags.writeable = False
        pred = self.choose(times, k, j, i)
        target = pred["target"]
        require(target.shape == k.shape and np.isfinite(target).all() and (target > 0.).all(),
                "次区間の目標秒")
        rivals = pred["rivals"]
        require(rivals.shape == (k.size, len(self.nums)) and rivals.dtype == bool
                and not rivals[np.arange(k.size), i].any(), "直前の馬の対応")
        flags = np.left_shift(np.uint32(1), np.arange(len(self.nums), dtype=np.uint32))
        data["rivals"][k, j, i] = (rivals * flags).sum(1, dtype=np.uint32)
        data["target"][following] = target
        self.cruise[k, i] = 200. / target
        for key in data["ranges"]:
            counts = pred[key]
            require(counts.shape == k.shape and np.issubdtype(counts.dtype, np.integer)
                    and (counts >= 0).all(), "範囲外件数")
            data["ranges"][key] += int(counts.sum())

    def observe(self, old, new, event):
        data, distance, x = self.data, self.distance, old.x
        active = x < distance
        z, r, w = event["advance"], event["ratio"], event["w"]
        require(active.any() and np.isfinite([*old, *new, r, w, z, event["restart"]]).all()
                and (r >= 1.).all() and (w >= z).all() and (z[active] > 0.).all()
                and (z < 200.).all() and (z[~active] == 0.).all()
                and (new.x[active] > x[active]).all() and (new.reserve >= 0.).all()
                and (new.reserve <= old.reserve).all(), "運動の値域・非有限値・逆行")
        match(new.x, np.minimum(distance, x + z), "同時前進")
        require(all(np.array_equal(pre[~active], post[~active]) for pre, post in zip(old, new, strict=True)),
                "完走後の運動")
        require(np.array_equal(event["wanted"] != new.lane, event["denied"] >= 0)
                and np.array_equal(z < w - 1e-9, event["brake"] >= 0), "制動・競合の識別")
        check_lanes(old, new, distance)
        self._peers(event, active)
        j = np.minimum(np.searchsorted(self.marks, x, side="right"), len(self.marks) - 1)
        self._pass(old, new, z, j)

        k, i = np.nonzero(active)
        ix = (k, j[k, i], i)
        data["denied"][ix] += event["denied"][k, i] >= 0
        data["brake"][ix] += event["brake"][k, i] >= 0
        self.restart += event["restart"]
        move = np.minimum(z[k, i], distance - x[k, i])
        first = np.minimum(move, self.marks[ix[1]] - x[k, i])
        values = tuple(a[k, i] for a in (event["q"], event["h"], w, z, r))
        _allocation(data, ix, first, *values)
        spill = move > first
        if spill.any():
            nex = (k[spill], ix[1][spill] + 1, i[spill])
            _allocation(data, nex, move[spill] - first[spill], *(a[spill] for a in values))
        if self.sample is not None:
            self._trace(old, new, event)
        self.tick += 1

    def _trace(self, old, new, event):
        k = self.sample
        rows = {}
        for i in np.flatnonzero(old.x[k] < self.distance):
            ix = (k, i)
            row = dict(start_m=float(old.x[ix]), end_m=float(new.x[ix]),
                       from_lane=int(old.lane[ix]), wanted=int(event["wanted"][ix]),
                       lane=int(new.lane[ix]), speed=float(new.v[ix]),
                       reserve=float(new.reserve[ix]), free=float(event["w"][ix]),
                       forward=float(event["advance"][ix]), restart=float(event["restart"][ix]),
                       distance_m=float((new.x[ix] - old.x[ix]) * event["ratio"][ix]))
            row.update({key: int(self.data["events"][key][-1][ix]) for key in PEERS})
            if self.choose is not None:
                row["q"] = float(event["q"][ix])
            else:
                row["action"] = sm.ACTIONS[event["action"][ix]]
                row["wanted_speed"] = float(event["wantedSpeed"][ix])
            rows[int(self.nums[i])] = row
        if rows:
            self.trace.append(dict(second=self.tick, horses=rows))

    def finish(self, final):
        data = self.data
        times = data["times"]
        require((final.x == self.distance).all() and np.isfinite(times).all()
                and (np.diff(times, axis=1, prepend=0.) > 0.).all(), "未完走・標識時刻逆転")
        require(all(np.isfinite(t).all() for t in data["point_times"].values()), "未通過の観測点")
        for key in PEERS:
            data["events"][key] = np.stack(data["events"][key])
        return data
