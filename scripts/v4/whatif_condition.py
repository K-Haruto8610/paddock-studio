"""Experimental intervention at a corner, before subsequent transitions."""
import numpy as np
import obs_model as om


def place(gaps, numbers, corner, condition):
    horse = list(numbers).index(condition["horse"])
    metric, value = condition["metric"], condition["value"]
    if metric not in ("rank","gap") or not np.isfinite(value) or value < 0:
        raise ValueError("Invalid target")
    if metric == "rank" and (value != int(value) or not 1 <= value <= len(numbers)):
        raise ValueError("Invalid rank")
    new = gaps.copy()
    others = np.delete(np.arange(len(numbers)), horse)
    for row in new:
        order = others[np.argsort(row[others], kind="stable")]
        row[order] -= row[order[0]]
        if metric == "gap":
            row[horse] = value * om.seconds_per_length(corner)
        else:
            pos = int(value)-1
            # Split ties before inserting the fixed horse at the specified rank.
            row[order] += np.arange(len(order))*1e-5
            if pos == 0:
                row[order] += 1e-5
                row[horse] = 0
            elif pos == len(order):
                row[horse] = row[order[-1]] + om.seconds_per_length(corner)
            else:
                row[horse] = row[order[pos-1:pos+1]].mean()
    return new, horse


def reserve(gaps, lanes, horse, lane, separation):
    if lane is not None and lane not in (0,1,2):
        raise ValueError("Invalid lane")
    slots = lanes.copy()
    for row, gap in zip(slots,gaps):
        if lane is not None:
            row[horse] = lane
        used = [horse]
        for i in np.argsort(gap, kind="stable"):
            if i == horse:
                continue
            while any(row[i]==row[j] and abs(gap[i]-gap[j])<separation for j in used):
                row[i] += 1
            used.append(i)
    return slots
