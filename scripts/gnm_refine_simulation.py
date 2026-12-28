"""以新的 GNM 模擬雙照，檢查側面細修的全身頂點與關節誤差。"""

import argparse
import hashlib
from multiprocessing import Pool

import numpy as np
from threadpoolctl import threadpool_limits
from tqdm import tqdm

from gnm_benchmark import MODES
from gnm_envelope_eval import difference, write
from gnm_model import body
from gnm_observations import observe
from gnm_pipeline import reconstruct
from gnm_predict import MODEL_PATH
from gnm_refine import VERSION, refine
from gnm_simulation import synthetic_case

SEED = 7674031
COUNT = 128
SCENES = ("guided", "near")
FIELDS = ("all_skin", "torso", "arms", "legs", "joints")


def distances(estimate, vertices, joints):
    b = body()
    trunk = np.isin(b.parts, [b.jid[key] for key in ("hips", "spine_1", "spine_2", "spine_3")])

    def limbs(keys):
        return np.isin(b.parts, [b.jid[side + "_" + k] for k in keys for side in ("left", "right")])

    regions = (b.skin, trunk, limbs(("arm", "elbow", "hand")), limbs(("leg", "knee", "foot")))
    dist = np.linalg.norm(estimate.vertices - vertices, axis=1)
    gaps = [dist[region & b.skin].mean() for region in regions]
    gaps.append(np.linalg.norm(estimate.joints - joints, axis=1).mean())
    return np.asarray(gaps) * 1000


def simulate(job):
    seed, scene = job
    views, sizes, proxy, vertices, joints = synthetic_case(seed, scene)
    obs = observe(views[0].profile, views[1].profile)
    results = []
    for w in (None, proxy):
        base = reconstruct(*views, sizes["height"] * 100, w).fit
        alt, summary = refine(obs, base)
        results.append(
            (
                summary["applied"],
                distances(base, vertices, joints),
                distances(alt, vertices, joints),
            )
        )
    return results


def summarize(rows):
    stats = {}
    for i, key in enumerate(MODES):
        applied, base, fine = zip(*(pair[i] for pair in rows), strict=True)
        a, b = np.array(base), np.array(fine)
        stats[key] = {
            "bodies": len(a),
            "applied": sum(applied),
            "calibrated_mm": dict(zip(FIELDS, a.mean(0).tolist(), strict=True)),
            "refined_mm": dict(zip(FIELDS, b.mean(0).tolist(), strict=True)),
            "calibrated_minus_refined": {
                k: difference(v) for k, v in zip(FIELDS, (a - b).T, strict=True)
            },
        }
    return stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    if args.workers < 1 or (args.limit is not None and args.limit < 1):
        parser.error("請使用正整數。")
    n = args.limit or COUNT
    report = {
        "version": VERSION,
        "model_sha256": hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest(),
        "seed": SEED,
        "bodies": n,
        "mass_proxy": "skin volume times 1000 kg/m3",
        "scenes": {},
    }
    body()
    with threadpool_limits(limits=1, user_api="blas"), Pool(args.workers) as pool:
        for scene in SCENES:
            jobs = [(SEED + i, scene) for i in range(n)]
            rows = list(tqdm(pool.imap(simulate, jobs), total=n, desc=scene, mininterval=40))
            result = report["scenes"][scene] = summarize(rows)
            for mode, details in result.items():
                print(
                    scene,
                    mode,
                    details["applied"],
                    details["calibrated_mm"],
                    details["refined_mm"],
                    flush=True,
                )
    write("envelope_simulation", report, smoke=args.limit is not None)
