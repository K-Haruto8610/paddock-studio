"""全馬の更新後に通過を記録し、同じ試行の時計から上がりとゴールを読む。"""
import numpy as np


def recorder(*, posts, mark_ix, clocks, lateral, lead, early, std600, pa, pmk, pz, pace, race):
    """1競走分の配列を共有する。先頭の通過で更新した値は次の秒の判断に使う。"""
    def record(tick_now, x, active, motion, event):
        # 時点をまたいだ標識だけ、実際の進みから各馬の通過秒を線形補間。
        lo = np.searchsorted(posts, x[active].min(), side='right')
        hi = np.searchsorted(posts, motion.x[active].max(), side='right')
        for z in range(lo, hi):
            k, h = np.nonzero((x < posts[z]) & (motion.x >= posts[z]))
            if not len(k):
                continue
            clocks[z, k, h] = tick_now + (posts[z] - x[k, h]) / event['advance'][k, h]
            lateral[z, k, h] = motion.lane[k, h]
            rows = np.unique(k)
            first = clocks[z, rows].min(1)
            if posts[z] == 600.:
                early[rows] = first - std600
            if z in mark_ix:
                m = int(np.searchsorted(mark_ix, z))
                new = ~np.isfinite(lead[rows, m])
                lead[rows, m] = first
                if new.any():
                    seen = rows[new]
                    pa[seen], pmk[seen], pz[seen] = pace.actual(race, lead[seen], posts[z])

    return record


def finish(res):
    """時刻・上がり・ゴールを読む。"""
    lead, marks = res['lead'], res['marks']
    if marks[-1] - marks[-4] != 600.:
        raise ValueError('上がりの始点が一致しません')
    t_goal = lead[:, -1, None] + res['mark_gap'][marks[-1]]
    t600 = lead[:, -4, None] + res['mark_gap'][marks[-4]]
    res['T'] = t_goal
    res['last3'] = t_goal - t600
    res['t600'] = t600
    return res
