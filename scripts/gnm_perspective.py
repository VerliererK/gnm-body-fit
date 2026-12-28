"""雙視角的相機俯仰複核。分數無角度真值保證，只供非商業研究。"""

import hashlib
import io
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter1d

from gnm_photos import LEVELS

WEIGHTS = Path(__file__).resolve().parents[1] / "models" / "perspective_v1.npz"
EXPECTED_SHA256 = "b31beda9dcddb7cfc79ea879a9a40a70b04d0005253641f319249e94acf10723"
ORDER = ("front", "side")
PARTS = ("mean", "std", "basis", "offset", "coef")
BANDS = (
    (1, 8),
    (8, 18),
    (18, 38),
    (38, 60),
    (61, 78),
    (80, 92),
    (95, 113),
    (114, 129),
    (128, 146),
    (146, 159),
    (161, 170),
    (171, 181),
    (181, 193),
    (192, 198),
)
HIGH = 15.0
LOW = -11.0
SINGLE_HIGH = 25.0
SINGLE_LOW = -20.0
MESSAGES = {
    "high": "輪廓可能受俯拍影響。請確認相機有沒有從高處往下拍。建議改用腰部高度、水平拍攝。",
    "low": "輪廓可能受仰拍影響。請確認相機有沒有從低處往上拍。建議改用腰部高度、水平拍攝。",
}


def features(profiles, side):
    """Visible width, span and occupied area only. No height, mass or pose annotations."""
    a = np.asarray(profiles, np.float32)
    width, span, occupied = gaussian_filter1d(a, 1.4, axis=2).transpose(1, 0, 2)
    area = occupied.clip(0.02, 0.6)
    # On a lateral view give the occupied width extra weight. Horizontal span
    # can cross an elbow gap, picking up background where the abdomen ends.
    signals = (area, occupied if side else span, width)
    bands = np.column_stack(
        [
            f(v[:, left:right], axis=1)
            for v in signals
            for f in (np.mean, np.max, np.min)
            for left, right in BANDS
        ]
    )
    lower = area[:, 10:68].mean(1)
    upper = area[:, 98:156].mean(1)
    normal = ((upper + lower) * 0.5).clip(0.022)
    ratios = np.column_stack(
        [area[:, left:right].mean(1) / normal for left, right in BANDS]
        + [lower, upper, upper / lower.clip(0.022)]
    )
    core = area[:, 5:172:5]
    return np.column_stack((core, np.log(core), width[:, 3:189:5], ratios, bands)).astype(float)


def design(z, basis):
    """Ridge features with quadratic terms along 18 principal axes."""
    coords = z @ basis
    i, j = np.triu_indices(coords.shape[1])
    pairs = coords[:, i] * coords[:, j] * np.sqrt(0.24 / z.shape[1])
    return np.column_stack((np.full(len(z), 5.0), z, pairs))


@lru_cache(maxsize=1)
def load_detector():
    try:
        data = WEIGHTS.read_bytes()
    except OSError:
        return None
    if hashlib.sha256(data).hexdigest() != EXPECTED_SHA256:
        return None
    with np.load(io.BytesIO(data), allow_pickle=False) as model:
        if int(model["schema"]) != 1:
            return None
        return {key: {k: model[f"{key}_{k}"] for k in PARTS} for key in ORDER}


def estimate(values, which, model):
    m = model[which]
    v = features(values, which == "side")
    z = ((v - m["mean"]) / m["std"]).clip(-3.7, 3.7)
    return design(z, m["basis"]) @ m["coef"] + m["offset"]


def inspect(profile, which, model):
    x = np.stack([profile.width, profile.span, profile.total])
    return estimate(x[None], which, model)[0]


def review(a, b):
    """A pair may include just one slanted photo. Suppress conflicting directions."""
    average = (a + b) * 0.5
    high = average >= HIGH or max(a, b) >= SINGLE_HIGH
    low = average <= LOW or min(a, b) <= SINGLE_LOW
    if high == low:
        return None
    return "high" if high else "low"


@dataclass(frozen=True)
class Warp:
    """One separable perspective approximation on the subject's vertical centre plane.

    For a downward elevation beta, with the image centre aimed at half-stature,
    the projective denominator is proportional to 1 - q * (y - 1/2), where
    q = (stature / horizontal distance) * sin(beta) * cos(beta). This planar
    approximation cannot undo depth-dependent occlusion, pose or lens distortion.
    """

    cosine: float
    q: float

    def to_photo(self, y):
        """Apparent normalized elevation and magnification of horizontal widths."""
        den = 1 - self.q * (y - 0.5)
        return y * (1 - 0.5 * self.q) / den, (1 - 0.25 * self.q**2) / (self.cosine * den)

    def rectify(self, profile):
        """Leave the unmodified source and its coordinate system available for overlay."""
        grid, mag = self.to_photo(LEVELS)

        def adjust(x):
            return np.interp(grid, LEVELS, x) / mag

        centre = adjust(profile.centre)
        centre -= np.median(centre[105:150])
        width = adjust(profile.width)
        total = adjust(profile.total)
        return replace(
            profile,
            width=width,
            span=adjust(profile.span),
            total=total,
            arms=np.maximum(total - width, 0),
            centre=centre,
            count=profile.count[np.clip(np.floor(grid * 200).astype(int), 0, 199)],
        )

    def panel(self, points, centre, top, height):
        x, y = points.T
        v, mag = self.to_photo(1 - (y - top) / height)
        return np.column_stack((centre + (x - centre) * mag, top + (1 - v) * height))

    def payload(self, centre, top, height):
        return {
            "cosine": self.cosine,
            "gradient": self.q,
            "centre": centre,
            "top": top,
            "stature": height,
        }


@dataclass(frozen=True)
class Correction:
    direction: str
    views: tuple[Warp, Warp]

    def diagnostics(self, *, applied):
        output = {
            "direction": self.direction,
            "applied": applied,
            "detector_sha256": EXPECTED_SHA256,
        }
        if applied:
            output["views"] = {
                k: {"cosine": w.cosine, "gradient": w.q}
                for k, w in zip(ORDER, self.views, strict=True)
            }
        return output

    def apply(self, a, b):
        return self.views[0].rectify(a), self.views[1].rectify(b)


STRENGTH = 0.85
MIN_PX = 250
MAX_DEGREES = 40.0
MAX_GRADIENT = 0.34
EXCLUDE_FLAGS = {"multiple", "cropped", "small"}
APPLIED = "研究用透視校正已套用。模型可能仍有偏差，請優先改用腰高水平拍攝的原圖。"
NOT_APPLIED = "這組輪廓不適用透視校正，已沿用原始擬合。"


def parameters(direction, values):
    """Conservative per-view shrinkage. Leave the other, level view unchanged."""
    sign = 1.0 if direction == "high" else -1.0

    def for_view(angle, gradient):
        response = max(sign * float(angle), 0.0)
        strength = STRENGTH * min(1.0, max(0.0, (response - 5.0) / 5.0))
        tilt = min(MAX_DEGREES, response * strength)
        q = sign * min(MAX_GRADIENT, max(0.0, sign * float(gradient) * strength))
        return Warp(float(np.cos(np.deg2rad(tilt))), q)

    return Correction(direction, tuple(for_view(*v) for v in values))


def eligible(profile):
    return profile.height_px >= MIN_PX and not EXCLUDE_FLAGS.intersection(profile.flags)


def ui_config():
    return {
        "high": HIGH,
        "low": LOW,
        "singleHigh": SINGLE_HIGH,
        "singleLow": SINGLE_LOW,
        "messages": MESSAGES,
    }


def preview(profile):
    model = load_detector()
    if model is None or not eligible(profile):
        return None
    return {name: float(inspect(profile, name, model)[0]) for name in ORDER}


def suggested(front, side):
    model = load_detector()
    if model is None or not all(map(eligible, (front, side))):
        return None
    values = [inspect(v, which, model) for v, which in zip((front, side), ORDER, strict=True)]
    direction = review(values[0][0], values[1][0])
    if direction is None:
        return None
    return parameters(direction, values)
