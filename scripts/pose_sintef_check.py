"""凍結評估後的補充診斷。固定 SINTEF 點雲，對照直接剪影與灰階影像去背。

沿用 gnm_sintef 的裁縫皮尺定義和點雲投影。只讀本機快取，不輸出個人紀錄。
SINTEF, Kirkhus et al., doi:10.82923/h5fd-s294, CC BY-SA 4.0.
"""

from pathlib import Path

import numpy as np
from threadpoolctl import threadpool_limits

import gnm_sintef as sintef
from gnm_datasets import CIRC, DATA
from gnm_measure import measure
from gnm_model import body
from gnm_pipeline import reconstruct as baseline
from pose_study import freeze
from pose_study.estimator import reconstruct as candidate
from pose_study.metrics import compare, tally, write_report
from pose_study.workspace import directory

SITES = ("chest", "natural_waist", "hip")
METHODS = {"baseline": baseline, "candidate": candidate}


def measurements(points, height_cm, colors):
    """Both methods see the same pair, with no tape labels or person identifier."""
    try:
        views = [sintef.project(points, side, colors=colors) for side in (False, True)]
    except ValueError:
        return {k: ([np.nan] * 3, "projection", None) for k in METHODS}
    outputs = {}
    for key, method in METHODS.items():
        try:
            result = method(*views, height_cm)
        except ValueError:
            outputs[key] = [np.nan] * 3, "fit", None
            continue
        fit = result.fit
        values, _ = measure(body(), fit.vertices, fit.joints)
        cm = [100 * values[site] for site in SITES]
        if not all(abs(values[k] - fit.measurements[k]) < 1e-9 for k in SITES):
            raise ArithmeticError("網格回量不一致。")
        fallback = result.fallback if key == "candidate" else None
        if not result.constraints:
            fallback = "raised"
        outputs[key] = cm, None, fallback
    return outputs


def summarize(rows, labels):
    """Use the same rules for method comparisons and within-method imaging changes."""
    ids = np.asarray([subject for subject, _ in rows])
    truth = np.array([[labels[s][k] for k in CIRC] for s in ids])
    predictions = {}
    report = {}
    for source in rows[0][1]:
        notes = {}
        for method in METHODS:
            runs = [views[source][method] for _, views in rows]
            results, errors, fallbacks = zip(*runs, strict=True)
            predictions[source, method] = np.asarray(results)
            notes[method + "_notes"] = {"failures": tally(errors), "fallbacks": tally(fallbacks)}
        report[source] = compare(ids, truth, *(predictions[source, k] for k in METHODS))
        report[source].update(notes)
    if ("grayscale", "baseline") in predictions:
        # Compare within the same method, retaining only corresponding captures.
        report["grayscale_minus_mask"] = {
            k: compare(ids, truth, predictions["mask", k], predictions["grayscale", k])
            for k in METHODS
        }
    return report


def main():
    manifest = freeze.verify()
    folder = DATA / "sintef"
    sintef.get_files(folder, False)
    groups = {"A": [], "cactus-narrow": []}
    with threadpool_limits(limits=1, user_api="blas"):
        for subject, pose, points, colors in sintef.clouds(folder):
            vertices, height = sintef.camera_frame(points)
            views = {"mask": measurements(vertices, 100 * height, None)}
            if pose == "A":
                views["grayscale"] = measurements(vertices, 100 * height, colors)
            groups[pose].append((subject, views))
        labels = sintef.references(folder)
        result = {pose: summarize(rows, labels) for pose, rows in groups.items()}
    if freeze.verify() != manifest:
        raise ValueError("評估期間凍結檔已變動。")
    write_report(
        directory() / "supplement-sintef.json",
        {
            "source": sintef.DOI,
            "supplement_after_formal_evaluation": True,
            "manifest_sha256": manifest,
            "supplement_sha256": freeze.sha256(Path(__file__)),
            "projection_sha256": freeze.sha256(Path(sintef.__file__)),
            "mode": "height",
            "height_source": "point cloud",
            "sites": SITES,
            "grayscale_minus_mask": "baseline = direct mask, candidate = grayscale with matting",
            **result,
        },
    )


if __name__ == "__main__":
    main()
