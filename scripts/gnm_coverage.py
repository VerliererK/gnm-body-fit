"""檢查遠離影像邊緣、仍可能遺漏的頭頂或腳底。只供複核，不改動剪影或尺寸。"""

import hashlib
import io
from functools import lru_cache
from pathlib import Path

import numpy as np

CHANNELS = ("width", "span", "total", "centre")
ORDER = ("front_head", "side_head", "front_feet", "side_feet")
WEIGHTS = Path(__file__).resolve().parents[1] / "models" / "coverage_v1.npz"
EXPECTED_SHA256 = "a5ec0d067c2bd33896f3635c3575a9a62a2cf2694cb1cfd578ebf9c5a82da2c9"
# The second check is intentionally conservative on lateral foot silhouettes.
MARGIN = 4.0
# Relative to apparent standing height, independent of the 200 sampling levels.
EDGE_BAND = 0.015
MIN_HEIGHT = 200
LONG_FOOT = 0.105
THRESHOLDS = {"front_head": 0.40, "side_head": 0.50, "front_feet": 0.35, "side_feet": 0.30}
PARTS = ("mean", "std", "weights", "profile_mean", "profile_std", "original", "partial")


def detector_settings():
    return {
        "coverage_sha256": EXPECTED_SHA256,
        "rule": "endpoint band and long lateral foot v1",
        "thresholds": THRESHOLDS.copy(),
        "margin": MARGIN,
        "edge_band": EDGE_BAND,
        "min_height_px": MIN_HEIGHT,
        "long_foot": LONG_FOOT,
    }


def features(profiles, head, side):
    """Local normalized end widths, taper and centre motion. Orientation invariant."""
    p = np.asarray(profiles, dtype=float)
    if head:
        p = p[:, :, ::-1]
    width, span, total, centre = p.transpose(1, 0, 2)
    bounds = (0, 1, 3, 6, 10, 14, 19, 24, 29, 34, 39, 45)

    def pool(values):
        return np.column_stack(
            [values[:, a:b].mean(axis=1) for a, b in zip(bounds, bounds[1:], strict=False)]
        )

    wide = pool(width)
    shift = pool(centre if side else span - total)
    terms = [pool(total), wide, np.abs(np.diff(shift, axis=1))]
    for a, b in ((0, 4), (4, 15), (10, 26), (23, 32), (32, 47)):
        terms.extend(
            [
                np.ptp(width[:, a:b], axis=1),
                np.ptp(centre[:, a:b], axis=1),
                width[:, a:b].max(1),
                total[:, a:b].min(1),
            ]
        )
    terms.extend([wide[:, 1:] / wide[:, :-1].clip(0.02), np.ptp(centre[:, :17], axis=1)])
    return np.column_stack(terms)


def design(values, mean, std):
    normalized = ((values - mean) / std).clip(-5, 5)
    return np.column_stack(
        [
            normalized,
            np.maximum(normalized, 0),
            np.maximum(normalized - 1, 0),
            np.minimum(normalized + 1, 0),
            np.ones(len(values)),
        ]
    )


def end_shape(profiles, key):
    """Fine width, slope and taper at the end in question. No names or landmarks."""
    u = profiles[:, :, ::-1] if key.endswith("head") else profiles
    signals = [u[:, 0]]
    if key == "front_feet":
        signals.append(u[:, 2])
    parts = []
    for x in signals:
        parts.extend(
            [
                x[:, :14],
                x[:, 14:40:2],
                np.diff(x[:, :10], axis=1),
                np.diff(x[:, :15:2], axis=1),
                x[:, :1] / x[:, 1:6].clip(0.02),
            ]
        )
    return np.column_stack(parts)


@lru_cache(maxsize=1)
def load_detector():
    """Use only the small verified research model. A missing file cannot block a fit."""
    try:
        packed = WEIGHTS.read_bytes()
    except OSError:
        return None
    if hashlib.sha256(packed).hexdigest() != EXPECTED_SHA256:
        return None
    with np.load(io.BytesIO(packed), allow_pickle=False) as model:
        if int(model["schema"]) != 1:
            return None
        return {k: {s: model[k + "_" + s] for s in PARTS} for k in ORDER}


def score(profiles, key, params):
    """Uncalibrated margin for review only. Never used as a fitting residual."""
    terms = features(profiles, key.endswith("_head"), key.startswith("side_"))
    return design(terms, params["mean"], params["std"]) @ params["weights"]


def corroborated(view, profiles, key, params):
    """Avoid extrapolating from an unusual pose alone. Require evidence at the end."""
    p = view.profile
    head = key.endswith("head")
    # On small silhouettes a centred profile sample can land on the very
    # same pixel row as the endpoint. Always check a distinct interior band.
    body = view.mask[p.top : p.top + p.height_px]
    n = max(3, round(p.height_px * EDGE_BAND))
    band = (body[:n] if head else body[-n:][::-1]).sum(axis=1)
    extent = band[0] / p.height_px
    flat = extent >= (0.065 if head else 0.04) and band[0] >= 0.85 * max(band[1:])
    long_foot = key == "side_feet" and max(p.width[:6]) > LONG_FOOT
    # A complete foot often has a flat sole at low resolution. In this
    # case require BOTH a flat end and a profile resembling a partial foot.
    if flat and not long_foot:
        return True
    if long_foot and not flat:
        return False
    vec = ((end_shape(profiles, key)[0] - params["profile_mean"]) / params["profile_std"]).clip(
        -4, 4
    )

    def distance(group):
        return np.square(params[group] - vec).sum(1).min()

    return distance("partial") < THRESHOLDS[key] * (distance("original") + 0.001)


def coverage_flags(view, which):
    """Separate the optional review from the existing edge and size warnings."""
    if which not in ("front", "side"):
        raise ValueError("未知的拍攝方向。")
    profile = view.profile
    if "cropped" in profile.flags or profile.height_px < MIN_HEIGHT:
        return []
    models = load_detector()
    if models is None:
        return []
    values = np.array([[getattr(profile, k) for k in CHANNELS]], dtype=np.float32)
    return [
        key
        for key in ORDER
        if key.startswith(which + "_")
        and score(values, key, models[key])[0] > MARGIN
        and corroborated(view, values, key, models[key])
    ]


def coverage_advice(view, which):
    flags = coverage_flags(view, which)
    if not flags:
        return []
    label = "正面" if which == "front" else "側面"
    ends = "和".join("頭頂" if k.endswith("head") else "腳底" for k in flags)
    return [
        f"{label}剪影的{ends}可能不完整。請對照原圖，補回看得見的部分。若原圖也有缺漏，建議重拍。"
    ]
