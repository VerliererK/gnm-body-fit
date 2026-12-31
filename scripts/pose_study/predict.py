"""研究版雙照估計。只在本機執行，預設顯示三圍與警示，不儲存照片或網格。"""

import argparse
import json
from pathlib import Path

from threadpoolctl import threadpool_limits

from gnm_datasets import CIRC
from gnm_observations import warnings
from gnm_photos import read_view
from gnm_pipeline import validate_inputs
from pose_study import estimator, freeze


def run(front, side, height_cm, weight_kg=None, *, mode="auto", name=None, development=False):
    validate_inputs(height_cm, weight_kg)
    split = "dev" if development else "full"
    manifest = None if development else freeze.verify()
    with threadpool_limits(limits=1, user_api="blas"):
        views = [read_view(path, mode) for path in (front, side)]
        result = estimator.reconstruct(*views, height_cm, weight_kg, split=split)
        data = {
            "research_only": True,
            "split": split,
            "manifest_sha256": manifest,
            "candidate_sha256": estimator.load(split).digest,
            "units": "cm",
            "mode": "height" if weight_kg is None else "height_weight",
            "measurements": {k: round(100 * result.fit.measurements[k], 2) for k in CIRC},
            "fallback": result.fallback,
            "warnings": warnings(result.fit.flags),
        }
        payload = json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2)
        if name:
            # Store only the reconstructed surface and its result. No source,
            # mask, path, pose, or personal metadata is bundled with them.
            from gnm_export import glb, mesh_object
            from gnm_photo_fit import save_run

            files = {
                "body.glb": glb(mesh_object(result.fit.vertices)),
                "measurements.json": (payload + "\n").encode("utf-8"),
            }
            dest = save_run(files, name)
            print(dest)
    return payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--front", required=True, type=Path)
    parser.add_argument("--side", required=True, type=Path)
    parser.add_argument("--height-cm", type=float, required=True)
    parser.add_argument("--weight-kg", type=float)
    parser.add_argument("--mode", choices=("auto", "mask", "photo"), default="auto")
    parser.add_argument("--name", help="指定時才將敏感的網格與量測輸出至 outputs/fit/ 新目錄")
    parser.add_argument(
        "--development", action="store_true", help="僅供研究，使用 1,618 人開發權重"
    )
    try:
        print(run(**vars(parser.parse_args())))
    except (ValueError, OSError, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
