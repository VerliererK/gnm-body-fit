"""預測層面的開發比較。在固定照片上比較約束，另以 evaluate 量測完整網格。"""

import argparse

import numpy as np
from threadpoolctl import threadpool_limits

from gnm_benchmark import MODES
from gnm_features import descriptors
from gnm_observations import observe
from gnm_predict import VARIANTS, load_models, regress
from pose_study.analysis.diagnostics import scores
from pose_study.contours import correct, unpack
from pose_study.data import load, partition
from pose_study.estimator import branch, combine, reconcile, scale_cues
from pose_study.metrics import compare, write_report
from pose_study.recipes import CONFIGS, SELECTED, Fusion
from pose_study.stress import conditions
from pose_study.workspace import calibration_path, directory, read, stage


def observations(pairs, faces):
    """Only a development-time speedup. Test comparisons call the real reconstruction."""
    flags = []
    features = []
    for profiles, facing in zip(pairs, faces, strict=True):
        obs = observe(*(unpack(p, o) for p, o in zip(profiles, facing, strict=True)))
        try:
            obs.validate_pair()
            valid = "raised" not in obs.flags
        except ValueError:
            valid = False
        flags.append((valid, "arms" in obs.flags))
        features.append(descriptors(obs))
    valid, arms = np.array(flags).T
    full, compact = map(np.stack, zip(*features, strict=True))
    return valid, arms, full, compact


def regression_batch(features, heights, weights, model):
    valid, arms, full, compact = features
    out = np.full((2, len(heights), 12), np.nan)
    for i, mode in enumerate(("h", "hw")):
        for name, mask, x in (("compact", arms & valid, compact), ("full", ~arms & valid, full)):
            if not mask.any():
                continue
            out[i, mask] = np.mean(
                [
                    regress(
                        x[mask],
                        heights[mask],
                        weights[mask] if i else None,
                        model[f"{mode}_{name}_{variant}"],
                    )
                    for variant in VARIANTS
                ],
                axis=0,
            )
    out[~(np.isfinite(out) & (out > 0)).all(-1)] = np.nan
    return out


def fallback(original, estimate, rect_valid):
    """Mirror the runtime decision for a whole set of measurement constraints."""
    accepted = rect_valid & np.isfinite(original).all(-1)
    accepted &= (np.isfinite(estimate) & (estimate > 0)).all(-1)
    return np.where(accepted[..., None], estimate, original)


def baseline_batch(pairs, faces, heights, weights, model):
    return regression_batch(observations(pairs, faces), heights, weights, model)


def profile_predictions(model, p, f, h, w, *, cache=None):
    """僅在開發組整批計算。cache 可在同一批影像變動身高與體重時重用。"""
    if cache is None:
        cache = {}
    if not cache:
        fixed = correct(p, model.params["camera"])
        cache.update(fixed=fixed, original=observations(p, f), corrected=observations(fixed, f))
    fixed = cache["fixed"]
    raw = regression_batch(cache["original"], h, w, model.baseline)
    reference = regression_batch(cache["corrected"], h, w, model.baseline)
    unweighted, weighted = [
        branch(model.params, i, reference[i], fixed, f, h, mass) for i, mass in enumerate((None, w))
    ]
    weighted, _ = reconcile(unweighted, weighted, scale_cues(fixed, h, w))
    valid = np.isfinite(reference).all(-1)
    valid[1] &= valid[0]
    pred = fallback(raw, np.stack([unweighted, weighted]), valid)
    return raw[:, :, :3], pred[:, :, :3]


def table(data, split):
    _, dev = partition(data["ids"], split)
    dest = stage(split)
    camera = read(dest / "camera.npz")
    calibration = load_models(calibration_path(split))
    h, w = data["h"][dev], data["w"][dev]
    trials = data["trials"]
    trials = np.searchsorted(np.flatnonzero(dev), trials[dev[trials[:, 0]]])
    raw = []
    fixed = []
    valid = []
    cues = []
    keys = []
    for key, p, f in conditions(data, dev):
        original = baseline_batch(p, f, h, w, calibration)
        adjusted = correct(p, camera)
        cues.append(scale_cues(adjusted, h, w))
        rect = baseline_batch(adjusted, f, h, w, calibration)
        valid.append(np.isfinite(rect).all(-1))
        fixed.append(fallback(original, rect, valid[-1]))
        raw.append(original)
        keys.append(key)
        print(split, key, "valid", np.isfinite(original[0, :, 0]).sum(), flush=True)
    np.savez(
        dest / "baselines.npz",
        raw=np.stack(raw, axis=1),
        fixed=np.stack(fixed, axis=1),
        rect_valid=np.stack(valid, axis=1),
        cues=np.stack(cues),
        ids=data["ids"][dev],
        y=data["y"][dev],
        trials=trials,
        keys=keys,
    )


def estimates(split):
    """彙整單一保留組所需的約束，維持情境、照片順序。"""
    root = stage(split)
    b = read(root / "baselines.npz")
    for tag, spec in CONFIGS.items():
        b[tag] = np.load(root / tag / f"dev-{spec.epochs}.npy", allow_pickle=False)
    return b


def aggregate(splits):
    cases = [estimates(s) for s in splits]
    offsets = np.cumsum([0, *[len(x["ids"]) for x in cases]])
    trials = np.concatenate([v["trials"] + offsets[j] for j, v in enumerate(cases)])
    for i, x in enumerate(cases):
        np.testing.assert_array_equal(cases[0]["keys"], x["keys"])
        for prior in cases[:i]:
            if set(x["ids"]) & set(prior["ids"]):
                raise ValueError("受試者重複計入驗證。")
    merged = {"keys": cases[0]["keys"], "trials": trials}
    for axis, keys in enumerate((("ids", "y"), ("cues", *CONFIGS), ("raw", "fixed", "rect_valid"))):
        for k in keys:
            merged[k] = np.concatenate([s[k] for s in cases], axis=axis)
    return merged


def combined(d, mode, spec):
    def estimate(i, rule):
        return combine(d["fixed"][i], d, rule)

    p = estimate(mode, spec)
    share = np.zeros_like(p[..., :1])
    if mode:
        p, share = reconcile(estimate(0, SELECTED[0]), p, d["cues"])
    valid = d["rect_valid"][: mode + 1].all(0)
    raw = d["raw"][mode]
    return fallback(raw, p, valid), np.where(
        valid[..., None] & np.isfinite(raw[..., :1]), share, 0.0
    )


def ablations(d, mode):
    ids, y, trials = d["ids"], d["y"][:, :3], d["trials"]
    raw = d["raw"][mode, :, :, :3]
    fixed = d["fixed"][mode, :, :, :3]
    spec = SELECTED[mode]
    candidates = {"raw": raw, "camera": fixed}
    for tag, cfg in CONFIGS.items():
        if cfg.mode == mode:
            candidates[tag] = fallback(d["raw"][mode], d[tag], d["rect_valid"][mode])[..., :3]
    for weight in (0.25, 0.4, 0.5, 0.6, 0.75, 1.0):
        est, _ = combined(d, mode, Fusion(spec.members, weight))
        candidates[f"blend_{weight}"] = est[..., :3]
    if mode:
        for tag in ("fixed-1", "aligned-1", "aligned-b-1", "swap-1"):
            est, _ = combined(d, mode, Fusion((tag,), spec.aligned_weight))
            candidates["blend_" + tag] = est[..., :3]
        for tag, names in (
            ("original", ("aligned-1", "aligned-b-1")),
            ("replace", ("swap-1", "aligned-b-1")),
            ("triple", ("aligned-1", "aligned-b-1", "swap-1")),
        ):
            est, _ = combined(d, mode, Fusion(names, spec.aligned_weight))
            candidates["group_" + tag] = est[..., :3]
    result = {}
    for i, key in enumerate(d["keys"]):
        result[str(key)] = {label: scores(y, p[i], ids, trials) for label, p in candidates.items()}
    if mode:
        result["fixed_vs_learned"] = compare(
            ids, y, candidates["fixed-1"][0], candidates["aligned-1"][0], trials
        )
        result["swap_vs_matched"] = compare(
            ids, y, candidates["aligned-1"][0], candidates["swap-1"][0], trials
        )
        for tag in ("replace", "triple"):
            result[f"{tag}_vs_original"] = compare(
                ids, y, candidates["group_original"][0], candidates["group_" + tag][0], trials
            )
    return result


def training_controls():
    """Hold the data split, seed, network and training duration fixed. No blending."""
    split = "dev"
    d = estimates(split)
    root = stage(split)
    original = d["raw"][1]
    valid = d["rect_valid"][1]
    predictions = {}
    for tag in ("aligned-1", "real-1", "labels-1"):
        model = np.load(root / tag / "dev-70.npy", allow_pickle=False)
        predictions[tag] = fallback(original, model, valid)[..., :3]
    result = {}
    for i, condition in enumerate(d["keys"]):
        result[str(condition)] = {
            tag: compare(d["ids"], d["y"][:, :3], predictions["aligned-1"][i], pred[i], d["trials"])
            for tag, pred in predictions.items()
            if tag != "aligned-1"
        }
    write_report(directory() / "tight-training-controls-dev.json", result)


def report(splits):
    d = aggregate(splits)
    out = {}
    for mode, label in enumerate(MODES):
        ids, y, trials = d["ids"], d["y"][:, :3], d["trials"]
        out[label] = {"ablations": ablations(d, mode)}
        prediction, share = combined(d, mode, SELECTED[mode])
        for i, key in enumerate(d["keys"]):
            raw = d["raw"][mode, i, :, :3]
            stats = compare(ids, y, raw, prediction[i, :, :3], trials)
            s = share[i]
            stats["weight_ignored"] = int((s == 1.0).sum())
            stats["weight_discounted"] = int(((s > 0.0) & (s < 1.0)).sum())
            out[label][str(key)] = stats
            print(
                label,
                key,
                [
                    round(stats["metrics"][k]["candidate"], 3)
                    for k in ("pass_pct", "large_pct", "macro_mae_cm")
                ],
                flush=True,
            )
    write_report(
        directory()
        / ("tight-cv.json" if len(splits) > 1 else f"tight-constraints-{splits[0]}.json"),
        out,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--splits", nargs="+", default=["dev"], choices=["dev", *(f"fold-{j}" for j in range(4))]
    )
    action = p.add_mutually_exclusive_group()
    action.add_argument("--baselines", action="store_true")
    action.add_argument("--training-controls", action="store_true")
    args = p.parse_args()
    with threadpool_limits(limits=1, user_api="blas"):
        if args.baselines:
            d = load()
            for split in args.splits:
                table(d, split)
        elif args.training_controls:
            if args.splits != ["dev"]:
                p.error("額外訓練對照只用於原始開發集。")
            training_controls()
        else:
            report(args.splits)
