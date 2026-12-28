"""額外的橫向去背比較。以原始去背為對照，沒有候選時保留原剪影。"""

import argparse
import hashlib
import io
import json
from collections import Counter
from multiprocessing import Pool
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import _interval
from gnm_comfi import PARTS, gnm_lengths, references
from gnm_comfi_data import MANIFEST_SHA256, SOURCE, VIEWS, decode_frame, inputs, manifest, prepare
from gnm_datasets import CIRC, DATA
from gnm_landscape import SETTINGS, reframe
from gnm_model import body
from gnm_nomo import DOI, MEASURES, get_files
from gnm_paths import output_dir
from gnm_photo_changes import ENCODE, MODES, convert
from gnm_photos import MATTING, read_image, read_view, view_from_image
from gnm_pipeline import reconstruct
from gnm_predict import MODEL_PATH
from gnm_rendered import CONDITIONS, files, paths
from gnm_rendered_tape import cohorts

PROTOCOL = "Reframe v1, COMFI and 16:9 NOMO, identical pixels within the source frame."
SEED = 329217
METHODS = ("original", "reframed")
HEIGHT = 170.0
BACKGROUNDS = CONDITIONS[1:]
SITES = (*CIRC, "natural_waist")
VARIANTS = ("original", "mirror", "jpeg90", "jpeg640", "jpeg480")


def widen(photo, rng):
    """Reproduce an off-centre subject. Change only the amount of background."""
    width, height = photo.size
    canvas = round(height * 16 / 9)
    if canvas <= width:
        raise ValueError("NOMO 橫幅測試需使用原直式影像。")
    left = int(rng.integers(round(0.30 * canvas - width / 2), round(0.70 * canvas - width / 2)))
    rgb = np.asarray(photo.convert("RGB"))
    pad = ((0, 0), (left, canvas - width - left), (0, 0))
    return Image.fromarray(np.pad(rgb, pad, mode="edge")), left


def versions(photo):
    try:
        original = view_from_image(photo)
    except ValueError:
        return None, None, "no_view"
    if original.source != "ppmattingv2":
        raise ValueError("應為 PP-MattingV2 彩照去背。")
    candidate = reframe(photo, original)
    return original, candidate.view or original, candidate.reason


def measure(views, height, kg=None, *, segments=False):
    if any(v is None for v in views):
        return None
    try:
        result = reconstruct(*views, height, kg)
    except ValueError:
        return None
    out = {key: result.fit.measurements[key] * 100 for key in SITES}
    if segments:
        distances = gnm_lengths(body(), result.fit.joints)[: len(PARTS)]
        out.update(zip(PARTS, distances, strict=True))
    return out


def matte_score(pair, source, left):
    """Reference mask is used only to score a completed view in the same pixel grid."""
    row = []
    for view in pair:
        if view is None:
            row.append(0.0)
            continue
        truth = np.zeros_like(view.mask)
        truth[:, left : left + source.mask.shape[1]] = source.mask
        row.append(100 * (view.mask & truth).sum() / (view.mask | truth).sum())
    return row


def render_pair(job):
    """Only the height goes into the two fits. No tape values or group metadata."""
    seq, root, key, height = job
    results = {}
    for bg in BACKGROUNDS:
        # Both backgrounds share the same camera framing for the same person.
        rng = np.random.default_rng(SEED + seq)
        pairs = [widen(read_image(p), rng) for p in paths(root, key, bg)]
        views = [versions(image) for image, _ in pairs]
        scores = {}
        for j, method in enumerate(METHODS):
            pair = [row[j] for row in views]
            scores[method] = {
                "normalized": measure(pair, HEIGHT),
                "recorded": measure(pair, height),
            }
        results[bg] = scores, views, [left for _, left in pairs]
    ref = [read_view(p, mode="mask") for p in paths(root, key, "silh")]
    measurements = {"mask": measure(ref, HEIGHT)}
    for bg, (scores, views, offsets) in results.items():
        scores["iou"] = [
            matte_score(v[:2], a, left) for v, a, left in zip(views, ref, offsets, strict=True)
        ]
        scores["status"] = [v[2] for v in views]
        measurements[bg] = scores
    return measurements


def real_pair(job):
    """Both views of a given person are processed together, within the fixed experiment."""
    frames, height, weight = job
    images = [read_image(io.BytesIO(f)).convert("RGB") for f in frames]
    out = {}
    for variant in VARIANTS:
        photos = images if variant == "original" else [convert(im, variant) for im in images]
        trials = [versions(photo) for photo in photos]
        row = out[variant] = {"status": [v[2] for v in trials]}
        for j, method in enumerate(METHODS):
            pair = [v[j] for v in trials]
            row[method] = {
                mode: measure(
                    pair, height, weight if mode == "height_weight" else None, segments=True
                )
                for mode in MODES
            }
    return out


def comparison(changes, sites):
    """Input shape (people, 2 pipelines, sites). Resample people after averaging conditions."""
    x = np.asarray(changes, dtype=float)
    if (
        x.shape != (len(x), 2, len(sites))
        or not len(x)
        or not np.isfinite(x).all()
        or (x < 0).any()
    ):
        raise ValueError("應使用同一批人的兩組完整絕對差。")
    individual = x.mean(2)
    delta = individual[:, 0] - individual[:, 1]
    return {
        "people": len(x),
        "mean_cm": dict(zip(METHODS, individual.mean(0).tolist(), strict=True)),
        "per_site_cm": {
            key: dict(zip(sites, row.tolist(), strict=True))
            for key, row in zip(METHODS, x.mean(0), strict=True)
        },
        "reduction_cm": float(delta.mean()),
        "ci95_cm": _interval(delta),
        "smaller": int((delta > 1e-9).sum()),
        "larger": int((delta < -1e-9).sum()),
        "tied": int((abs(delta) <= 1e-9).sum()),
    }


def difference(a, b, keys):
    return [abs(a[k] - b[k]) for k in keys]


def status(rows):
    return dict(sorted(Counter(flag for row in rows for flag in row["status"]).items()))


def summarize_nomo(rows, labels):
    assert len(rows) == len(labels)
    if any(row["mask"] is None for row in rows):
        raise ValueError("NOMO 原始剪影有缺漏。")
    valid = [
        i
        for i, row in enumerate(rows)
        if all(
            row[bg][mode][task] is not None
            for bg in BACKGROUNDS
            for mode in METHODS
            for task in ("normalized", "recorded")
        )
    ]
    out = {"people": len(rows), "common": len(valid)}
    paired = []
    for bg in BACKGROUNDS:
        batch = [row[bg] for row in rows]
        iou = np.stack([row["iou"] for row in batch]).mean((0, 1))
        change = np.array(
            [
                [difference(batch[i][m]["normalized"], rows[i]["mask"], CIRC) for m in METHODS]
                for i in valid
            ]
        )
        paired.append(change)
        item = out[bg] = {
            "status": status(batch),
            "iou_pct": dict(zip(METHODS, iou.tolist(), strict=True)),
            "success": {
                m: {
                    key: sum(r[m][key] is not None for r in batch)
                    for key in ("normalized", "recorded")
                }
                for m in METHODS
            },
            "normalized": comparison(change, CIRC),
            "scan": {},
        }
        for group in MEASURES:
            keys = tuple(MEASURES[group])
            with_truth = [
                i
                for i in valid
                if labels[i][0] == group and all(np.isfinite(labels[i][1][k]) for k in keys)
            ]
            if with_truth:
                errors = [
                    [difference(batch[i][m]["recorded"], labels[i][1], keys) for m in METHODS]
                    for i in with_truth
                ]
                item["scan"][group] = comparison(errors, keys)
    out["combined"] = comparison(np.mean(paired, axis=0), CIRC)
    return out


def summarize_comfi(rows, truth):
    """Four segment errors use Vicon. Girth comparisons here are only repeatability."""
    if len(rows) != len(truth):
        raise ValueError("COMFI 實拍與對照未對齊。")
    valid = [
        i
        for i, row in enumerate(rows)
        if all(row[v][m][mode] is not None for v in VARIANTS for m in METHODS for mode in MODES)
    ]
    out = {
        "people": len(rows),
        "common": len(valid),
        "versions": {},
        "segments": {},
        "differences": {},
    }
    for key in VARIANTS:
        out["versions"][key] = {
            "status": status([r[key] for r in rows]),
            "success": {
                m: {mode: sum(r[key][m][mode] is not None for r in rows) for mode in MODES}
                for m in METHODS
            },
        }
        for mode in MODES:
            if key == "original":
                values = [
                    [difference(rows[i][key][m][mode], truth[i], PARTS) for m in METHODS]
                    for i in valid
                ]
                out["segments"][mode] = comparison(values, PARTS)
            else:
                values = [
                    [
                        difference(rows[i][key][m][mode], rows[i]["original"][m][mode], CIRC)
                        for m in METHODS
                    ]
                    for i in valid
                ]
                out["differences"].setdefault(key, {})[mode] = comparison(values, CIRC)
    return out


def evaluate_comfi(root, pool, limit):
    plan = manifest()
    prepare(root, plan)
    cases = list(plan["cases"].items())[:limit]

    def jobs():
        for person, row in cases:
            frames = tuple(decode_frame(root / person / k, row[k]["frame"]) for k in VIEWS)
            yield frames, *inputs(root, person)

    rows = list(tqdm(pool.imap(real_pair, jobs()), total=len(cases), desc="COMFI", mininterval=30))
    # Open Vicon only after all models have been fitted.
    prepare(root, plan, references=True)
    truth = [
        dict(zip(PARTS, references(root / person)[0][0][: len(PARTS)], strict=True))
        for person, _ in cases
    ]
    return summarize_comfi(rows, truth)


def evaluate_nomo(directory, pool, limit):
    get_files(directory, False, labels_only=True)
    root = directory / "rgb"
    groups = cohorts(directory, files(root), limit)
    jobs, labels = [], []
    for group, variants in groups.items():
        for sample in variants["silh"]:
            jobs.append((len(jobs), root, sample.subject, sample.height))
            labels.append((group, sample.target))
    rows = list(tqdm(pool.imap(render_pair, jobs), total=len(jobs), desc="NOMO", mininterval=45))
    return summarize_nomo(rows, labels)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--data", type=Path, default=DATA)
    p.add_argument("--limit", type=int)
    p.add_argument("--workers", type=int, default=2)
    args = p.parse_args()
    if args.workers < 1 or (args.limit is not None and args.limit < 1):
        p.error("--workers 和 --limit 必須為正數")
    digest = hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest()
    with threadpool_limits(limits=1, user_api="blas"), Pool(args.workers) as pool:
        comfi = evaluate_comfi(args.data / "comfi", pool, args.limit)
        print("COMFI", comfi["common"], comfi["segments"]["height_weight"], flush=True)
        for k in VARIANTS[1:]:
            print(k, comfi["differences"][k]["height_weight"]["mean_cm"], flush=True)
        nomo = evaluate_nomo(args.data / "nomo", pool, args.limit)
        print("NOMO", nomo["common"], nomo["combined"], flush=True)
    if digest != hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest():
        raise RuntimeError("研究執行期間校正權重有更動。")
    out = {
        "protocol": PROTOCOL,
        "model_sha256": digest,
        "sources": [DOI, SOURCE],
        "manifest_sha256": MANIFEST_SHA256,
        "normalized_height_cm": HEIGHT,
        "matting": MATTING,
        "settings": SETTINGS,
        "seed": SEED,
        "encoders": {k: ENCODE[k] for k in VARIANTS if k in ENCODE},
        "comfi": comfi,
        "nomo": nomo,
    }
    root = output_dir("evaluation") / "photo"
    root.mkdir(exist_ok=True)
    dest = root / ("landscape_smoke.json" if args.limit else "landscape.json")
    with TemporaryDirectory(dir=root) as tmp:
        stage = Path(tmp) / dest.name
        stage.write_text(
            json.dumps(out, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8"
        )
        stage.replace(dest)
    print(dest)


if __name__ == "__main__":
    main()
