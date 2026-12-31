"""固定 400 人驗證。人數與同人照片數分開變動，所有實驗用同一種校正器。"""

import argparse

import numpy as np
from threadpoolctl import threadpool_limits

from gnm_benchmark import _people_mean
from gnm_predict import regress
from gnm_train import train
from pose_study.data import load
from pose_study.metrics import write_report
from pose_study.workspace import directory


def score(y, pred, ids):
    e = np.abs(y - pred)
    return np.array(
        [
            _people_mean(v, ids).mean()
            for v in (100.0 * (e.max(1) <= 3.0), 100.0 * (e.max(1) > 5.0), e.mean(1))
        ]
    )


def sample_curve(data, seed):
    train_rows = ~data["dev"]
    ids = data["ids"]
    rng = np.random.default_rng(seed)
    order = rng.permutation(np.unique(ids[train_rows]))
    sample = {person: rng.choice(np.flatnonzero(ids == person)) for person in order}
    for count in (200, 400, 800, len(order)):
        sub = order[:count]
        yield f"one_{count}", np.array([sample[person] for person in sub])
        yield f"all_{count}", np.flatnonzero(np.isin(ids, sub))


def main(repeats):
    data = load()
    x, h, w, y, ids, v = [data[k] for k in ("x", "h", "w", "y", "ids", "dev")]
    x = x.astype(np.float32)
    rows = {}
    for step in range(repeats):
        for key, k in sample_curve(data, 98001 + step):
            if key == "all_1618" and step:
                continue
            model = train(x[k], ids[k], h[k], w[k], y[k], np.zeros(len(k), int), 48, 250)
            prediction = regress(x[v], h[v], w[v], model)[:, :3]
            stats = score(y[v, :3], prediction, ids[v])
            print(step, key, len(k), stats.round(3), flush=True)
            rows.setdefault(key, []).append(stats)
    report = {
        "seed_start": 98001,
        "repeats": repeats,
        "columns": ["pass_pct", "large_pct", "macro_mae_cm"],
        "curves": {
            k: {
                "mean": np.mean(v, axis=0).tolist(),
                "min": np.min(v, axis=0).tolist(),
                "max": np.max(v, axis=0).tolist(),
            }
            for k, v in rows.items()
        },
    }
    write_report(directory() / "learning.json", report)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repeats", type=int, default=5)
    with threadpool_limits(limits=1, user_api="blas"):
        main(**vars(p.parse_args()))
