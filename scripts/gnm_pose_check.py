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


def render_frame(uv, surface, focal_px, frame):
    """Use one focal length and optical centre, including after a turn."""
    width, height = frame
    size = round(float(np.ptp(uv[:, 1])) * focal_px)
    mask = raster(uv, surface, size)
    # raster() adds a 20 px margin and flips +Y up into image coordinates.
    x = round(width / 2 + uv[:, 0].min() * focal_px) - 20
    y = round(height / 2 - uv[:, 1].max() * focal_px) - 20
    image = Image.new("L", frame)
    image.paste(Image.fromarray(mask.astype("uint8") * 255), (x, y))
    return image


def encode(image):
    width, height = image.size
    data = io.BytesIO()
    image.save(data, format="PNG", compress_level=2)
    left, top, right, bottom = image.getbbox()
    margin = min(left / width, top / height, 1 - right / width, 1 - bottom / height)
    return {"image": base64.b64encode(data.getvalue()).decode("ascii"), "margin": margin}


def photo(uv, surface, focal_px, frame):
    return encode(render_frame(uv, surface, focal_px, frame))


def edge_cases(seed, rng, frames):
    """Keep the pose and scale fixed while changing the horizontal field of view."""
    for name, frame in frames:
        for width in (480, 360, 310):
            for position, shift in (
                ("left", rng.uniform(-0.25, -0.16)),
                ("centre", rng.uniform(-0.035, 0.035)),
                ("right", rng.uniform(0.16, 0.25)),
            ):
                left = round(frame.width / 2 - width * (0.5 + shift))
                yield {
                    "seed": seed,
                    "view": "front",
                    "case": f"{name}_{width}_{position}",
                    "crop": False,
                    **encode(frame.crop((left, 0, left + width, frame.height))),
                }


def cases(seed, lens=None, *, edges=False):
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
    if edges:
        raised = render(rng.uniform(65, 83), leg, front)
        views = [("normal", base), ("raised", raised)]
        frames = (
            (name, render_frame(uv, b.surface, focal, (1024, FRAME[1]))) for name, uv in views
        )
        yield from edge_cases(seed, rng, frames)
        return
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


def edge_summary(rows):
    """Match screen directions in the mirrored selfie preview to the original crop."""
    offset = [r for r in rows if not r["case"].endswith("_centre")]
    centred = [r for r in rows if r["case"].endswith("_centre")]
    raised = [r for r in centred if r["case"].startswith("raised_")]
    normal = [r for r in centred if r["case"].startswith("normal_")]
    # A subject on the left of the raw frame is on screen-right after mirroring.
    return {
        "offset": len(offset),
        "towards_centre": sum(
            r["cue"] == ("moveLeft" if r["case"].endswith("_left") else "moveRight") for r in offset
        ),
        "centred_raised": len(raised),
        "lower_arms": sum(r["cue"] == "raised" for r in raised),
        "centred_normal": len(normal),
        "suggest_more_space": sum(r["cue"] == "sideRoom" for r in normal),
        "space_cue_before_edge": sum(r["cue"] == "sideRoom" and r["margin"] > 0 for r in normal),
        "touches_edge": sum(r["margin"] <= 0 for r in rows),
        "clear_at_edge": sum(not r["cue"] and r["margin"] <= 0 for r in rows),
    }


def evaluate(site, count, first, lens=None, *, edges=False):
    records = []
    with serve(site) as url:
        for batch in batched(range(first, first + count), 8 if lens else 32):
            samples = [row for seed in batch for row in cases(seed, lens, edges=edges)]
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
        "capture": edge_summary(records) if edges else capture_summary(records),
        "summary": summarize(records),
        "rows": records,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=16, help="number of synthetic subjects")
    parser.add_argument("--seed", type=int, default=SEED, help="first subject seed")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--lens", choices=LENSES, help="固定視角並啟用連拍的中央取景")
    mode.add_argument("--edges", action="store_true", help="檢查窄畫面、舉手和左右偏移的提示")
    args = parser.parse_args()
    if args.count <= 0 or args.seed < 0:
        parser.error("--count 須為正整數，--seed 須非負。")
    site = output_dir("samples") / "pages"
    if not (site / "assets.mjs").is_file():
        parser.error("請先執行 .venv/bin/python scripts/gnm_pages.py")
    with threadpool_limits(limits=1, user_api="blas"):
        report = evaluate(site, args.count, args.seed, args.lens, edges=args.edges)
    print("Framing cues" if args.edges else "Guided pairs", report["capture"])
    for name, values in report["summary"].items():
        print(f"{name}: {values['clear']}/{values['total']} clear", values["cues"])
    parent = output_dir("evaluation") / "pose"
    parent.mkdir(exist_ok=True)
    path = parent / f"capture_{datetime.now():%Y%m%d_%H%M%S_%f}.json"
    path.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(path)


if __name__ == "__main__":
    main()
