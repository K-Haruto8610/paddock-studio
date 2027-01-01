"""研究用。発馬固有の加速を打ち切り、現在の隣馬に短く反応する。docs/break-tactics-prereg.md。"""
import numpy as np


ARMS = ('LQ', 'A', 'B', 'T', 'N', 'P')
SHORT = ('A', 'T', 'N')
RACE_REFERENCE = ('LQ', 'B')
RESPOND = ('B', 'T')
# 重なる場合は上から先に該当した理由。0 は反応成立、release の 0 は解除なし。
REASONS = ('act', 'finished', 'halfway', 'opening', 'cooldown', 'quota', 'elapsed',
           'reserve', 'sweep', 'neutral', 'no_peer', 'tie', 'lane_change', 'separated',
           'replacement', 'preference', 'occupied', 'direction', 'sufficient', 'unreachable', 'blocked')


def short_adjustment(seg, x, speed, peak, weight):
    """本人の終了後は発馬用 a を読み出さず、次秒にも残さない。speed は走行専用の領域。"""
    launching = (seg == 0) & (x < 200.)
    speed[~launching] = 0.
    result = np.zeros_like(x)
    if launching.any():
        taper = np.clip((200. - x[launching]) / 100., 0., 1.)
        result[launching] = weight[launching] * (speed[launching] - peak) * taper
    return result


def _at(values, column):
    return np.take_along_axis(values, column, axis=1)


class Response:
    """B と T の新反応。意向と発馬誤差の値は受け取らず、相手の当秒の希望にも依存しない。"""

    def __init__(self, strategy, start, limit_speed):
        self.direction = np.where(strategy >= .55, 1, np.where(strategy < .45, -1, 0))
        self.start = start
        self.limit_speed = limit_speed
        self.peer = np.full(strategy.shape, -1, dtype=int)
        self.own_lane = np.zeros_like(self.peer)
        self.peer_lane = np.zeros_like(self.peer)
        self.gap = np.zeros_like(strategy)
        self.duration = np.zeros_like(self.peer)
        self.count = np.zeros_like(self.peer)
        self.cooldown = np.zeros_like(self.peer)

    def choose(self, *, x, v, lane, energy, distance, active, adjacent, dx, side, front, sweep,
               aim_lane, ratio, base, observe):
        """開始時の相手と列を保持する。base は区間方策と余力減速を含む反応前の目標。"""
        continuing = self.peer >= 0
        columns = np.arange(x.shape[1])
        # side は既存の最近傍候補。同距離の別馬がいれば馬番で決着せず、開始を見送る。
        separation = abs(dx)
        tied = (adjacent & (separation == abs(_at(x, side) - x)[:, :, None])).sum(2) > 1
        peer = np.where(continuing, self.peer, np.where(tied, -1, side))
        # 不在のときの仮の参照は自分。無関係な馬の値を診断にも混ぜない。
        j = np.where(peer >= 0, peer, columns)
        other_x, other_lane = _at(x, j), _at(lane, j)
        d = x - other_x
        nearer = (adjacent & (columns != j[:, :, None]) & (separation <= abs(d)[:, :, None])).any(2)
        changed = (self.own_lane != lane) | (self.peer_lane != other_lane)

        inward = aim_lane < lane
        goal = np.where(inward, 5., 2.5)
        gap = np.where(continuing, self.gap, goal)
        direction = self.direction
        point = other_x + direction * gap
        occupied = ((gap == 5.) & ((columns != j[:, :, None]) & active[:, None, :]
                    & (lane[:, None, :] == other_lane[:, :, None])
                    & (abs(x[:, None, :] - point[:, :, None]) < 5.)).any(2))

        # 今の列・曲率と相手の実速から見積もる。5秒を使い切った組は下で解除する。
        h = np.maximum(1, 5 - self.duration)
        forward = v / ratio
        other = _at(forward, j)
        aligned = direction * (d + 5. * (forward - other)) > 0.
        required = ratio * (other + (direction * gap - d) / h)
        cap = np.where(direction > 0, .45, .35)
        speed = self.limit_speed(v, base, x, energy)
        maximum = self.limit_speed(v, base + direction * cap, x, energy)
        needed = direction * (required - speed) > 0.
        reachable = direction * (maximum - required) >= 0.
        offset = direction * np.minimum(cap, np.maximum(0., direction * (required - base)))
        proposed = self.limit_speed(v, base + offset, x, energy)
        clear = 6. + np.maximum(0., np.maximum(speed, proposed) - _at(v, front))
        blocked = (front >= 0) & (_at(x, front) - x < clear)

        # 継続では開始時の2.5m制限を目標間隔に置換。解除と同じ秒には別の相手へ移らない。
        checks = dict(
            finished=~active | ~_at(active, j), halfway=x >= .5 * distance, opening=x < self.start,
            cooldown=~continuing & (self.cooldown > 0), quota=~continuing & (self.count >= 2),
            elapsed=self.duration >= 5, reserve=energy <= .4, sweep=sweep >= 0, neutral=direction == 0,
            no_peer=~continuing & (side < 0), tie=~continuing & tied, lane_change=continuing & changed,
            separated=continuing & (abs(d) >= gap), replacement=continuing & nearer,
            preference=(goal != gap) | (inward & (other_lane != aim_lane)), occupied=occupied,
            direction=~aligned, sufficient=~needed, unreachable=~reachable, blocked=blocked)
        reason = np.select([checks[name] for name in REASONS[1:]],
                           np.arange(1, len(REASONS), dtype=np.int8), default=0)
        act = reason == 0
        begin = act & ~continuing
        self.count += begin
        self.cooldown = np.where(act, 10, np.maximum(0, self.cooldown - 1))
        self.duration = np.where(act, self.duration + 1, 0)
        self.peer = np.where(act, peer, -1)
        self.own_lane, self.peer_lane = lane.copy(), other_lane
        self.gap = gap
        info = None
        if observe:
            info = dict(start=begin, duration=self.duration, count=self.count,
                        release=np.where(continuing, reason, 0), reason=reason, peer=peer,
                        gap=gap, clear=~occupied, required=required, limit=cap,
                        separation=d, relative_speed=v - _at(v, j), base=base)
        return np.where(act, offset, 0.), peer, info
