"""從實際掃描的閉合截面估計軀幹外廓誤差，僅保留統計量。"""

import argparse
import hashlib
import json
from multiprocessing import Pool
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

import gnm_envelope as env
import gnm_nomo as nomo
import gnm_nomo_scans as raw
import gnm_refine as refine
import gnm_texel as texel
from gnm_benchmark import _interval
from gnm_datasets import DATA
from gnm_model import body
from gnm_observations import observe
from gnm_paths import output_dir
from gnm_photos import read_view
from gnm_pipeline import reconstruct
from gnm_predict import MODEL_PATH
from gnm_texel_sections import portal_scan

METHODS = ("template", "geometry", "calibrated", "refined")
SEED = 882105
COUNT = 256


def model_group(front, side, height):
    """Only binary foreground and stature. Return no mesh from this function."""
    b = body()
    warped = raw.template(height)[0]
    geometry = reconstruct(front, side, height, geometry_only=True).fit
    base = reconstruct(front, side, height).fit
    fine, review = refine.refine(observe(front.profile, side.profile), base)
    if base is fine and review["applied"]:
        raise ValueError("細修狀態不符。")
    estimated = []
    for v in (warped, geometry.vertices, base.vertices, fine.vertices):
        estimated.append(env.sections(v, b.surface, height / 100))
    return np.stack(estimated), review


def evaluate(v, f, height, *, align=False):
    axes = env.facing(v, f, align=align)
    if axes is None:
        return None
    return env.sections(v, f, height, reference=True, axes=axes)


def compare(output, ref):
    estimated, review = output
    record = {"applied": review["applied"], "max_change_mm": review.get("max_size_change_mm", 0.0)}
    if ref is None:
        return record
    complete = np.isfinite(ref).all(1)
    mask = complete & np.isfinite(estimated).all((0, 2))
    record.update(closed=complete, common=mask)
    if env.eligible(mask):
        record["scores"] = np.array([env.score(ref[mask], model[mask]) for model in estimated])
    return record


def raw_case(job):
    path, group, key, height = job
    mesh = raw.surface(raw.meshes(path, group).read(key))
    try:
        views = raw.silhouettes(mesh)
        output = model_group(*views, height)
    except ValueError:
        return None
    ref = evaluate(mesh.vertices, mesh.faces, height / 100)
    return compare(output, ref)


def registered_case(job):
    from gnm_photos import from_mask
    from gnm_simulation import project, raster

    path, key, height = job
    v, f = nomo.load_mesh(nomo.archive(path).read(key))
    try:
        views = [
            from_mask(raster(project(v, 3.5, angle, 0.5), f, 800), "registered_scan")
            for angle in (0, 90)
        ]
        out = model_group(*views, height)
    except ValueError:
        return None
    return compare(out, evaluate(v, f, height / 100))


def texel_cases(path, limit):
    payload = texel.selected_files(path, scan_reference=True)
    paired = list(texel.paired_frames(payload))
    if limit:
        paired = paired[: 2 * limit]
    values = []
    names = []
    for target, a, b in tqdm(paired, desc="Texel", mininterval=20):
        try:
            res = model_group(read_view(a), read_view(b), target.height)
        except ValueError:
            res = None
        values.append(res)
        names.append(target.subject)
    refs = {}
    for name in dict.fromkeys(names):
        mesh = portal_scan(payload, name)
        refs[name] = evaluate(mesh.vertices, mesh.faces, np.ptp(mesh.vertices[:, 1]), align=True)
    return names, [
        compare(x, refs[name]) if x is not None else None
        for name, x in zip(names, values, strict=True)
    ]


def enrollment(root):
    """Disjoint registrations from the 96 development cases and earlier camera studies."""
    import gnm_perspective_eval as lens
    from gnm_rendered import files

    records = nomo.entries(root, None)
    exclude = {k for k, _ in files(root / "rgb")}
    keys = sorted(r[1] for r in records)
    order = np.random.default_rng(lens.DEV_SEED).permutation(len(keys))
    skip = {keys[i] for i in order[: lens.SKIP]}
    skip.update(row[1] for row in lens.camera.selection(records, exclude, lens.camera.COUNT))
    skip.update(lens.alignment.select_scans(records, exclude, lens.alignment.COUNT))
    skip.update(row[1] for row in lens.select(records, exclude, lens.COUNT))
    rng = np.random.default_rng(SEED)
    chosen = []
    for label in nomo.MEASURES:
        candidates = [
            (root / nomo.FITS, key, h)
            for g, key, h, _ in records
            if g == label and key not in skip and Path(key).stem not in exclude and np.isfinite(h)
        ]
        idx = rng.choice(len(candidates), COUNT, replace=False)
        chosen.append([candidates[i] for i in idx])
    return [x for pair in zip(*chosen, strict=True) for x in pair]


def difference(values):
    return {
        "mean_mm": float(np.mean(values)),
        "ci95_mm": _interval(values),
        "improved": int((values > 1e-8).sum()),
        "worse": int((values < -1e-8).sum()),
    }


def summarize(people, results):
    """Same heights across four methods. Average within a scan, within a person, then across people."""
    rows = [(k, item) for k, item in zip(people, results, strict=True) if item is not None]
    oriented = [(k, item) for k, item in rows if "closed" in item]
    valid = [(k, item) for k, item in oriented if "scores" in item]
    if not valid:
        raise ValueError("沒有可用的同高度截面。")
    ids = list(dict.fromkeys(k for k, _ in valid))
    scores = np.stack([np.mean([r["scores"] for i, r in valid if i == k], axis=0) for k in ids])
    gains = scores[:, 2] - scores[:, 3]
    return {
        "pairs": len(people),
        "people": len(set(people)),
        "built": len(rows),
        "oriented": len(oriented),
        "closed_by_level": np.sum([r["closed"] for _, r in oriented], axis=0).tolist(),
        "used_by_level": np.sum([r["common"] for _, r in valid], axis=0).tolist(),
        "scored_pairs": len(valid),
        "scored_people": len(ids),
        "applied_pairs": sum(r["applied"] for _, r in valid),
        "applied_people": len({k for k, r in valid if r["applied"]}),
        "max_size_change_mm": max(r["max_change_mm"] for _, r in rows),
        "mae_mm": {
            method: dict(zip(env.METRICS, values.tolist(), strict=True))
            for method, values in zip(METHODS, scores.mean(0), strict=True)
        },
        "calibrated_minus_refined": {
            k: difference(vals) for k, vals in zip(env.METRICS, gains.T, strict=True)
        },
    }


def run(mode, workers, limit=None):
    with threadpool_limits(limits=1, user_api="blas"):
        if mode == "texel":
            digest = texel.SHA256
            path = texel.get_archive(DATA / "texel", False)
            people, rows = texel_cases(path, limit)
        else:
            if mode == "raw":
                digest = raw.SHA256
                path = raw.get_archive(DATA / "nomo400", False)
                jobs = [
                    (path, g, k, h)
                    for g in raw.SIZES
                    for k, h, _, _ in list(raw.samples(path, g))[:limit]
                ]
                worker = raw_case
            elif mode == "registered":
                digest = nomo.FILES[nomo.FITS][1]
                nomo.get_files(DATA / "nomo", False)
                jobs = enrollment(DATA / "nomo")
                if limit:
                    jobs = jobs[: 2 * limit]
                worker = registered_case
            else:
                raise ValueError("未知的掃描來源。")
            body()
            with Pool(workers) as pool:
                rows = list(
                    tqdm(pool.imap(worker, jobs), total=len(jobs), desc=mode, mininterval=30)
                )
            people = list(range(len(rows)))
    return {
        "source": mode,
        "version": refine.VERSION,
        "sha256": digest,
        "model_sha256": hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest(),
        "height": "relative m12" if mode == "texel" else "TC2 Head_Top_Height",
        "weight": None,
        "directions": len(env.ANGLES),
        "ratios": env.RATIOS.tolist(),
        "sample_seed": SEED if mode == "registered" else None,
        **summarize(people, rows),
    }


def write(study, report, *, smoke):
    folder = output_dir("evaluation") / "photo"
    folder.mkdir(exist_ok=True)
    filename = study + ("_smoke" if smoke else "") + ".json"
    with TemporaryDirectory(dir=folder) as tmp:
        draft = Path(tmp) / filename
        draft.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
        draft.replace(folder / filename)
    print(folder / filename, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("raw", "registered", "texel"))
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    if args.workers < 1 or (args.limit is not None and args.limit < 1):
        parser.error("請使用正整數。")
    result = run(args.mode, args.workers, args.limit)
    print(result["scored_people"], result["applied_people"], result["mae_mm"], flush=True)
    write("envelope_" + args.mode, result, smoke=args.limit is not None)
