"""在保留的 GNM 重投影上，分開報告校正誤差和同一身形的鏡位漂移。"""

import numpy as np
from threadpoolctl import threadpool_limits

from gnm_benchmark import MODES
from pose_study import data, estimator
from pose_study.metrics import _comparison, compare, write_report
from pose_study.validation import profile_predictions
from pose_study.workspace import directory, read


def run():
    model = estimator.load("dev")
    d = data.load()
    bank = read(directory() / "avatars.npz")
    use = d["dev"][bank["rows"]]
    rows = bank["rows"][use]
    h, w, ids = [d[k][rows] for k in ("h", "w", "ids")]
    if not np.array_equal(ids, np.unique(d["ids"][d["dev"]])):
        raise ValueError("合成評估只使用保留身形。")
    y = bank["measures"][use]
    out = {"candidate_sha256": model.digest}
    reference = None
    for j, key in enumerate(bank["scenes"]):
        p = bank["profiles"][use, j].astype(float)
        f = bank["facing"][use, j]
        preds = np.stack(profile_predictions(model, p, f, h, w))
        if key == "neutral":
            reference = preds
        if reference is None:
            raise ValueError("第一組應為中性鏡位。")
        out[str(key)] = {}
        for mode, label in enumerate(MODES):
            summary = compare(ids, y, *preds[:, mode])
            if j > 0:
                gap = abs(preds[:, mode] - reference[:, mode]).mean(-1)
                valid = np.isfinite(gap).all(0)
                summary["drift_people"] = int(valid.sum())
                summary["drift_cm"] = _comparison(*gap[:, valid], ids[valid])
            out[str(key)][label] = summary
            hit = summary["metrics"]["pass_pct"]
            print(key, label, round(hit["baseline"], 2), round(hit["candidate"], 2), flush=True)
    write_report(directory() / "tight-projections-dev.json", out)


if __name__ == "__main__":
    with threadpool_limits(limits=1, user_api="blas"):
        run()
