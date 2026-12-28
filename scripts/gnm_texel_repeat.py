"""Texel Part 2 真人重拍。五次獨立轉身，每次從二值前景取正面和近側面。

沒有量得的身高、體重或皮尺標註。固定身高 170 cm，只測量重複性。
研究用深度資料在記憶體轉成二值圖，不匯出個別影像、模型或尺寸。
"""

import argparse
import hashlib
import io
import json
import re
from collections import Counter, defaultdict
from itertools import combinations, groupby
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import _interval, _people_mean
from gnm_datasets import CIRC, DATA
from gnm_paths import output_dir
from gnm_photos import read_view
from gnm_pipeline import reconstruct
from gnm_predict import MODEL_PATH
from gnm_retake_eval import mask_key
from gnm_texel import SOURCE, binary_foreground, get_archive

ARCHIVE = {
    "filename": "Texel-BodyScan-Part2.7z",
    "metadata": "https://cloud-api.yandex.net/v1/disk/public/resources?"
    "public_key=https%3A%2F%2Fdisk.yandex.ru%2Fd%2FaXTJ1eoJYbJngA",
    "size": 980631831,
    "sha256": "026a4c367cac2df8690a0347e2ddc8b0552617ebdc22ad90db45cf4dd1a02a1d",
}
HEIGHT = 170.0
REPEATS = 5
KEYS = (*CIRC, "natural_waist", "thigh", "calf", "bicep", "forearm", "arm_length", "crotch_height")
GRID = np.linspace(0.12, 0.58, 33)


def recordings(path):
    """The verified archive is ordered by person and trial. Hold only one trial."""
    try:
        import libarchive
    except (ImportError, OSError) as exc:
        raise RuntimeError("需要 libarchive 與 uv sync --locked --extra research。") from exc
    with libarchive.file_reader(str(path)) as stream:
        files = (item for item in stream if item.isfile)
        for key, items in groupby(files, lambda item: "/".join(item.pathname.split("/")[:3])):
            if not re.fullmatch(r"Part2/Person\d{2}/\d{1,2}", key):
                raise ValueError("Texel Part 2 目錄不符。")
            frames = {}
            meta = {}
            for item in items:
                if not 0 < item.size <= 300000:
                    raise ValueError("Texel Part 2 影格大小異常。")
                name = item.pathname[len(key) + 1 :]
                if name in ("person.scan.xml", "params.json"):
                    meta[name] = b"".join(item.get_blocks())
                elif re.fullmatch(r"frames/\d+\.png", name):
                    frames[int(Path(name).stem)] = b"".join(item.get_blocks())
            yield key, meta, frames


def tags(xml):
    required = (
        ("group", "adult"),
        ("shoes", "barefoot"),
        ("make_depth_maps_publicly_available", "yes"),
    )
    if any(f"<{tag}>{text}</{tag}>".encode() not in xml for tag, text in required):
        raise ValueError("僅使用同意公開深度圖的赤腳成人樣本。")
    for cloth in ("tight", "underwear"):
        if f"<clothing>{cloth}</clothing>".encode() in xml:
            return cloth
    raise ValueError("資料缺少服裝類別。")


def side_cost(foreground):
    """Rank candidate angles using only the silhouette, not its inferred girths.

    Minimize the span across the upper shoulders and lower legs, with a
    penalty for large arm gaps. No waist, chest or hip diameter term.
    """
    mask = np.asarray(foreground, dtype=bool)[::3, ::3]
    labels, count = ndimage.label(mask, structure=np.ones((3, 3), bool))
    if not count:
        return np.inf
    component = labels == (np.argmax(np.bincount(labels.ravel())[1:]) + 1)
    rows = np.flatnonzero(component.any(axis=1))
    height = rows[-1] - rows[0] + 1
    if height < 60:
        return np.inf
    locations = rows[-1] - np.floor((np.arange(100) + 0.5) * height / 100).astype(int)
    line = component[locations]
    span = line.shape[1] - line.argmax(axis=1) - line[:, ::-1].argmax(axis=1)
    gap = span - line.sum(axis=1)
    return float(
        (np.median(span[74:81]) + 0.55 * np.median(span[17:33]) + 0.35 * np.median(gap[48:64]))
        / height
    )


def choose(frames):
    """Use the opening frame and a single early side view. Never retry after fitting."""
    names = sorted(frames)
    if len(names) < 80:
        raise ValueError("Texel Part 2 轉身影格不足。")

    def score(index):
        with Image.open(io.BytesIO(frames[names[index]]), formats=["PNG"]) as frame:
            # Eligibility for a view is independent of the per-pixel range.
            return side_cost(np.asarray(frame) > 0)

    idx = np.unique(np.rint(GRID * (len(names) - 1)).astype(int))
    costs = [score(i) for i in idx]
    if not np.isfinite(costs).any():
        raise ValueError("找不到側面候選影格。")
    return names[0], names[idx[np.argmin(costs)]]


def prepare(key, meta, frames):
    cloth = tags(meta["person.scan.xml"])
    lens = json.loads(meta["params.json"])["params"]["intrinsics"]
    first, second = choose(frames)
    views = [read_view(binary_foreground(frames[i], lens), "mask") for i in (first, second)]
    _, subject, trial = key.split("/")
    return subject, int(trial), cloth, views, len(frames)


def infer(pair):
    front, side = pair
    try:
        fit = reconstruct(front, side, HEIGHT).fit
    except ValueError as exc:
        return str(exc)
    return {"cm": [100 * fit.measurements[k] for k in KEYS], "warned": bool(fit.flags)}


def trials(archive, limit):
    groups = defaultdict(dict)
    for key, meta, frames in tqdm(
        recordings(archive), total=REPEATS * (limit or 42), desc="Texel turns", mininterval=20
    ):
        subject, idx, cloth, views, count = prepare(key, meta, frames)
        if idx in groups[subject] or not 0 <= idx < REPEATS:
            raise ValueError("Texel Part 2 重拍序號不符。")
        groups[subject][idx] = cloth, views, count
        if limit and len(groups) == limit and all(len(g) == REPEATS for g in groups.values()):
            break
    if len(groups) != (limit or 42):
        raise ValueError("Texel Part 2 人數不符。")
    return groups


def infer_group(group):
    """5 observed pairs on the diagonal, 20 crossed views off the diagonal."""
    rows = [group[i][1] for i in range(REPEATS)]
    return [[infer((front, side)) for _, side in rows] for front, _ in rows]


def changes(rows):
    """Absolute differences, not errors relative to a reference scanner."""
    from gnm_benchmark import weighted_quantile

    if not rows:
        return {"people": 0, "comparisons": 0}
    ids = np.asarray([key for key, delta in rows])
    diff = np.asarray([delta for key, delta in rows])
    _, group, n = np.unique(ids, return_inverse=True, return_counts=True)
    if diff.shape != (len(rows), len(KEYS)) or not np.isfinite(diff).all() or (diff < 0).any():
        raise ValueError("重拍差異無效。")
    main = diff[:, :3].mean(axis=1)
    people = _people_mean(main, ids)
    return {
        "people": len(people),
        "comparisons": len(rows),
        "mean_absolute_change_cm": float(people.mean()),
        "change_ci95_cm": _interval(people),
        "p90_change_cm": weighted_quantile(main, 1 / n[group], 0.90),
        "by_site_cm": {
            k: float(_people_mean(col, ids).mean()) for k, col in zip(KEYS, diff.T, strict=True)
        },
    }


def comparison(matrices):
    """Keep genuine repeats even if a crossed view failed. Match all four for attribution."""
    real, full, front, side = [], [], [], []
    failures, observed_failures = Counter(), Counter()
    warned = successful = 0
    for subject, matrix in enumerate(matrices):
        if len(matrix) != REPEATS or any(len(row) != REPEATS for row in matrix):
            raise ValueError("需要每人五次完整轉身。")
        for i, row in enumerate(matrix):
            for j, entry in enumerate(row):
                if isinstance(entry, str):
                    failures[entry] += 1
                    if i == j:
                        observed_failures[entry] += 1
                elif i == j:
                    successful += 1
                    warned += int(entry["warned"])
        for i, j in combinations(range(REPEATS), 2):
            a, b = matrix[i][i], matrix[j][j]
            if isinstance(a, str) or isinstance(b, str):
                continue
            aa, bb = (np.asarray(v["cm"]) for v in (a, b))
            real.append((subject, abs(aa - bb)))
            c, d = matrix[j][i], matrix[i][j]
            if isinstance(c, str) or isinstance(d, str):
                continue
            cc, dd = (np.asarray(v["cm"]) for v in (c, d))
            # Average both chronological directions before computing subject means.
            full.append((subject, abs(aa - bb)))
            front.append((subject, (abs(aa - cc) + abs(bb - dd)) * 0.5))
            side.append((subject, (abs(aa - dd) + abs(bb - cc)) * 0.5))
    result = {
        "people": len(matrices),
        "observed": len(matrices) * REPEATS,
        "observed_success": successful,
        "observed_warned": warned,
        "observed_failures": dict(observed_failures),
        "fits": len(matrices) * REPEATS**2,
        "all_failures": dict(failures),
        "repeat": changes(real),
        "matched": {
            key: changes(rows) for key, rows in (("front", front), ("side", side), ("both", full))
        },
    }
    if full:
        contrast = _people_mean(
            np.array([(s - f)[:3].mean() for (_, s), (_, f) in zip(side, front, strict=True)]),
            np.array([key for key, delta in full]),
        )
        result["side_minus_front_cm"] = float(contrast.mean())
        result["contrast_ci95_cm"] = _interval(contrast)
    return result


def report(groups, predictions):
    if set(groups) != set(predictions):
        raise ValueError("預測結果與轉身資料不完整。")
    buckets = defaultdict(list)
    hashes = [set(), set()]
    total = 0
    for key, group in groups.items():
        kinds = {q[0] for q in group.values()}
        if len(kinds) != 1 or len(group) != REPEATS:
            raise ValueError("同一人須有五次相同衣著類別的紀錄。")
        for _, views, count in group.values():
            for store, view in zip(hashes, views, strict=True):
                store.add(mask_key(view.mask))
            total += count
        buckets[kinds.pop()].append(predictions[key])
    return {
        "source": SOURCE,
        "archive_sha256": ARCHIVE["sha256"],
        "license": "CC BY-NC 4.0",
        "model_sha256": hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest(),
        "frames": total,
        "distinct_masks": dict(zip(("front", "side"), map(len, hashes), strict=True)),
        "input": "binary foreground only, first frame + fixed early side selection",
        "normalized_height_cm": HEIGHT,
        "weight_kg": None,
        "reference_girths": False,
        "repeats": REPEATS,
        "side_search_fractions": [float(GRID[0]), float(GRID[-1]), len(GRID)],
        "groups": {key: comparison(matrices) for key, matrices in buckets.items()},
    }


def main():
    from multiprocessing import Pool

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", type=Path, default=DATA)
    p.add_argument(
        "--download", action="store_true", help="僅供非商業研究。取得 Texel Part 2，約 981 MB。"
    )
    p.add_argument("--workers", type=int, default=1)
    p.add_argument("--limit", type=int, help="只跑前 N 人，另存 smoke。")
    args = p.parse_args()
    if args.workers < 1 or (args.limit is not None and not 1 <= args.limit <= 42):
        p.error("workers 需為正整數，limit 須為 1 至 42。")
    path = get_archive(args.data / "texel", args.download, **ARCHIVE)
    groups = trials(path, args.limit)
    with threadpool_limits(limits=1, user_api="blas"), Pool(args.workers) as pool:
        results = list(
            tqdm(
                pool.imap(infer_group, groups.values()),
                total=len(groups),
                desc="Repeated fits",
                mininterval=20,
            )
        )
    summary = report(groups, dict(zip(groups, results, strict=True)))
    out = output_dir("evaluation") / "photo"
    out.mkdir(exist_ok=True)
    dest = out / ("texel_repeat_smoke.json" if args.limit else "texel_repeat.json")
    dest.write_text(json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    print(dest)
    for name, group in summary["groups"].items():
        print(name, group["observed_success"], group["repeat"].get("mean_absolute_change_cm"))


if __name__ == "__main__":
    main()
