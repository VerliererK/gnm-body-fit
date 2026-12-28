"""BodyM Test-B 前兩筆，同一人的四種正側面組合，建模完成後才讀取標註。"""

import base64
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from threadpoolctl import threadpool_limits

from gnm_capture_check import check_alignment
from gnm_datasets import CIRC
from gnm_example import PUBLIC_FILES, SAMPLE, public_file, reference_labels
from gnm_export import _overlay, as_json
from gnm_paths import output_dir
from gnm_photos import read_view
from gnm_pipeline import reconstruct

PAIRS = {"original": (0, 0), "front": (1, 0), "side": (0, 1), "both": (1, 1)}


def build_case(directory):
    """Fixed public inputs only. Do not use references to rank or select captures."""
    sample = json.loads(public_file(directory, "sample.json"))
    h, w = sample["height_cm"], sample["weight_kg"]

    def views(suffix):
        return [
            read_view(io.BytesIO(public_file(directory, prefix + suffix + ".png")), "mask")
            for prefix in ("", "second_")
        ]

    front, side = views("front"), views("side")
    modes = {}
    digests = set()
    for mode, weight in (("height", None), ("recorded", w)):
        group = {}
        for name, (i, j) in PAIRS.items():
            a, b = front[i], side[j]
            result = reconstruct(a, b, h, weight)
            digests.add(result.calibration_sha256)
            group[name] = {
                "cm": {k: float(100 * result.fit.measurements[k]) for k in CIRC},
                "alignment": check_alignment(a.profile, b.profile),
                "score": result.capture_score,
                "overlay": base64.b64encode(_overlay(result)).decode("ascii"),
            }
        modes[mode] = group
    if len(digests) != 1 or None in digests:
        raise ValueError("重拍示範需要使用相同的校正模型。")
    target = reference_labels(directory)
    for group in modes.values():
        for run in group.values():
            run["mae_cm"] = float(np.mean([abs(run["cm"][k] - target[k]) for k in CIRC]))
    return {
        "model_sha256": digests.pop(),
        "images_sha256": {name: val for name, val in PUBLIC_FILES.items() if name.endswith(".png")},
        "height_cm": h,
        "weight_kg": w,
        "target_cm": target,
        "modes": modes,
    }


def main():
    with threadpool_limits(limits=1, user_api="blas"):
        result = build_case(SAMPLE)
    folder = output_dir("evaluation") / "photo"
    folder.mkdir(exist_ok=True)
    dest = folder / "retake_case.json"
    with TemporaryDirectory(dir=folder) as tmp:
        stage = Path(tmp) / dest.name
        stage.write_bytes(as_json(result))
        stage.replace(dest)
    print(dest)


if __name__ == "__main__":
    main()
