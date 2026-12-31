"""正式評估前封存程式、校正、權重與評分定義。不讀取測試標註。"""

import argparse
import hashlib
import json
import platform
from dataclasses import asdict
from datetime import UTC, datetime
from importlib.metadata import version

from gnm_paths import ROOT
from gnm_photos import MATTING
from gnm_predict import MODEL_PATH
from gnm_weights import BODY, MATTE
from pose_study.estimator import bundle
from pose_study.recipes import CONFIGS, SCALE_LIMITS, SELECTED, TIP_LIMITS, VIEW_LIMITS, tags
from pose_study.workspace import directory, stage

RELEASE = "403c77edce65e10f468f6169284b192937aa29aa361e998d4c9337518171ada7"
MANIFEST = "frozen.json"
SPLITS = {"testB": [400, 1160], "testA": [87, 1684], "rgb": [None, 22]}


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def runtime():
    return {
        "python": platform.python_version(),
        "architecture": platform.machine(),
        **{
            name: version(name)
            for name in (
                "google-gnm",
                "numpy",
                "scipy",
                "pillow",
                "onnxruntime",
                "threadpoolctl",
                "trimesh",
            )
        },
    }


def provenance():
    scripts = ROOT / "scripts"
    files = [
        ROOT / "pyproject.toml",
        ROOT / "uv.lock",
        *sorted((scripts / "pose_study").rglob("*.py")),
        *sorted((scripts / "pose_study").rglob("*.sh")),
        *[
            scripts / f"gnm_{name}.py"
            for name in (
                "augment",
                "benchmark",
                "boundary",
                "capture_check",
                "coverage",
                "datasets",
                "export",
                "features",
                "labels",
                "landscape",
                "measure",
                "mesh_eval",
                "model",
                "nomo",
                "nomo_scans",
                "observations",
                "paths",
                "perspective",
                "photo_fit",
                "photos",
                "pipeline",
                "predict",
                "projection",
                "refine",
                "retake_eval",
                "simulation",
                "solver",
                "texel",
                "texel_repeat",
                "texel_sections",
                "train",
                "weight_check",
                "weights",
            )
        ],
    ]
    candidate = stage("full") / "candidate.npz"
    if sha256(MODEL_PATH) != RELEASE:
        raise ValueError("正式 baseline SHA-256 不符。")
    return {
        "bodym_v3_sha256": RELEASE,
        "gnm_body_sha256": BODY.sha256,
        "matting_sha256": MATTE.sha256,
        "candidate_sha256": sha256(candidate),
        "candidate_bytes": candidate.stat().st_size,
        "runtime": runtime(),
        "scripts": {str(p.relative_to(ROOT)): sha256(p) for p in files},
        "recipes": {k: asdict(CONFIGS[k]) for k in tags()},
        "fusion": [asdict(rule) for rule in SELECTED],
        "log_scale_limits": SCALE_LIMITS,
        "view_log_scale_limits": VIEW_LIMITS,
        "head_tip_limits": TIP_LIMITS,
        "splits": SPLITS,
        "metrics": {
            "primary": "testB/height_weight",
            "sites": ["chest", "waist", "hip"],
            "target_pct": 90,
            "predictions": "measure on the final canonical mesh, cm, no rounding",
            "pass": "max absolute error <= 3 cm",
            "large": "max absolute error > 5 cm",
            "aggregation": "pairs with both meshes and all labels, mean within person first",
            "failures": "also count any failure as a miss over every completely labelled pair",
            "mae": "mean of the three absolute errors, in cm",
            "difference": "candidate minus baseline, percentage points or cm",
            "bootstrap": {
                "unit": "person",
                "seed": 428,
                "draws": 2000,
                "quantiles": [0.025, 0.975],
            },
            "retakes": "match before filtering, two disjoint pairs, mean absolute change across sites",
            "diagnostics": "descriptive only, never used for selection or exclusion",
            "after_fit_strata": {
                "gap_source": "scan height and a train-only mass regression on labelled dimensions",
                "stature_gap_cm": 3,
                "typical_mass_gap_kg": 3,
                "gap_groups": ["both below 3", "either at least 3"],
                "reference_flags": [
                    "arms",
                    "side_pose",
                    "side_gap",
                    "raised",
                    "front_cropped",
                    "side_cropped",
                    "unstable",
                    "shape",
                ],
                "estimated_max_abs_q": 0.10,
                "bmi": [30, 35],
                "min_people": 10,
            },
            "paired_diagnostics": [
                "pass transitions",
                "count and location of sites over 3 cm",
                "signed error span over 6 cm",
                "retake cross-product and same-sign misses",
            ],
            "rgb": "deduplicate identical pairs, use pelvis for hip, score complete labels only",
            "external_height_only": {
                "NOMO": "camera drift, matched closed sections, and TC² named vs known waist height",
                "Texel": "Part 1 scanner labels, Part 2 retakes at 170 cm only",
            },
        },
        "matting": MATTING,
    }


def freeze():
    path = directory() / MANIFEST
    if path.exists():
        print(path, verify())
        return
    bundle("full")
    spec = provenance()
    spec["frozen_utc"] = datetime.now(UTC).isoformat()
    with path.open("x") as f:
        json.dump(spec, f, ensure_ascii=False, allow_nan=False, indent=2)
        f.write("\n")
    print(path, sha256(path))


def verify():
    path = directory() / MANIFEST
    if not path.is_file():
        raise ValueError("正式評估前需先凍結候選。")
    actual = json.loads(path.read_text())
    want = json.loads(json.dumps(provenance()))
    diffs = [k for k, v in want.items() if actual.get(k) != v]
    if diffs:
        raise ValueError(f"凍結後檔案或設定不同，停止評估。{diffs}")
    return sha256(path)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--verify", action="store_true")
    if p.parse_args().verify:
        print(verify())
    else:
        freeze()
