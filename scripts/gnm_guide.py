"""相機、體重和真人重拍實驗的離線指南。示意圖使用 GNM，重拍案例為 BodyM。"""

import base64
import hashlib
import io
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from jinja2 import Environment, FileSystemLoader, StrictUndefined
from PIL import Image
from threadpoolctl import threadpool_limits

from gnm_alignment_eval import ANGLES
from gnm_alignment_eval import COUNT as ALIGNMENT_COUNT
from gnm_alignment_eval import SEED as ALIGNMENT_SEED
from gnm_camera_eval import COUNT, DEFAULT, DOI, PIXELS, SEED, screen, settings
from gnm_capture_check import MIN_EXCESS
from gnm_datasets import CIRC
from gnm_example import PUBLIC_FILES
from gnm_model import body
from gnm_nomo import MEASURES
from gnm_paths import output_dir
from gnm_predict import MODEL_PATH
from gnm_retake_case import PAIRS
from gnm_retake_eval import CHANGES, MODES
from gnm_simulation import pose, raster
from gnm_weight_check import REVIEW_CM
from gnm_weight_eval import MAGNITUDES

WEB = Path(__file__).resolve().parent / "web"
SPLITS = {"testB": (400, 1160), "testA": (87, 1684)}
STUDIES = (
    "camera",
    "retake_case",
    "alignment",
    *(prefix + key for prefix in ("weight_offsets_", "retake_", "quality_") for key in SPLITS),
)
RETAKE_COUNTS = {"testA": (86, 506), "testB": (389, 489)}


def check_retake(data, split):
    """Check disjoint masks, paired coverage and both directions of the crossover."""
    people, source_pairs = SPLITS[split]
    matched, trials = RETAKE_COUNTS[split]
    if (
        data["split"] != split
        or data["source_people"] != people
        or data["source_pairs"] != source_pairs
        or data["matched_people"] != matched
        or data["matched_trials"] != trials
        or data["trials"] != trials
        or data["complete_trials"] != trials
        or data["failures"]
        or not data["subject_weighted"]
        or sum(data["skipped"].values()) + 2 * trials != source_pairs
    ):
        raise ValueError("重拍實驗的配對數不符。")

    def close(a, b):
        return math.isclose(a, b, abs_tol=1e-8)

    def mean(sites):
        return np.mean([sites[k] for k in CIRC])

    for mode in MODES:
        groups = data[mode]
        all_pairs = groups["all"]
        if (
            all_pairs["people"] != matched
            or all_pairs["starts"] != trials * 2
            or groups["no_warning"]["starts"] + groups["any_warning"]["starts"] != trials * 2
            or not close(all_pairs["both"]["reduction_cm"], 0)
            or not close(all_pairs["front"]["mae_cm"], all_pairs["side"]["mae_cm"])
        ):
            raise ValueError("重拍實驗的兩個起始方向不對稱。")
        for group in groups.values():
            if (
                not 10 <= group["people"] <= matched
                or not group["people"] <= group["starts"] <= trials * 2
                or not close(group["baseline_mae_cm"], mean(group["baseline_by_site_cm"]))
                or not close(
                    group["side_minus_front_change_cm"],
                    group["side"]["mean_change_cm"] - group["front"]["mean_change_cm"],
                )
            ):
                raise ValueError("重拍實驗的起始組或正側面對照不符。")
            for view in CHANGES:
                row = group[view]
                if (
                    not close(row["mae_cm"], mean(row["mae_by_site_cm"]))
                    or not close(row["mean_change_cm"], mean(row["change_by_site_cm"]))
                    or not close(row["reduction_cm"], group["baseline_mae_cm"] - row["mae_cm"])
                    or not 0 <= row["people_improved_pct"] <= 100
                ):
                    raise ValueError("重拍實驗的三圍輸出與誤差不符。")


def check_selection(runs, split, weights, retakes):
    """Reconcile the new comparison with both independently-run mesh studies."""
    people, pairs = SPLITS[split]
    matched, trials = RETAKE_COUNTS[split]
    if (
        runs["split"] != split
        or runs["pairs"] != pairs
        or runs["people"] != people
        or runs["review_threshold_cm"] != REVIEW_CM
        or runs["skipped"] != retakes["skipped"]
        or not 0 <= runs["alignment"]["advised_pairs"] <= pairs
    ):
        raise ValueError("複核提醒的樣本或規則不同。")
    offset = next(x for x in weights["offsets"] if x["absolute_kg"] == 8)
    expected = {
        "height": weights["blank"],
        "recorded": weights["recorded"],
        "minus_8kg": offset["under"],
        "plus_8kg": offset["over"],
    }
    for key in (*expected, "lb_as_kg"):
        row = runs["inputs"][key]
        if (
            row["eligible"] + sum(row["excluded"].values()) != pairs
            or row["eligible"] != row["all"]["pairs"]
            or (key != "height" and not 0 <= row["review_pairs"] <= row["eligible"])
            or (key != "height" and not 0 <= row["review_rate"]["pct"] <= 100)
        ):
            raise ValueError("體重複核的分母或比例不符。")
        if key in expected and (
            row["eligible"] != pairs
            or not math.isclose(row["all"]["mae_cm"], expected[key]["macro_mae_cm"], abs_tol=1e-6)
        ):
            raise ValueError("體重複核與原體重實驗的網格結果不同。")
    for mode, field in (("height", "height"), ("recorded", "height_weight")):
        raw = retakes[field]["all"]
        for name in CHANGES:
            item = runs["selection"][name][mode]
            target = (raw["baseline_mae_cm"] + raw[name]["mae_cm"]) / 2
            if (
                item["people"] != matched
                or item["scored"] != item["trials"]
                or item["scored"] != trials * (1 if name == "both" else 2)
                or not math.isclose(target, item["random_mae_cm"], abs_tol=1e-6)
                or not math.isclose(
                    target, (item["first_mae_cm"] + item["second_mae_cm"]) / 2, abs_tol=1e-6
                )
            ):
                raise ValueError("選照實驗的配對或隨機基準不符。")
            for method in ("disagreement", "pose_or_shape"):
                strategy = item[method]
                if (
                    not 0 <= strategy["decided"] <= item["scored"]
                    or not math.isclose(
                        target, strategy["mae_cm"] + strategy["reduction_cm"], abs_tol=1e-6
                    )
                    or not 0
                    <= strategy["people_better_pct"] + strategy["people_worse_pct"]
                    <= 100.00001
                ):
                    raise ValueError("選照後的誤差與減少量不一致。")


def check_extra(case, alignment):
    images = {name: digest for name, digest in PUBLIC_FILES.items() if name.endswith(".png")}
    if case["images_sha256"] != images or case["height_cm"] != 174 or case["weight_kg"] != 56.7:
        raise ValueError("重拍案例與指定的 BodyM 兩組剪影不同。")
    for mode in ("height", "recorded"):
        for k in PAIRS:
            fit = case["modes"][mode][k]
            target = np.mean([abs(fit["cm"][m] - case["target_cm"][m]) for m in CIRC])
            if not math.isclose(target, fit["mae_cm"]) or not np.isfinite(fit["score"]):
                raise ValueError("重拍案例的網格尺寸或指標不符。")
            with Image.open(io.BytesIO(base64.b64decode(fit["overlay"], validate=True))) as png:
                if png.size != (720, 640) or png.format != "PNG":
                    raise ValueError("重拍案例的疊圖規格不符。")
                png.verify()
    if (
        alignment["min_excess"] != MIN_EXCESS
        or alignment["seed"] != ALIGNMENT_SEED
        or alignment["source"] != DOI
    ):
        raise ValueError("站姿提示實驗的來源或規則不同。")
    for source in ("nomo", "gnm"):
        data = alignment[source]
        if data["bodies"] != ALIGNMENT_COUNT * 2:
            raise ValueError("站姿提示實驗的樣本數不符。")
        for degree in ANGLES:
            row = data["angles"][str(degree)]
            if (
                row["pairs"] != data["bodies"] * (2 if degree else 1)
                or not 0 <= row["alert_pct"] <= 100
                or not 0 <= row["torso_alert_pct"] <= 100
            ):
                raise ValueError("站姿提示的角度統計不符。")


def read_studies(folder, digest):
    def read(name):
        data = json.loads((folder / (name + ".json")).read_bytes())
        if data.get("model_sha256") != digest:
            raise ValueError("校正權重與實驗不同，請在同一版本下評估。")
        return data

    camera = read("camera")
    if (
        camera["source"] != DOI
        or camera["people"] != 2 * COUNT
        or camera["seed"] != SEED
        or camera["pixels"] != PIXELS
        or camera["excluded_rendered_ids"] != 320
        or set(camera["cases"]) != dict(settings()).keys()
    ):
        raise ValueError("相機實驗的樣本或設定不符。")
    for name, variants in settings():
        item = camera["cases"][name]
        attempted = len(variants) * camera["people"]
        if (
            item["views"] != variants
            or item["attempted_pairs"] != attempted
            or item["success"] + sum(item["failures"].values()) != attempted
            or not 0 < item["paired_people"] <= item["success"] / len(variants)
            or not 0 <= item["warned"] <= item["success"]
            or not math.isclose(
                item["macro_change_cm"], np.mean([item["change_cm"][k] for k in CIRC])
            )
        ):
            raise ValueError(f"相機條件 {name} 的配對或統計不符。")
        for group, labels in MEASURES.items():
            row = item["against_labels"][group]
            if (
                row["measures"] != labels
                or not 0 < row["people"] <= COUNT
                or not math.isclose(
                    row["mae_increase_cm"],
                    row["changed_mae_cm"] - row["reference_mae_cm"],
                    abs_tol=1e-9,
                )
            ):
                raise ValueError(f"相機條件 {name} 的掃描標註對照不符。")
    if camera["cases"]["reference"]["macro_change_cm"] != 0:
        raise ValueError("相機基準應與自身相同。")

    weights = {}
    for key, (people, pairs) in SPLITS.items():
        experiment = read(f"weight_offsets_{key}")
        baseline = read(key)
        if (
            experiment["split"] != key
            or baseline["split"] != key
            or not experiment["subject_weighted"]
            or experiment["subjects"] != people
            or experiment["pairs"] != pairs
            or experiment["complete_people"] != people
            or experiment["complete_pairs"] != pairs
            or tuple(v["absolute_kg"] for v in experiment["offsets"]) != MAGNITUDES
        ):
            raise ValueError("體重實驗未包含完整的 BodyM 測試組。")
        for name, mode in (("blank", "height"), ("recorded", "height_weight")):
            target = baseline[mode]["primary"]
            if (
                target["complete_people"] != people
                or target["complete_pairs"] != pairs
                or not math.isclose(
                    experiment[name]["macro_mae_cm"], target["macro_mae_cm"], abs_tol=1e-6
                )
            ):
                raise ValueError("體重實驗與原三圍報告的基準不符。")
        for row in experiment["offsets"]:
            expected = (row["under"]["macro_mae_cm"] + row["over"]["macro_mae_cm"]) / 2
            if not math.isclose(expected, row["both_signs"]["macro_mae_cm"]):
                raise ValueError("體重正負偏移的比較不符。")
            for mode in ("under", "over", "both_signs"):
                m = row[mode]
                if not math.isclose(
                    m["macro_mae_cm"], np.mean([m["mae_cm"][k] for k in CIRC])
                ) or not math.isclose(
                    experiment["blank"]["macro_mae_cm"] - m["macro_mae_cm"],
                    m["reduction_vs_blank_cm"],
                    abs_tol=1e-8,
                ):
                    raise ValueError("體重實驗的三圍統計不符。")
        weights[key] = experiment
    retakes = {k: read("retake_" + k) for k in SPLITS}
    quality = {k: read("quality_" + k) for k in SPLITS}
    for split, trial in retakes.items():
        check_retake(trial, split)
        check_selection(quality[split], split, weights[split], trial)
    case = read("retake_case")
    alignment = json.loads((folder / "alignment.json").read_bytes())
    check_extra(case, alignment)
    return {
        "camera": camera["cases"],
        "weights": weights,
        "retakes": retakes,
        "quality": quality,
        "case": case,
        "alignment": alignment,
    }


def overlap(base, changed):
    """Match the two projected statures, without matching their widths."""
    layers = np.zeros((680, 480), np.uint8)
    for bit, mask in enumerate((base, changed)):
        y, x = np.nonzero(mask)
        left, top = (layers.shape[1] - int(np.ptp(x))) // 2, (layers.shape[0] - int(np.ptp(y))) // 2
        if min(left, top) < 0:
            raise ValueError("示意圖超出範圍。")
        layers[y - y.min() + top, x - x.min() + left] += 1 << bit
    colors = np.array(
        [[0, 0, 0, 0], [226, 137, 63, 255], [10, 176, 151, 255], [38, 70, 84, 255]], dtype=np.uint8
    )
    rgba = Image.fromarray(colors[layers]).resize((360, 510), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    rgba.save(buf, "PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def examples():
    """Illustrations using only the GNM template, never an evaluation subject."""
    b = body()
    poses = {
        k: pose(b, np.zeros(b.n), arm, leg) for k, arm, leg in (("front", 30, 5), ("side", 6, 1))
    }

    def mask(k, cfg):
        uv = screen(poses[k], cfg["distance"], cfg["lens"], cfg[k], cfg["roll"])
        img = raster(uv, b.surface, 640)
        return img[:, ::-1] if k == "side" and cfg["side"] < 0 else img

    normal = {k: mask(k, DEFAULT) for k in poses}
    pictures = []
    groups = {}
    for name, variations in settings():
        # One illustration per condition, using the first sign as labelled.
        images = []
        for k in poses:
            png = overlap(normal[k], mask(k, variations[0]))
            if png not in pictures:
                pictures.append(png)
            images.append(pictures.index(png))
        groups[name] = images
    return {"images": pictures, "indexes": groups}


def render(studies, illustrations):
    env = Environment(loader=FileSystemLoader(WEB), autoescape=True, undefined=StrictUndefined)
    return env.get_template("guide.html").render(
        data={**studies, **illustrations},
        style=(WEB / "static" / "guide.css").read_text(),
        script=(WEB / "static" / "guide.js").read_text(),
    )


def main():
    folder = output_dir("evaluation") / "photo"
    studies = read_studies(folder, hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest())
    with threadpool_limits(limits=1, user_api="blas"):
        page = render(studies, examples())
    with TemporaryDirectory(dir=folder) as tmp:
        dest = folder / "guide.html"
        f = Path(tmp) / dest.name
        f.write_text(page)
        f.replace(dest)
    print(dest)


if __name__ == "__main__":
    main()
