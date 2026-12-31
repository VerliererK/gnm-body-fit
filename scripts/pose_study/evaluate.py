"""完整建模及配對評估。測試前先比對凍結檔。輸出只包含彙總結果。"""

import argparse
from dataclasses import dataclass
from multiprocessing import Pool

import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import MODES, _cases, _people_mean, weighted_quantile
from gnm_datasets import CIRC, DATA, samples
from gnm_measure import measure
from gnm_model import body
from gnm_photos import read_view
from gnm_pipeline import reconstruct as current
from gnm_retake_eval import mask_key
from pose_study import estimator, freeze
from pose_study.analysis.mass_proxy import reported_gaps
from pose_study.contours import pack, perspective
from pose_study.data import split_train
from pose_study.metrics import compare, retake_pairs, tally, write_report
from pose_study.workspace import directory


@dataclass
class Output:
    cm: list
    target: list
    flags: list
    fallback: str | None
    height_error: float
    error: str | None = None


def failure(kind):
    return Output([np.nan] * 3, [np.nan] * 3, [], None, np.nan, kind)


def arm(front, side, height, weight, split, baseline):
    try:
        if split == "full" and baseline:
            result = current(front, side, height, weight)
            fallback = None if result.constraints else "raised"
        else:
            result = estimator.reconstruct(
                front, side, height, weight, split=split, baseline=baseline
            )
            fallback = result.fallback
    except ValueError:
        return failure("建模或輸入檢查失敗。")
    raw = result.fit
    # Score the returned surface, independently of the regression and solver bookkeeping.
    actual, _ = measure(body(), raw.vertices, raw.joints)
    if not all(abs(actual[k] - raw.measurements[k]) < 1.0e-9 for k in (*CIRC, "height")):
        raise ArithmeticError("回量與 solver 的最後網格不符。")
    if not all(np.isfinite(actual[k]) and actual[k] > 0 for k in CIRC):
        return failure("無效的網格尺寸。")
    return Output(
        [100 * actual[k] for k in CIRC],
        [100 * result.constraints.get(k, np.nan) for k in CIRC],
        raw.flags,
        fallback,
        abs(100 * actual["height"] - height),
    )


def run_image(job):
    """Worker receives no reference sizes, demographic information or subject IDs."""
    front_path, side_path, height, weight, split = job
    try:
        front, side = read_view(front_path), read_view(side_path)
    except ValueError:
        bad = failure("讀圖或去背失敗。")
        return None, (), [(bad, bad), (bad, bad)], np.nan
    values = []
    for mass in (None, weight):
        values.append(
            tuple(arm(front, side, height, mass, split, baseline) for baseline in (True, False))
        )
    profiles = np.stack([pack(front.profile), pack(side.profile)])[None]
    q = perspective(profiles, estimator.load(split).params["camera"])
    return (
        (mask_key(front.mask), mask_key(side.mask)),
        (front.source, side.source),
        values,
        float(abs(q).max()),
    )


def details(runs, ids):
    pred = np.asarray([r.cm for r in runs])
    target = np.asarray([r.target for r in runs])
    good = np.isfinite(pred).all(1)
    calibrated = np.isfinite(target).all(1) & good
    out = {
        "failures": tally(r.error for r in runs),
        "fallbacks": tally(r.fallback for r in runs),
        "flags": tally(flag for r in runs for flag in r.flags),
        "calibrated_pairs": int(calibrated.sum()),
        "max_height_error_cm": max((r.height_error for r in runs if not r.error), default=None),
    }
    if calibrated.any():
        gap = abs(pred[calibrated] - target[calibrated])
        out["mesh_transfer_mae_cm"] = float(_people_mean(gap.mean(1), ids[calibrated]).mean())
        out["mesh_transfer_max_cm"] = float(gap.max())
    return out


def diagnostic(ids, y, a, b, runs, rows, *, gaps=None, max_q=None):
    """Predeclared descriptions, never used for exclusion, selection or weight changes."""
    out = {}
    valid = np.isfinite(a + b + y).all(1)
    bmi = np.array([r.weight / (r.height * 0.01) ** 2 for r in rows])
    masks = {
        "below_30": bmi < 30,
        "at_least_30": bmi >= 30,
        "at_least_35": bmi >= 35,
        "edge_contact": np.array(
            [bool({"front_cropped", "side_cropped"} & set(r.flags)) for r in runs]
        ),
        "no_edge_contact": np.array(
            [not {"front_cropped", "side_cropped"} & set(r.flags) for r in runs]
        ),
        "arms_or_side": np.array(
            [bool({"arms", "side_gap", "side_pose", "raised"} & set(r.flags)) for r in runs]
        ),
        "calibration_alert": np.array([bool({"unstable", "shape"} & set(r.flags)) for r in runs]),
    }
    masks["no_calibration_alert"] = ~masks["calibration_alert"]
    if max_q is not None:
        masks["perspective_below_0.10"] = max_q < 0.10
        masks["perspective_at_least_0.10"] = max_q >= 0.10
    if gaps is not None:
        # These are label-based descriptions. No record can be dropped or
        # re-estimated here. Stature and mass proxy are both separate from BMI.
        for name, delta in gaps.items():
            ok = np.isfinite(delta)
            if ok.any():
                out[name] = {
                    "people": len(np.unique(ids[ok])),
                    "mean_absolute": float(_people_mean(abs(delta[ok]), ids[ok]).mean()),
                    "at_least_3_pct": float(
                        100 * _people_mean(abs(delta[ok]) >= 3, ids[ok]).mean()
                    ),
                }
            masks[name + "_below_3"] = abs(delta) < 3.0
            masks[name + "_at_least_3"] = abs(delta) >= 3.0
        masks["both_gaps_below_3"] = np.logical_and.reduce(
            [abs(delta) < 3.0 for delta in gaps.values()]
        )
        masks["either_gap_at_least_3"] = np.logical_or.reduce(
            [abs(delta) >= 3.0 for delta in gaps.values()]
        )
    for key, p in (("baseline", a), ("candidate", b)):
        signed = p[valid] - y[valid]
        errors = abs(signed)
        if len(errors):
            misses = (errors > 3).sum(1)
            # If the largest and smallest signed errors differ by >6 cm,
            # no single additive correction can bring all three within 3 cm.
            # This statistic never corrects predictions or changes the pass rule.
            incompatible = np.ptp(signed, axis=1) > 6.0
            out[key] = {
                "signed_error_span_over_6_pct": float(
                    100 * _people_mean(incompatible, ids[valid]).mean()
                ),
                "number_of_sites_over_3_pct": [
                    float(100 * _people_mean(misses == n, ids[valid]).mean()) for n in range(4)
                ],
                "only_miss_pct": {
                    site: float(100 * _people_mean((misses == 1) & (err > 3), ids[valid]).mean())
                    for site, err in zip(CIRC, errors.T, strict=True)
                },
            }
    if valid.any():
        hit_a = abs(a[valid] - y[valid]).max(1) <= 3.0
        hit_b = abs(b[valid] - y[valid]).max(1) <= 3.0
        out["transitions_pct"] = {
            key: float(100 * _people_mean(mask, ids[valid]).mean())
            for key, mask in {
                "both_pass": hit_a & hit_b,
                "gain": ~hit_a & hit_b,
                "loss": hit_a & ~hit_b,
                "both_miss": ~hit_a & ~hit_b,
            }.items()
        }
    for key, group in masks.items():
        v = group & valid
        if len(np.unique(ids[v])) < 10:
            continue
        out[key] = {"share_pct": float(100 * _people_mean(group[valid], ids[valid]).mean())}
        for method, p in [("baseline", a), ("candidate", b)]:
            e = p[v] - y[v]
            people = ids[v]
            worst = abs(e).max(1)
            out[key][method] = {
                "people": len(np.unique(people)),
                "pairs": int(v.sum()),
                "pass_pct": float(_people_mean(worst <= 3, people).mean() * 100),
                "large_pct": float(_people_mean(worst > 5, people).mean() * 100),
                "contribution_to_miss_pp": float(
                    100
                    * _people_mean(
                        group[valid] & (abs(p[valid] - y[valid]).max(1) > 3), ids[valid]
                    ).mean()
                ),
                "bias_cm": [float(_people_mean(x, people).mean()) for x in e.T],
            }
    return out


def summarize(rows, results, split):
    subjects = np.array([r.subject for r in rows])
    y = np.array([[r.target.get(k, np.nan) for k in CIRC] for r in rows])
    keys = [r[0] for r in results]
    out = {"split": split, "sources": tally(source for r in results for source in r[1])}
    if split != "rgb":
        if any(k is None for k in keys):
            raise ValueError("BodyM 影像讀取失敗，請核對快取，不得只取成功讀取者。")
        trials, out["unmatched"] = retake_pairs(rows, keys)
        # Diagnostic access to additional labels only after all fits, never
        # within the image worker, and only on disjoint BodyM subjects.
        if split == "dev":
            source, _, held = split_train()
            train = [r for r, val in zip(source, held, strict=True) if not val]
        else:
            train = list(samples("train", DATA))
        gaps = reported_gaps(rows, train)
    else:
        trials = ()
    for i, label in enumerate(MODES):
        paired = [r[2][i] for r in results]
        reference, candidate = zip(*paired, strict=True)
        a, b = (np.array([r.cm for r in group]) for group in (reference, candidate))
        stat = compare(subjects, y, a, b, trials)
        stat["baseline_notes"] = details(reference, subjects)
        stat["candidate_notes"] = details(candidate, subjects)
        if split != "rgb":
            stat["diagnostic"] = diagnostic(
                subjects,
                y,
                a,
                b,
                reference,
                rows,
                gaps=gaps,
                max_q=np.array([r[3] for r in results]),
            )
        valid = np.isfinite(y + a + b).all(1)
        if valid.any():
            stat["signed_bias_cm"] = {
                name: [
                    float(_people_mean(s, subjects[valid]).mean()) for s in (p[valid] - y[valid]).T
                ]
                for name, p in [("baseline", a), ("candidate", b)]
            }
            _, group, counts = np.unique(subjects[valid], return_inverse=True, return_counts=True)
            stat["p90_max_abs_error_cm"] = {
                name: weighted_quantile(abs(p[valid] - y[valid]).max(1), 1 / counts[group], 0.90)
                for name, p in [("baseline", a), ("candidate", b)]
            }
        out[label] = stat
    return out


def evaluate(split, workers, limit=None):
    if split == "dev":
        rows, _, dev = split_train()
        cases = [row for row, used in zip(rows, dev, strict=True) if used][:limit]
        manifest = None
        source = "dev"
    else:
        manifest = freeze.verify()
        cases = list(_cases(split, DATA))
        source = "full"
        people, pairs = len({r.subject for r in cases}), len(cases)
        expected, count = freeze.SPLITS[split]
        if (expected is not None and people != expected) or pairs != count:
            raise ValueError(f"{split} 人數或案例數與預期不符。{people} 人，{pairs} 對。")
    if any(r.weight is None for r in cases):
        raise ValueError("此配對評估預期研究資料提供完整體重。")
    model = estimator.load(source)
    jobs = ((r.front, r.side, r.height, r.weight, source) for r in cases)
    with threadpool_limits(limits=1, user_api="blas"), Pool(workers) as pool:
        runs = list(tqdm(pool.imap(run_image, jobs), total=len(cases), desc=split, mininterval=45))
    out = summarize(cases, runs, split)
    out["candidate_sha256"] = model.digest
    out["manifest_sha256"] = manifest
    if manifest and freeze.verify() != manifest:
        raise ValueError("評估期間的凍結檔已改變。")
    for mode in MODES:
        summary = out[mode]
        if "metrics" in summary:
            print(mode, summary["metrics"]["pass_pct"], summary["paired"], flush=True)
    suffix = "-smoke" if limit else ""
    write_report(directory() / f"tight-meshes-{split}{suffix}.json", out)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--splits", nargs="+", choices=("dev", *freeze.SPLITS), default=["dev"])
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--limit", type=int, help="開發集冒煙測試，正式評估不支援。")
    args = p.parse_args()
    if args.limit is not None and (args.limit < 1 or args.splits != ["dev"]):
        p.error("limit 必須為正整數，只能用於 dev。")
    for key in args.splits:
        evaluate(key, args.workers, args.limit)
