"""比較使用本人雙照和僅用身高、體重的結果，另將體格相近的兩人配對。"""

import argparse
import hashlib
import json
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path
from tempfile import TemporaryDirectory

import networkx as nx
import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import LENGTHS, MEASURES, MODES, _cases, _infer, _interval, _people_mean
from gnm_datasets import CIRC, DATA, samples
from gnm_paths import output_dir
from gnm_photos import MATTING
from gnm_predict import MODEL_PATH
from gnm_retake_eval import CALIBRATION, POSE

KEYS = tuple(k for k in MEASURES if k not in ("neck", "natural_waist"))
INDEX = [MEASURES.index(k) for k in KEYS]
SPLITS = ("testA", "testB", "rgb")
LIMITS = (2.0, 2.0)  # cm, kg
PROTOCOL = (
    "BodyM train robust cubic. Disjoint pairs within 2 cm and 2 kg, common midpoint inputs v1."
)


def people(rows):
    """Use the first numeric record for each participant, regardless of repeat count."""
    unique = {}
    for r in rows:
        prev = unique.setdefault(r.subject, r)
        if (prev.height, prev.weight) != (r.height, r.weight):
            raise ValueError("同一受試者的身高或體重紀錄不一致。")
    return list(unique.values())


def match(values, *, reverse_ties=False):
    """Maximize count, minimize distance, then disambiguate ties by file order."""
    values = np.asarray(values, dtype=float)
    # Across a matching, sum of squared row gaps is less than n³. Multiplying
    # distance by n³+1 makes the tie policy strictly secondary to distance.
    scale = len(values) ** 3 + 1
    graph = nx.Graph()
    for j, pair in enumerate(values):
        delta = np.abs(values[:j] - pair)
        for i in np.flatnonzero((delta <= np.asarray(LIMITS) + 1e-10).all(axis=1)):
            cost = round(float(delta[i] @ delta[i]) * 1_000_000)
            gap = (j - int(i)) ** 2
            graph.add_edge(int(i), j, weight=-cost * scale + (gap if reverse_ties else -gap))
    return sorted(tuple(sorted(x)) for x in nx.max_weight_matching(graph, maxcardinality=True))


def numbers(rows):
    return np.asarray([(r.height, r.weight) for r in rows], dtype=float)


def references(rows):
    return np.array([[r.target.get(LENGTHS.get(k, k), np.nan) for k in KEYS] for r in rows])


def jobs(rows, shared):
    for r in rows:
        yield r.front, r.side, r.height, r.weight, False
        if r.subject in shared:
            yield r.front, r.side, *shared[r.subject], False


def shared_inputs(unique, pairs):
    x = numbers(unique)
    shared = {}
    for i, j in pairs:
        midpoint = tuple(map(float, (x[i] + x[j]) / 2))
        shared[unique[i].subject] = shared[unique[j].subject] = midpoint
    return shared


def evaluate(split, root, pool, limit=None):
    rows = list(_cases(split, root))
    active = {r.subject for r in people(rows)[:limit]}
    rows = [r for r in rows if r.subject in active]
    unique = people(rows)
    values = numbers(unique)
    pairs = match(values) if split != "rgb" else []
    shared = shared_inputs(unique, pairs)

    tasks = list(jobs(rows, shared))
    results = pool.imap(_infer, tasks, chunksize=2)
    std, common = [], defaultdict(list)
    results = iter(
        tqdm(results, total=len(tasks), desc=f"{split} pairs (two modes)", mininterval=20)
    )
    for r in rows:
        std.append(next(results))
        if r.subject in shared:
            common[r.subject].append(next(results))
    if next(results, None) is not None:
        raise ValueError("實驗配對數不符。")
    return rows, std, pairs, dict(common)


def basis(features, use_weight):
    """Cubic baseline. The second coordinate is proportional to sqrt(mass / stature)."""
    h = (features[:, 0] - 170.0) / 10
    terms = [np.ones_like(h), h, h**2, h**3]
    if use_weight:
        width = (np.sqrt(features[:, 1] * 170.0 / (65 * features[:, 0])) - 1) * 10
        terms += [width, h * width, width**2, h**2 * width, h * width**2, width**3]
    return np.column_stack(terms)


def train_baseline(rows):
    """One record per training subject. Huber IRLS with a 1 cm transition for every site."""
    unique = people(rows)
    truth = references(unique)
    x = numbers(unique)
    if len(x) < 10 or not np.isfinite(truth).all() or not np.isfinite(x).all() or x.min() <= 0:
        raise ValueError("需要完整的訓練標註、身高及體重。")
    result = []
    for mode in MODES:
        design = basis(x, mode == "height_weight")
        coeff = np.linalg.lstsq(design, truth, rcond=None)[0]
        for j, target in enumerate(truth.T):
            for _ in range(24):
                w = 1 / np.sqrt(np.maximum(1.0, np.abs(target - design @ coeff[:, j])))
                coeff[:, j] = np.linalg.lstsq(design * w[:, None], target * w, rcond=None)[0]
        result.append(coeff)
    return result


def contrast(base, actual):
    """Paired loss in cm, already aggregated over each independent person or block."""
    diff = np.asarray(base) - np.asarray(actual)
    return {
        "baseline_cm": float(np.mean(base)),
        "images_cm": float(np.mean(actual)),
        "reduction_cm": float(diff.mean()),
        "ci95": _interval(diff),
        "improved": int((diff > 1e-9).sum()),
        "tied": int((abs(diff) <= 1e-9).sum()),
        "worse": int((diff < -1e-9).sum()),
    }


def ordinary(rows, results, coeff):
    # Pair the two methods only where the image fit succeeded. The numeric
    # baseline does not see any pictures, study partition or subject IDs.
    ok = [i for i, item in enumerate(results) if isinstance(item, list)]
    kept = [rows[i] for i in ok]
    out = {"pairs": len(rows), "success": len(kept), "people": len(people(rows))}
    if not kept:
        return out
    ids = np.array([r.subject for r in kept])
    meta, truth = numbers(kept), references(kept)
    for i, mode in enumerate(MODES):
        baseline = basis(meta, mode == "height_weight") @ coeff[i]
        mesh = np.array([results[j][i]["cm"] for j in ok])[:, INDEX]

        def compare(columns, subset=None, base=baseline, actual=mesh):
            valid = np.isfinite(truth[:, columns]).all(axis=1)
            if subset is not None:
                valid &= subset
            count = len(np.unique(ids[valid]))
            if count == 0:
                return None
            loss = []
            for x in (base, actual):
                error = abs(x[valid][:, columns] - truth[valid][:, columns]).mean(axis=1)
                loss.append(_people_mean(error, ids[valid]))
            return dict(people=count, pairs=int(valid.sum()), **contrast(*loss))

        primary = [KEYS.index(k) for k in CIRC]
        out[mode] = {"primary": compare(primary)}
        alerts = np.array([bool(set(results[j][i]["flags"]) & (POSE | CALIBRATION)) for j in ok])
        out[mode]["alerts"] = {}
        for name, mask in (("pose_or_shape", alerts), ("other", ~alerts)):
            if (item := compare(primary, mask)) and item["people"] >= 10:
                out[mode]["alerts"][name] = item
        for j, key in enumerate(KEYS):
            if (item := compare([j])) and item["people"] >= 10:
                out[mode][key] = item
    return out


def deviations(x):
    """Remove overall circumference to test the relative chest, waist and hip sizes."""
    return x - x.mean(axis=-1, keepdims=True)


def paired(rows, pairs, common):
    unique = people(rows)
    x = numbers(unique)
    truth = references(unique)[:, [KEYS.index(k) for k in CIRC]]
    out = {"blocks": len(pairs), "pairs": sum(map(len, common.values()))}
    gaps, raw = [], []
    index = [MEASURES.index(k) for k in CIRC]
    # For each image pair calculate loss both with the owner's references
    # and with the other participant's. Average first within people, then blocks.
    for a, b in pairs:
        block = []
        if not np.isfinite(truth[[a, b]]).all():
            continue
        for i, j in ((a, b), (b, a)):
            captures = common[unique[i].subject]
            if not captures or not all(isinstance(res, list) for res in captures):
                break
            pred = np.array([[z["cm"] for z in res] for res in captures])[:, :, index]
            ref = truth[[i, j]]
            losses = []
            for p, t in ((pred, ref), (deviations(pred), deviations(ref))):
                losses.append(abs(p[:, :, None, :] - t).mean((0, 3)))  # mode x own/other
            block.append(losses)
        if len(block) == 2:
            gaps.append(abs(x[a] - x[b]))
            raw.append(np.mean(block, axis=0))
    out.update(
        complete_blocks=len(raw),
        success=sum(isinstance(r, list) for captures in common.values() for r in captures),
    )
    if not raw:
        return out
    out["mean_gap"] = np.mean(gaps, axis=0).tolist()
    out["max_gap"] = np.max(gaps, axis=0).tolist()
    losses = np.asarray(raw)
    for i, metric in enumerate(("girth", "centered")):
        out[metric] = {}
        for j, mode in enumerate(MODES):
            own, other = losses[:, i, j].T
            out[metric][mode] = contrast(other, own)
    return out


def alternative(rows, pairs, common, pool):
    """Change only tie-breaking. Repeat fits when common inputs actually change."""
    unique = people(rows)
    alternate = match(numbers(unique), reverse_ties=True)
    if alternate == pairs:
        return None
    before = shared_inputs(unique, pairs)
    after = shared_inputs(unique, alternate)
    changed = [r for r in rows if r.subject in after and after[r.subject] != before.get(r.subject)]
    other = defaultdict(list, {k: common[k] for k in after if before.get(k) == after[k]})
    tasks = [(r.front, r.side, *after[r.subject], False) for r in changed]
    for r, res in zip(changed, pool.imap(_infer, tasks, chunksize=2), strict=True):
        other[r.subject].append(res)
    scores = paired(rows, alternate, other)
    scores.update(replaced_blocks=len(set(alternate) - set(pairs)), recomputed_pairs=len(tasks))
    return scores


def study(split, inputs, coeff, pool):
    rows, std, pairs, common = inputs
    result = ordinary(rows, std, coeff)
    if split != "rgb":
        result["matched"] = paired(rows, pairs, common)
        result["alternate"] = alternative(rows, pairs, common, pool)
    return result


def metadata(train):
    return {
        "protocol": PROTOCOL,
        "train_people": len(people(train)),
        "train_pairs": len(train),
        "limits": list(LIMITS),
        "unit": "cm",
        "model_sha256": hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest(),
        "matting": MATTING,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--limit", type=int, help="各組前 N 位，結果另存 smoke 檔")
    args = parser.parse_args()
    if args.workers < 1 or (args.limit is not None and args.limit < 1):
        parser.error("--workers 和 --limit 須大於 0")
    training = list(samples("train", args.data))
    out = metadata(training)
    with threadpool_limits(limits=1, user_api="blas"):
        baseline = train_baseline(training)
        with Pool(args.workers) as pool:
            for split in SPLITS:
                inputs = evaluate(split, args.data, pool, args.limit)
                out[split] = study(split, inputs, baseline, pool)
                print(split, out[split]["success"], "/", out[split]["pairs"], flush=True)
    folder = output_dir("evaluation") / "photo"
    folder.mkdir(exist_ok=True)
    dest = folder / ("photo_value_smoke.json" if args.limit else "photo_value.json")
    with TemporaryDirectory(dir=folder) as tmp:
        p = Path(tmp) / dest.name
        p.write_text(
            json.dumps(out, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf-8"
        )
        p.replace(dest)
    print(dest)


if __name__ == "__main__":
    main()
