"""在 Chromium 模擬固定鏡頭，檢查即時站姿提示的漏報與誤報。"""

import argparse
import base64
import io
import json
import subprocess
from collections import Counter
from datetime import datetime
from itertools import batched

import numpy as np
from PIL import Image
from threadpoolctl import threadpool_limits

from gnm_browser_check import serve
from gnm_model import body
from gnm_paths import ROOT, output_dir
from gnm_simulation import pose, project, raster

SEED = 107216
FRAME = 480, 640
# (camera pixels, angular field of view along the longer axis in degrees).
# These are representative pinhole cameras, not a particular phone model.
LENSES = {
    "portrait": ((1080, 1920), 70),
    "standard": ((960, 1280), 65),
    "landscape": ((1920, 1080), 70),
}


def photo(uv, surface, focal_px, frame):
    """Use one focal length and optical centre, including after a turn."""
    width, height = frame
    size = round(float(np.ptp(uv[:, 1])) * focal_px)
    mask = raster(uv, surface, size)
    # raster() adds a 20 px margin and flips +Y up into image coordinates.
    x = round(width / 2 + uv[:, 0].min() * focal_px) - 20
    y = round(height / 2 - uv[:, 1].max() * focal_px) - 20
    image = Image.new("L", frame)
    image.paste(Image.fromarray(mask.astype("uint8") * 255), (x, y))
    data = io.BytesIO()
    image.save(data, format="PNG", compress_level=2)
    left, top, right, bottom = image.getbbox()
    margin = min(left / width, top / height, 1 - right / width, 1 - bottom / height)
    return {"image": base64.b64encode(data.getvalue()).decode("ascii"), "margin": margin}


def cases(seed, lens=None):
    """One subject, one level camera. Full-body masks contain no skin detail."""
    b = body()
    rng = np.random.default_rng(seed)
    params = np.clip(rng.normal(size=b.n) * 0.77, -2.3, 2.3)
    params[0] *= 1.12
    params[b.n_skel] *= 1.4
    distance = rng.uniform(3, 4)
    arm, leg = rng.uniform(25, 35), rng.uniform(4, 7)
    side_arm, side_leg = rng.uniform(3, 8), rng.uniform(0, 3)
    front, side = rng.uniform(-3, 3), rng.uniform(87, 93)
    sign = 1 if seed % 2 else -1
    shapes = {}

    def render(a, l, azimuth, step=0):
        if (a, l) not in shapes:
            shapes[a, l] = pose(b, params, a, l)
        return project(shapes[a, l], distance + step, sign * azimuth, 0.5)

    base = render(arm, leg, front)
    if lens:
        frame, angle = LENSES[lens]
        focal = max(frame) / (2 * np.tan(np.radians(angle / 2)))
    else:
        frame = FRAME
        focal = float(FRAME[1] * rng.uniform(0.75, 0.82) / np.ptp(base[:, 1]))
    for view, name, projection in (
        ("front", "guided", base),
        ("side", "guided", render(side_arm, side_leg, side)),
        ("front", "arms_close", render(4, leg, front)),
        ("front", "arms_high", render(68, leg, front)),
        ("front", "legs_parallel", render(arm, 0.1, front)),
        ("front", "feet_close", render(arm, -3.5, front)),
        ("front", "feet_wide", render(arm, 13, front)),
        ("front", "yaw_15", render(arm, leg, 15)),
        ("front", "yaw_35", render(arm, leg, 35)),
        ("side", "yaw_15", render(side_arm, side_leg, 75)),
        ("side", "yaw_35", render(side_arm, side_leg, 55)),
        ("side", "step_back", render(side_arm, side_leg, side, 0.8)),
    ):
        yield {
            "seed": seed,
            "view": view,
            "case": name,
            "crop": bool(lens),
            **photo(projection, b.surface, focal, frame),
        }


def summarize(rows):
    summary = {}
    for view, name in sorted({(r["view"], r["case"]) for r in rows}):
        group = [r for r in rows if r["view"] == view and r["case"] == name]
        counts = Counter(r["cue"] or "clear" for r in group)
        summary[view + "/" + name] = {
            "clear": counts.get("clear", 0),
            "total": len(group),
            "cues": dict(counts),
        }
    return summary


def capture_summary(rows):
    guided = [r for r in rows if r["case"] == "guided"]
    pairs = {r["seed"] for r in guided}
    clear = pairs - {r["seed"] for r in guided if r["cue"]}
    accepted = [r for r in guided if r["seed"] in clear]
    return {
        "pairs": len(pairs),
        "clear_pairs": len(clear),
        "cropped_pairs": sum(r["view"] == "front" and r["zoom"] > 1 for r in accepted),
        "min_margin": min((r["margin"] for r in accepted), default=None),
        "touches_edge": sum(r["margin"] <= 0 for r in accepted),
    }


def evaluate(site, count, first, lens=None):
    records = []
    with serve(site) as url:
        for batch in batched(range(first, first + count), 8 if lens else 32):
            samples = [row for seed in batch for row in cases(seed, lens)]
            result = subprocess.run(
                ["node", ROOT / "tests" / "pages_posture.mjs", url],
                input=json.dumps(samples),
                text=True,
                stdout=subprocess.PIPE,
                check=True,
            )
            values = json.loads(result.stdout)
            for source, record in zip(samples, values["rows"], strict=True):
                if not all(record[k] == source[k] for k in ("seed", "view", "case")):
                    raise ValueError("瀏覽器姿勢測試順序不符")
                # The renderer knows the exact extent, independently of
                # the pose network used by the camera to choose the crop.
                record["margin"] = 0.5 + (source["margin"] - 0.5) * record["zoom"]
                records.append(record)
            print(f"{len(records)} synthetic frames checked", flush=True)
    return {
        "browser": values["browser"],
        "lens": lens,
        "camera": LENSES.get(lens),
        "capture": capture_summary(records),
        "summary": summarize(records),
        "rows": records,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=16, help="number of synthetic subjects")
    parser.add_argument("--seed", type=int, default=SEED, help="first subject seed")
    parser.add_argument("--lens", choices=LENSES, help="固定視角並啟用連拍的中央取景")
    args = parser.parse_args()
    if args.count <= 0 or args.seed < 0:
        parser.error("--count 須為正整數，--seed 須非負。")
    site = output_dir("samples") / "pages"
    if not (site / "assets.mjs").is_file():
        parser.error("請先執行 .venv/bin/python scripts/gnm_pages.py")
    with threadpool_limits(limits=1, user_api="blas"):
        report = evaluate(site, args.count, args.seed, args.lens)
    print("Guided pairs", report["capture"])
    for name, values in report["summary"].items():
        print(f"{name}: {values['clear']}/{values['total']} clear", values["cues"])
    parent = output_dir("evaluation") / "pose"
    parent.mkdir(exist_ok=True)
    path = parent / f"capture_{datetime.now():%Y%m%d_%H%M%S_%f}.json"
    path.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(path)


if __name__ == "__main__":
    main()
