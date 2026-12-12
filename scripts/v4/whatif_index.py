"""Optional, per-race browser index. All matrices are sample-major."""
import json
import numpy as np
from scipy.stats import rankdata
import obs_model as om
from transitions import LATE_M


def make_index(res, condition=None):
    n = len(res["nums"])
    ranks = []
    corners = []
    distances = dict(res["points"])
    for key, gaps in res["gap"].items():
        if not np.isfinite(gaps).all() or gaps.min() < 0:
            raise ValueError("Invalid gap")
        ranks.append((2 * rankdata(gaps, axis=1)).astype(int).ravel().tolist())
        for part in key.split("+"):
            if not part.startswith("c"):
                continue
            corner = int(part[1])
            lane = res["lane"].get(key)
            lengths = gaps / om.seconds_per_length(corner)
            if lane is None or not np.isfinite(lane).all() or not np.isfinite(lengths).all() or lengths.min()<0:
                raise ValueError("Invalid corner")
            corners.append(dict(corner=corner, middle=bool(res["D"]-distances[key]>LATE_M),
                                rank=rankdata(gaps, method="ordinal", axis=1).ravel().tolist(),
                                gap=np.round(lengths, 2).ravel().tolist(),
                                lane=np.minimum(lane, 2).astype(int).ravel().tolist()))
    if not corners:
        return
    if not np.isfinite(res["T"]).all():
        raise ValueError("Invalid finish")
    data = dict(nums=res["nums"].astype(int).tolist(), corners=corners, ranks=ranks,
                finish=rankdata(res["T"], method="ordinal", axis=1).ravel().tolist())
    if condition is not None:
        data["condition"] = condition
        data["race"] = str(res["code"])
    elif len(data["finish"]) != n * 1000:
        raise ValueError("Expected K=1000")
    return data


def write_index(res, directory, condition=None):
    data = make_index(res, condition)
    if data is None:
        return
    directory.mkdir(parents=True, exist_ok=True)
    (directory / (str(res["code"]) + ".json")).write_text(
        json.dumps(data, separators=(",", ":"), allow_nan=False), encoding="utf8")
