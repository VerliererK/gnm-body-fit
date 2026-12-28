"""Single public inference path for the CLI, browser and benchmark."""

import math
from dataclasses import dataclass

from threadpoolctl import threadpool_limits

from gnm_landscape import read_reframed
from gnm_observations import observe
from gnm_perspective import Correction, load_detector, suggested
from gnm_photos import View, read_view
from gnm_predict import MODEL_PATH, load_calibration, predict
from gnm_refine import refine
from gnm_solver import Fit, fit


@dataclass
class Reconstruction:
    front: View
    side: View
    height_cm: float
    weight_kg: float | None
    fit: Fit
    constraints: dict[str, float]
    calibration_sha256: str | None
    capture_score: float | None = None
    perspective: Correction | None = None
    refinement: dict | None = None


def validate_inputs(height_cm, weight_kg):
    if not math.isfinite(height_cm) or not 120 <= height_cm <= 230:
        raise ValueError("請輸入 120–230 cm 範圍內的身高。")
    if weight_kg is not None and (not math.isfinite(weight_kg) or not 20 <= weight_kg <= 300):
        raise ValueError("請輸入 20–300 kg 範圍內的體重，或留白。")


def reconstruct(
    front: View,
    side: View,
    height_cm: float,
    weight_kg: float | None = None,
    *,
    geometry_only=False,
    perspective=False,
    refine_side=False,
):
    validate_inputs(height_cm, weight_kg)
    obs = observe(front.profile, side.profile)
    obs.validate_pair()
    if perspective and refine_side:
        raise ValueError("透視校正與側面細修請分開試算。")
    original = obs
    correction = None
    if perspective:
        if geometry_only:
            raise ValueError("研究用透視校正需要 BodyM，無法與純幾何模式併用。")
        if load_detector() is None:
            raise RuntimeError("研究用透視權重遺失或檔案有誤，請核對 models/perspective_v1.npz。")
        if "raised" not in obs.flags:
            proposal = suggested(front.profile, side.profile)
            if proposal is not None:
                candidate = observe(*proposal.apply(front.profile, side.profile))
                if "raised" not in candidate.flags:
                    candidate.validate_pair()
                    obs, correction = candidate, proposal
    height = height_cm / 100
    with threadpool_limits(limits=1, user_api="blas"):
        # Raised arms truncate the body span cues used by both statistical
        # models. Fit visible torso geometry and issue a retake warning.
        if geometry_only or "raised" in obs.flags:
            constraints, warning, digest, score = {}, None, None, None
        else:
            models, digest = load_calibration(MODEL_PATH)
            constraints, warning, score = predict(
                obs, height, weight_kg, models=models, with_score=True
            )
        result = fit(obs, height, weight_kg, constraints)
    if warning:
        result.flags.append(warning)
    if not 140 <= height_cm <= 200:
        result.flags.append("height")
    if weight_kg is not None and not 13 < weight_kg / height**2 < 55:
        result.flags.append("weight")
    if constraints and any(
        abs(result.measurements[k] - constraints[k]) > 0.02 for k in ("chest", "waist", "hip")
    ):
        result.flags.append("conflict")
    if correction is not None:
        # Existing capture ranking is validated on the original silhouettes only.
        score = None
        result.flags = list(dict.fromkeys([*original.flags, *result.flags]))
    detail = None
    if refine_side:
        result, detail = refine(obs, result)
    return Reconstruction(
        front, side, height_cm, weight_kg, result, constraints, digest, score, correction, detail
    )


def from_photos(
    front,
    side,
    height_cm,
    weight_kg=None,
    *,
    mode="auto",
    geometry_only=False,
    reframe=False,
    perspective=False,
    refine_side=False,
):
    validate_inputs(height_cm, weight_kg)
    reader = read_reframed if reframe else read_view
    return reconstruct(
        reader(front, mode),
        reader(side, mode),
        height_cm,
        weight_kg,
        geometry_only=geometry_only,
        perspective=perspective,
        refine_side=refine_side,
    )
