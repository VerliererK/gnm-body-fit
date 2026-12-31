"""研究版尺寸校正與網格擬合。只需 NumPy、SciPy 及正式推論環境。"""

import hashlib
import io
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from gnm_features import TARGETS
from gnm_observations import observe
from gnm_pipeline import validate_inputs
from gnm_predict import load_calibration, predict
from gnm_solver import Fit, fit
from pose_study.contours import correct, pack, unpack
from pose_study.recipes import SCALE_LIMITS, SELECTED, TIP_LIMITS, VIEW_LIMITS, tags
from pose_study.sequence import channels, predict_sequence
from pose_study.workspace import calibration_path, read, stage


def bundle(split):
    """Only aggregate statistics and fitted coefficients. Never include a training row."""
    root = stage(split)
    groups = {"camera": read(root / "camera.npz")}
    for tag in tags():
        groups[tag] = read(root / tag / "model.npz")
    packed = {f"{label}/{k}": v for label, m in groups.items() for k, v in m.items()}
    ref = hashlib.sha256(calibration_path(split).read_bytes()).hexdigest()
    dest = root / "candidate.npz"
    np.savez_compressed(dest, schema=3, split=split, reference=ref, targets=TARGETS, **packed)
    load.cache_clear()
    return dest


@dataclass(frozen=True)
class Estimator:
    params: dict
    baseline: dict
    digest: str


@lru_cache(maxsize=1)
def load(split):
    payload = (stage(split) / "candidate.npz").read_bytes()
    baseline, reference = load_calibration(calibration_path(split))
    with np.load(io.BytesIO(payload), allow_pickle=False) as z:
        if (
            int(z["schema"]) != 3
            or str(z["split"]) != split
            or tuple(z["targets"]) != TARGETS
            or str(z["reference"]) != reference
        ):
            raise ValueError("研究模型的訓練分組、版本或校正權重不一致。")
        params = {}
        for key in z.files:
            if "/" in key:
                label, name = key.split("/", 1)
                params.setdefault(label, {})[name] = z[key]
    if set(params) != {"camera", *tags()}:
        raise ValueError("研究權重與程式的模型清單不符。")
    return Estimator(params, baseline, hashlib.sha256(payload).hexdigest())


def combine(calibrated, outputs, spec):
    """以 cm 融合同模式的校正與對齊結果。十二項使用同一個權重。"""
    aligned = np.mean([outputs[k] for k in spec.members], axis=0)
    return calibrated + spec.aligned_weight * (aligned - calibrated)


def branch(params, mode, calibrated, profiles, facing, h, w):
    spec = SELECTED[mode]
    inputs = channels(profiles, facing, h, w)
    outputs = {tag: predict_sequence(params[tag], *inputs) for tag in spec.members}
    return combine(calibrated, outputs, spec)


def scale_cues(profiles, h, w):
    """Check scale independently in each view and measure possible head truncation.

    At 170 cm and 70 kg use rounded typical leg and torso occupancy in units
    of stature. Interpolate other sizes with the same radius law as the net.
    """
    r = np.sqrt((w / 70.0) * (170.0 / h) ** 3)[:, None]
    widths = profiles[:, :, 1]
    legs = widths[:, :, 22:72].mean(-1) / (r * np.array([0.116, 0.080]))
    body = widths[:, :, 88:152].mean(-1) / (r * np.array([0.28, 0.14]))
    view = np.log((legs * body).clip(0.01)) * 0.5
    # At a complete crown the last row is narrower than the rest of the head.
    tips = profiles[:, :, 0, -1] / profiles[:, :, 0, 183:198].max(-1).clip(0.03)
    return np.column_stack([view, tips.max(1)])


def ramp(x, limits):
    lo, hi = limits
    return ((x - lo) / (hi - lo)).clip(0.0, 1.0)


def reconcile(height, weighted, cues, *, limits=SCALE_LIMITS, view_limits=VIEW_LIMITS):
    """Attenuate mass only for a concordant, large discrepancy in torso AND limbs."""
    relative = np.log(height[..., :9].clip(1.0) / weighted[..., :9].clip(1.0))
    torso = relative[..., :3].mean(-1)
    limbs = relative[..., 3:].mean(-1)
    excess = np.where(torso * limbs > 0.0, np.minimum(abs(torso), abs(limbs)), 0.0)
    fraction = ramp(excess, limits)
    agreement = (cues[..., :2] * np.sign(torso)[..., None]).min(-1)
    fraction *= ramp(agreement, view_limits) * (1.0 - ramp(cues[..., 2], TIP_LIMITS))
    fraction = fraction[..., None]
    return weighted + fraction * (height - weighted), fraction


def estimate(model, obs, height_cm, weight_kg=None):
    profiles = np.stack([pack(obs.front), pack(obs.side)])[None]
    facing = np.array([[obs.front.facing, obs.side.facing]])
    repaired = correct(profiles, model.params["camera"])
    corrected = observe(*(unpack(a, b) for a, b in zip(repaired[0], facing[0], strict=True)))
    corrected.validate_pair()
    if "raised" in corrected.flags:
        raise ValueError("透視修正後手臂高舉。")
    h = np.array([height_cm], float)

    def constraints(mass):
        base, warning = predict(corrected, height_cm / 100, mass, models=model.baseline)
        mode = int(mass is not None)
        w = np.array([mass], float) if mode else None
        cm = np.array([[100 * base[k] for k in TARGETS]])
        return branch(model.params, mode, cm, repaired, facing, h, w), warning

    result, warning = constraints(None)
    fallback = None
    if weight_kg is not None:
        weighted, weight_warning = constraints(weight_kg)
        cues = scale_cues(repaired, h, np.array([weight_kg], float))
        result, fraction = reconcile(result, weighted, cues)
        if fraction[0, 0] < 1.0:
            warning = weight_warning
        if fraction[0, 0] > 0.0:
            fallback = "weight_ignored" if fraction[0, 0] == 1.0 else "weight_discounted"
    if not np.isfinite(result).all() or (result <= 0).any():
        raise ValueError("估計值超出有效範圍。")
    return dict(zip(TARGETS, result[0] / 100.0, strict=True)), warning, fallback


@dataclass
class Result:
    fit: Fit
    constraints: dict[str, float]
    fallback: str | None = None


def solve(obs, height_cm, weight_kg, targets, warning, fallback=None):
    mass = None if fallback == "weight_ignored" else weight_kg
    result = fit(obs, height_cm / 100.0, mass, targets)
    if warning:
        result.flags.append(warning)
    if not 140 <= height_cm <= 200:
        result.flags.append("height")
    if weight_kg is not None and (
        not 13 < weight_kg / (height_cm / 100) ** 2 < 55
        or fallback in ("weight_ignored", "weight_discounted")
    ):
        result.flags.append("weight")
    if targets and any(abs(result.measurements[k] - targets[k]) > 0.02 for k in TARGETS[:3]):
        result.flags.append("conflict")
    return Result(result, targets, fallback)


def reference(model, obs, height_cm, weight_kg, fallback=None):
    if "raised" in obs.flags:
        return solve(obs, height_cm, weight_kg, {}, None, "raised")
    base, warning = predict(obs, height_cm / 100.0, weight_kg, models=model.baseline)
    return solve(obs, height_cm, weight_kg, base, warning, fallback)


def reconstruct(front, side, height_cm, weight_kg=None, *, split="full", baseline=False):
    """Return a real canonical Fit. A rejected correction retries the identical baseline."""
    validate_inputs(height_cm, weight_kg)
    obs = observe(front.profile, side.profile)
    obs.validate_pair()
    model = load(split)
    if baseline or "raised" in obs.flags:
        return reference(model, obs, height_cm, weight_kg)
    try:
        constraints, warning, fallback = estimate(model, obs, height_cm, weight_kg)
    except ValueError:
        return reference(model, obs, height_cm, weight_kg, "calibration")
    try:
        return solve(obs, height_cm, weight_kg, constraints, warning, fallback)
    except ValueError:
        return reference(model, obs, height_cm, weight_kg, "fit")
