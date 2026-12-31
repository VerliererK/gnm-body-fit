"""對完整開發集核對單對與批次推論，另以合成剪影檢查暖機後耗時與離線能力。"""

import argparse
import sys
from time import process_time
from unittest.mock import patch

import numpy as np
from threadpoolctl import threadpool_limits

from gnm_features import TARGETS
from gnm_observations import observe
from gnm_simulation import synthetic_case
from pose_study import estimator, freeze
from pose_study.contours import unpack
from pose_study.data import load
from pose_study.metrics import write_report
from pose_study.validation import profile_predictions
from pose_study.workspace import directory


def check_development(model):
    d = load()
    p, f, h, w = (d[k][d["dev"]] for k in ("profiles", "facing", "h", "w"))
    _, batch = profile_predictions(model, p, f, h, w)
    predicted = np.empty_like(batch)
    for j in range(len(p)):
        obs = observe(*(unpack(a, b) for a, b in zip(p[j], f[j], strict=True)))
        obs.validate_pair()
        for mode, weight in enumerate([None, w[j]]):
            values, _, _ = estimator.estimate(model, obs, h[j], weight)
            predicted[mode, j] = [values[k] * 100 for k in TARGETS[:3]]
    np.testing.assert_allclose(predicted, batch, rtol=0, atol=1.0e-4)
    return {"pairs": len(h), "modes": 2, "max_difference_cm": float(abs(predicted - batch).max())}


def speed(repeats):
    # Same in-memory silhouettes for both arms. No image decoding or matting.
    freeze.verify()
    views, measurements, weight, _, _ = synthetic_case(837305, "guided")
    height = 100 * measurements["height"]
    result = {}
    for label, mass in (("height", None), ("height_weight", weight)):
        result[label] = {}
        for name, baseline in (("baseline", True), ("candidate", False)):
            times = []
            for i in range(repeats + 1):
                start = process_time()
                estimator.reconstruct(*views, height, mass, baseline=baseline)
                elapsed = process_time() - start
                if i:
                    times.append(1000 * elapsed)
            result[label][name] = {"median_cpu_ms": float(np.median(times)), "repeats": repeats}
    if "torch" in sys.modules or "tensorflow" in sys.modules:
        raise RuntimeError("推論載入大型訓練框架。")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--speed", action="store_true", help="凍結後，量測合成雙照。")
    args = parser.parse_args()
    with (
        threadpool_limits(limits=1, user_api="blas"),
        patch("socket.socket.connect", side_effect=AssertionError("offline")),
    ):
        if args.speed:
            write_report(directory() / "speed.json", speed(12))
        else:
            model = estimator.load("dev")
            write_report(
                directory() / "tight-audit.json",
                {"candidate_sha256": model.digest, **check_development(model)},
            )
