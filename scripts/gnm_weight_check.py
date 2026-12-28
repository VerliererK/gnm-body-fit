"""同一組照片與身高，實際比較兩個網格，避免把差值解讀成個人誤差。"""

from math import fsum, isfinite

import numpy as np

from gnm_pipeline import Reconstruction, reconstruct

SITES = ("chest", "waist", "hip")
REVIEW_CM = 5.0
REVIEW = (
    "填入體重後，三圍平均變動超過 5 cm。請核對身高、體重單位（kg）與剪影。"
    "若數字正確可保留，體重不確定時請重秤或留白。"
)


def compare_meshes(weighted, blank):
    """Lengths enter in metres from the two final meshes. Apply the rule before rounding."""
    before = {key: 100.0 * float(blank[key]) for key in SITES}
    delta = {key: 100.0 * float(weighted[key]) - before[key] for key in SITES}
    change = fsum(map(abs, delta.values())) / len(SITES)
    if not isfinite(change):
        raise ValueError("體重對照缺少有效的三圍。")
    review = change > REVIEW_CM + 1e-9
    return {
        "without_weight_cm": {key: round(x, 4) for key, x in before.items()},
        "weighted_minus_blank_cm": {key: round(x, 4) for key, x in delta.items()},
        "mean_absolute_change_cm": round(change, 4),
        "review_threshold_cm": REVIEW_CM,
        "review": review,
        "message": REVIEW if review else "",
    }


def weight_check(result: Reconstruction):
    """This extra solve runs only when exporting a fit with an entered body mass.

    Use exactly the same profiles including any edits. Keep the original fit
    and its warnings unchanged, even when the second reconstruction fails.
    """
    if result.weight_kg is None:
        return None
    correction = getattr(result, "perspective", None)
    options = {"perspective": True} if correction is not None else {}
    if getattr(result, "refinement", None) is not None:
        options["refine_side"] = True
    try:
        blank = reconstruct(
            result.front,
            result.side,
            result.height_cm,
            geometry_only=not result.constraints,
            **options,
        )
        if getattr(blank, "perspective", None) != correction:
            raise ValueError("兩次建模的透視校正設定不同。")
        if blank.calibration_sha256 != result.calibration_sha256:
            raise ValueError("兩次建模的校正權重版本不同。")
        check = compare_meshes(result.fit.measurements, blank.fit.measurements)
    except (ValueError, RuntimeError, np.linalg.LinAlgError, FloatingPointError):
        return {
            "review": None,
            "message": "無法完成只填身高的對照。已保留原本的模型，請複核輸入與剪影。",
        }
    return check
