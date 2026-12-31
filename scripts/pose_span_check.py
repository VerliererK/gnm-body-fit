"""BodyM train 限定。網格在三條皮尺附近的投影寬深差有額外訊號嗎？

正式評估後另記錄的開發診斷。不讀測試資料，不修改候選或輸出個人特徵。
"""

import argparse
from multiprocessing import Pool
from pathlib import Path

import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import MODES
from gnm_datasets import CIRC
from gnm_features import TARGETS
from gnm_model import body
from gnm_observations import observe
from gnm_photos import LEVELS
from gnm_solver import Problem, fit, profile_edges
from pose_section_check import perimeter
from pose_study import freeze
from pose_study.analysis.offset import regression
from pose_study.contours import unpack
from pose_study.data import load, partition
from pose_study.metrics import compare, tally, write_report
from pose_study.recipes import SELECTED
from pose_study.validation import combined, estimates
from pose_study.workspace import directory

PENALTY = 300.0
FOLDS = tuple(f"fold-{i}" for i in range(4))


def ratios(obs, mesh, h):
    """Observed / projected trunk spans at the midpoint of each projected tape.

    Same ungrounded camera frame as gnm_projection. Compare to the projected
    envelope of the torso, not the foreshortened width of the tape itself.
    """
    problem = Problem(obs, h)
    b = body()
    vertices = b.vertices(mesh.x)
    ground = vertices[:, 1].min()
    vertices[:, 1] -= 0.5 * h
    scale = h * (problem.apparent + mesh.cameras[:, 0])
    shift = h * (problem.shift + mesh.cameras[:, 1])
    result = np.ones((3, 2))
    missing = 0
    for view, signal in enumerate((obs.trunk_width, obs.trunk_depth)):
        axis = view * 2
        rows = []
        for name in CIRC:
            ring = mesh.tapes[name].path
            y = (ring[:, 1] + ground - 0.5 * h) / (1 - ring[:, 2 - axis] / problem.distance)
            rows.append((y.max() + y.min()) * 0.5)
        order = np.argsort(rows)
        rows = np.asarray(rows)[order]
        keep, left, right = profile_edges(
            vertices, None, b.edges["torso"], rows, axis, problem.distance, bounds_only=True
        )
        positions = (rows[keep] - shift[view]) / scale[view] + 0.5
        visible = scale[view] * np.interp(positions, LEVELS, signal)
        valid = (positions >= LEVELS[0]) & (positions <= LEVELS[-1])
        valid &= (visible > 0) & (right > left)
        result[order[keep][valid], view] = visible[valid] / (right - left)[valid]
        missing += len(rows) - int(valid.sum())
    return result, missing


def readout(mesh, factors, height):
    """Keep the tape path in a unit box, separately rescale its two spans."""
    rings = [mesh.tapes[k].path * 100 for k in CIRC]
    polygons = [p[:, [0, 2]] for p in rings]
    spans = np.array([np.ptp(p, axis=0) for p in polygons])
    original = np.array([mesh.measurements[k] * 100 for k in CIRC])
    visible = spans * factors
    direct = np.array([perimeter(p, s) for p, s in zip(polygons, visible, strict=True)])
    levels = np.array([p[0, 1] for p in rings])
    control = np.r_[height, original, levels, spans.ravel()]
    return original, direct, control, (visible - spans).ravel()


def reconstruct(job, change=None):
    p, facing, height, mass, targets = job
    obs = observe(*(unpack(a, b) for a, b in zip(p, facing, strict=True)))
    cm = targets.copy()
    if change is not None:
        cm[:3] += change
    if not np.all(np.isfinite(cm) & (cm > 0)):
        raise ValueError("缺少有效校正約束。")
    constraints = dict(zip(TARGETS, cm / 100, strict=True))
    return obs, fit(obs, height / 100, mass, constraints)


def measure_one(job):
    try:
        obs, mesh = reconstruct(job)
    except ValueError:
        return None, "constraints" if not np.isfinite(job[-1]).all() else "fit"
    factors, missing = ratios(obs, mesh, job[2] / 100)
    return (*readout(mesh, factors, job[2]), missing), None


def refit(item):
    job, change, initial = item
    try:
        _, mesh = reconstruct(job, change)
    except ValueError:
        return initial, "unmodified"
    return np.array([100 * mesh.measurements[k] for k in CIRC]), None


def inputs(data, split, mode):
    if split not in (*FOLDS, "dev"):
        raise ValueError("寬深檢查只用按人保留的 BodyM train。")
    idx = np.flatnonzero(partition(data["ids"], split)[1])
    d = estimates(split)
    if d["keys"][0] != "clean" or not np.array_equal(d["ids"], data["ids"][idx]):
        raise ValueError("輪廓與折外預測不一致。")
    np.testing.assert_array_equal(d["y"], data["y"][idx])
    pred, share = combined(d, mode, SELECTED[mode])
    jobs = [
        (
            data["profiles"][j],
            data["facing"][j],
            data["h"][j],
            data["w"][j] if mode and share[0, i, 0] < 1 else None,
            pred[0, i],
        )
        for i, j in enumerate(idx)
    ]
    return idx, jobs


def compare_mode(data, pool, mode):
    train = [inputs(data, name, mode) for name in FOLDS]
    it = np.concatenate([idx for idx, _ in train])
    iv, dev = inputs(data, "dev", mode)
    if set(data["ids"][it]) & set(data["ids"][iv]) or not np.array_equal(
        np.sort(np.r_[it, iv]), np.arange(len(data["ids"]))
    ):
        raise ValueError("同人跨組或分組不完整。")
    jobs = [job for _, group in train for job in group] + dev
    runs = list(
        tqdm(pool.imap(measure_one, jobs), total=len(jobs), desc=MODES[mode], mininterval=60)
    )
    out = {}
    matrices = []
    for name, idx, batch in (("folds", it, runs[: len(it)]), ("dev", iv, runs[len(it) :])):
        valid = np.array([r is not None for r, _ in batch])
        ids = data["ids"][idx]
        group = [r for r, _ in batch if r is not None]
        out[name] = {
            "attempted_pairs": len(batch),
            "attempted_people": len(np.unique(ids)),
            "paired": len(group),
            "people": len(np.unique(ids[valid])),
            "failures": tally(f for _, f in batch),
            "unavailable_spans": sum(int(r[-1]) for r in group),
        }
        base, direct, control, gaps, _ = map(np.asarray, zip(*group, strict=True))
        matrices.append((ids[valid], data["y"][idx[valid], :3], base, direct, control, gaps))
    # The 1,170 development pairs were all successful in the original evaluation.
    # Do not score a reduced development cohort if the cache no longer reproduces it.
    if out["dev"]["failures"]:
        raise ValueError("開發組未完整重現。")
    people, truth, fitted, _, control, extra = matrices[0]
    ids, y, initial, direct, observed, gaps = matrices[1]
    trials = data["trials"]
    selected = np.isin(trials, iv)
    if not np.array_equal(selected[:, 0], selected[:, 1]):
        raise ValueError("同一人的重拍跨組。")
    trials = np.searchsorted(iv, trials[selected[:, 0]])
    out["direct_tape_only"] = compare(ids, y, initial, direct, trials)
    out["refit_fallbacks"] = {}
    predictions = {}
    for key, a, b in (
        ("control", control, observed),
        ("with_gaps", np.column_stack((control, extra)), np.column_stack((observed, gaps))),
    ):
        delta = regression(a, b, truth - fitted, people, penalty=PENALTY)
        tasks = zip(dev, delta, initial, strict=True)
        rows = list(tqdm(pool.imap(refit, tasks), total=len(dev), desc=key, mininterval=60))
        out["refit_fallbacks"][key] = tally(f for _, f in rows)
        predictions[key] = np.array([v for v, _ in rows])
        out[key] = compare(ids, y, initial, predictions[key], trials)
    out["with_gaps_vs_control"] = compare(
        ids, y, predictions["control"], predictions["with_gaps"], trials
    )
    return out


def run(workers):
    manifest = freeze.verify()
    out = {
        "manifest_sha256": manifest,
        "supplement_after_formal_evaluation": True,
        "supplement_sha256": freeze.sha256(Path(__file__)),
        "section_code_sha256": freeze.sha256(Path(__file__).with_name("pose_section_check.py")),
        "data": "BodyM train only: four out-of-fold groups to learn residuals, dev for comparison",
        "reference": "mesh fitted to the unperturbed development candidate constraints",
        "penalty": PENALTY,
        "sites": CIRC,
    }
    data = load()
    with threadpool_limits(limits=1, user_api="blas"), Pool(workers) as pool:
        for mode, label in enumerate(MODES):
            out[label] = compare_mode(data, pool, mode)
    if freeze.verify() != manifest:
        raise ValueError("凍結檔已變動。")
    write_report(directory() / "supplement-spans-dev.json", out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=2)
    run(**vars(parser.parse_args()))
