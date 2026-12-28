"""Research-only BodyM calibration. Runtime inference uses NumPy only."""

import hashlib
import io
from functools import lru_cache
from pathlib import Path

import numpy as np

from gnm_features import COMPACT_WIDTHS, FULL_WIDTHS, GIRTH_TARGETS, TARGETS, descriptors

MODEL_PATH = Path(__file__).resolve().parents[1] / "models" / "bodym_v3.npz"


# Each estimator sees the same people with a different training perturbation.
VARIANTS = ("standard", "oblique", "tilt")


def transform(x, height_cm, weight_kg, compact=False):
    """Separate overall transverse scale from the shape of the two profiles.

    For mass m and stature h, an average radius in units of h scales like
    sqrt(m/h**3). Without mass, use the observed widths only. The constants
    keep the transformed features and targets near an ordinary human scale.
    """
    output = np.ones((len(x), len(TARGETS)))
    if weight_kg is not None:
        radius = np.sqrt(weight_kg / 65.0 * (170.0 / height_cm) ** 3)
        meta = np.column_stack((height_cm, radius, weight_kg / height_cm**2))
    else:
        # In full descriptors, columns 2:6 average upper / lower visible
        # widths across both views. Compact descriptors use the trunk only.
        radius = (
            x[:, COMPACT_WIDTHS].mean(1) / 0.22 if compact else x[:, FULL_WIDTHS].mean(1) / 0.16
        )
        radius = np.clip(radius, 0.50, 1.95)
        meta = np.column_stack((height_cm, radius, radius**2))
        output[:, : len(GIRTH_TARGETS)] = radius[:, None]
    return (
        x / np.clip(radius, 0.50, 1.95).astype(x.dtype)[:, None],
        meta,
        output * (height_cm[:, None] / 170.0),
    )


def design(x, meta, model):
    """Quadratic interactions in a regularized PCA subspace."""
    z = np.clip((x - model["mean"]) / model["std"], -4.5, 4.5)
    meta = np.clip((meta - model["meta_mean"]) / model["meta_std"], -7, 7) * 5
    score = z @ model["pca"]
    if model["clip"] > 0:
        # Suppress very local contour deviations (e.g. a short mask gap).
        projection = score @ model["pca"].T
        z = projection + np.clip(z - projection, -model["clip"], model["clip"])
        z = z.clip(-4.5, 4.5)
        score = z @ model["pca"]
    reduced = np.column_stack([meta, score])
    i, j = np.triu_indices(reduced.shape[1])
    interactions = reduced[:, i] * reduced[:, j]
    interactions[:, i != j] *= np.sqrt(2)
    interactions *= np.sqrt(0.2 / (x.shape[1] + meta.shape[1] * 25))
    return np.column_stack([np.full(len(z), 10.0), meta, z, interactions])


def regress(x, height_cm, weight_kg, model):
    normalized, meta, scale = transform(x, height_cm, weight_kg, model["compact"])
    z = design(normalized, meta, model)
    return (z @ model["coef"] + model["offset"]) * scale


def projection_error(x, model):
    """Distance from the silhouette feature subspace of this training split."""
    z = np.clip((x - model["mean"]) / model["std"], -4.5, 4.5)
    pca = model["pca"]
    return np.mean((z - (z @ pca) @ pca.T) ** 2, axis=-1)


@lru_cache(maxsize=2)
def load_calibration(path: Path):
    """Bind provenance to the same bytes as the cached coefficients."""
    if not path.is_file():
        raise RuntimeError("缺少研究權重，請見 models/README.md 的 BodyM 訓練步驟。")
    packed = path.read_bytes()
    with np.load(io.BytesIO(packed), allow_pickle=False) as data:
        if tuple(data["targets"]) != TARGETS or int(data["schema"]) != 3:
            raise ValueError("BodyM 權重版本與程式不相容。")
        models = {}
        for key in data.files:
            if "." in key:
                prefix, part = key.split(".", 1)
                models.setdefault(prefix, {})[part] = data[key].astype(float)
    return models, hashlib.sha256(packed).hexdigest()


def load_models(path=MODEL_PATH):
    return load_calibration(path)[0]


def ensemble_estimates(obs, height, weight=None, models=None):
    """The three members in cm plus their relative PCA errors, before mesh fitting."""
    models = load_models() if models is None else models
    meta = "hw" if weight is not None else "h"
    full, compact = descriptors(obs)
    # Retake is preferable when arms occlude the body. Still allow inspection
    # of the result with a warning and less reliance on arm-sensitive features.
    mode = "compact" if "arms" in obs.flags else "full"
    ensemble = [models[f"{meta}_{mode}_{variant}"] for variant in VARIANTS]
    x = full if mode == "full" else compact
    h = np.array([height * 100.0])
    w = None if weight is None else np.array([weight])
    normalized, metadata, scale = transform(x[None], h, w, mode == "compact")
    members = [
        (design(normalized, metadata, m) @ m["coef"] + m["offset"])[0] * scale[0] for m in ensemble
    ]
    distances = [projection_error(normalized[0], m) / m["threshold"] for m in ensemble]
    return np.asarray(members), np.asarray(distances)


def spread_limit(weight):
    return 0.60 if weight is None else 0.43


def comparison_score(members, distance, weight=None):
    """Rank repeated captures, using the same scale as the two calibration alerts.

    This dimensionless quantity is neither a probability nor a size error.
    Compare only the same person's repeated views at identical inputs.
    """
    spread = np.mean(members[:, :3].std(axis=0)) / spread_limit(weight)
    return float(max(np.median(distance), spread))


def predict(obs, height, weight=None, models=None, *, with_score=False):
    """Return constraints in metres and a silhouette distribution warning."""
    members, distances = ensemble_estimates(obs, height, weight, models)
    estimate = np.mean(members, axis=0) / 100
    if not np.isfinite(estimate).all() or (estimate <= 0).any():
        raise ValueError("輪廓超出模型範圍，請檢查身高和正側面照片。")
    warning = None
    if np.count_nonzero(distances > 1) > len(members) // 2:
        warning = "shape"
    elif np.std(members, axis=0)[:3].mean() > spread_limit(weight):
        # Approximate 95th percentile on subject-held-out train pairs.
        # Disagreement is a retake cue, not a personal error bar.
        warning = "unstable"
    constraints = dict(zip(TARGETS, estimate, strict=True))
    if with_score:
        return constraints, warning, comparison_score(members, distances, weight)
    return constraints, warning
