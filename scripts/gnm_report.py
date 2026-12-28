"""從已驗證的彙總 JSON 製作離線報告。不載入照片、個人紀錄或 GNM。"""

import hashlib
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory

from jinja2 import Environment, FileSystemLoader, StrictUndefined

import gnm_nomo_scans as raw_scans
import gnm_photo_value as value
from gnm_boundary_report import check_boundary
from gnm_coverage_report import CHECKS as COVERAGE_STUDIES
from gnm_coverage_report import check_coverage
from gnm_envelope_report import ENVELOPE, check_envelope
from gnm_labels import LABELS
from gnm_landscape_report import check_landscape
from gnm_nhr_eval import SOURCE as NHR_SOURCE
from gnm_paths import output_dir
from gnm_perspective_report import PERSPECTIVE, check_perspective
from gnm_photo_changes_report import check_photo_changes
from gnm_photos import BASELINE, FIXED, MATTING
from gnm_predict import MODEL_PATH
from gnm_side_gaps import MAX_WIDTH, MIN_ROWS
from gnm_texel import MEASURES as TEXEL_LABELS
from gnm_texel import SHA256 as TEXEL_SHA
from gnm_texel import SOURCE as TEXEL_SOURCE
from gnm_texel_repeat import ARCHIVE as REPEAT_ARCHIVE

PAIRS = {"testA": "BodyM Test-A", "testB": "BodyM Test-B", "rgb": "真人彩照"}
MODES = {"height": "僅身高", "height_weight": "身高＋體重"}
GROUPS = {
    "no_warning": "無警告",
    "with_warning": "有警告",
    "bmi_lt18.5": "BMI < 18.5",
    "bmi_18.5_25": "18.5 ≤ BMI < 25",
    "bmi_25_30": "25 ≤ BMI < 30",
    "bmi_ge30": "BMI ≥ 30",
}
SIM = {
    "guided": "依指南拍攝",
    "near": "相機距離 1.85 m",
    "low": "低角度仰拍",
    "arms": "手臂靠近腰部",
}
POSES = {"A": "A 姿勢剪影", "A_grayscale": "A 姿勢灰階投影去背", "cactus-narrow": "抬手剪影"}
RGB = {"clearBG": "清晰背景", "blurryBG": "模糊背景"}
RENDER_INPUTS = {"silh": "原始遮罩", **RGB}
SENSITIVITY = {
    "height_alone": ("身高 ±1 cm，無體重", "height_cm", 1.0, False),
    "height_given_weight": ("身高 ±1 cm，體重固定", "height_cm", 1.0, True),
    "weight_1": ("體重 ±1 kg，身高固定", "weight_kg", 1.0, True),
    "weight_2": ("體重 ±2 kg，身高固定", "weight_kg", 2.0, True),
}
REQUIRED = tuple(
    name + suffix
    for name in (*PAIRS, "sintef", "simulation", "texel", "nomo")
    for suffix in ("", "_geometry")
) + (
    "nomo_mesh",
    "nomo_scans",
    "rendered",
    "rendered_baseline",
    "rendered_dev",
    "rendered_dev_baseline",
    "rendered_tape",
    "rendered_fixed",
    "rendered_dev_fixed",
    "rendered_tape_fixed",
    "resolution",
    "texel_repeat",
    "turn_widths",
    "gap",
    "gap_bodym",
    "texel_sections",
    "sensitivity",
    "capture",
    *COVERAGE_STUDIES,
    "photo_value",
    "nhr",
    "boundary",
    "photo_changes",
    "comfi",
    "landscape",
    "mads",
    *PERSPECTIVE,
    *ENVELOPE,
)


def _check_capture(study):
    """View validation has no access to calibration weights or ground truth."""
    if study.get("protocol") != "BodyM view order and first two captures per repeated subject":
        raise ValueError("配對測試的取樣方法不符。")
    for split, people, pairs, repeats in (("testA", 87, 1684, 87), ("testB", 400, 1160, 389)):
        if study[split]["people"] != people:
            raise ValueError("配對測試的受試者數目不符。")
        for rule, n in (
            ("correct", pairs),
            ("swapped", pairs),
            ("duplicate", pairs * 2),
            ("two_fronts", repeats),
            ("two_sides", repeats),
        ):
            item = study[split]["cases"][rule]
            if item["pairs"] != n or not 0 <= item["rejected"] <= n:
                raise ValueError("配對測試的樣本或攔截數不符。")


def _check_pairs(name, report, size, people, source, modes):
    success = report["success"]
    if (
        report["pairs"] != size
        or report["subjects"] != people
        or not 0 < success <= size
        or sum(report["failures"].values()) != size - success
    ):
        raise ValueError(f"{name} 的樣本數或成功數不符。")
    for mode in modes:
        if report[mode]["image_sources"] != {source: 2 * success}:
            raise ValueError(f"{name} 的剪影或彩照來源不符。")
        primary = report[mode].get("primary")
        if not primary or not (
            0 < primary["complete_people"] <= people
            and primary["complete_people"] <= primary["complete_pairs"] <= success
        ):
            raise ValueError(f"{name} 需要一組完整的三圍評分樣本。")


def _check_rendered_tape(report):
    if report["height"] != "Head_Top_Height" or report["weight"] is not None:
        raise ValueError("配對掃描測試應使用紀錄身高，不加體重。")
    for group, waist in (("female", "natural_waist"), ("male", "waist")):
        section = report[group]
        if section["keys"] != ["chest", waist, "hip"]:
            raise ValueError("配對掃描的腰圍定義不符。")
        complete = set()
        for mode in RENDER_INPUTS:
            item = section[mode]
            source = "mask" if mode == "silh" else "ppmattingv2"
            _check_pairs(f"{group} {mode}", item, 128, 128, source, ("height",))
            primary = item.get("paired_primary")
            if (
                not primary
                or not 0
                < primary["complete_people"]
                == primary["complete_pairs"]
                <= section["paired_success"]
                <= item["success"]
            ):
                raise ValueError("配對掃描測試沒有足夠的共同有效資料。")
            complete.add(primary["complete_people"])
        if len(complete) != 1:
            raise ValueError("配對掃描測試應使用相同的完整樣本。")


def _check_texel_sections(report):
    if (
        report["archive_sha256"] != TEXEL_SHA
        or report["reference"] != "Portal MX scan.ply"
        or report["input"] != "binary foreground from Free Fusion frames"
        or report["height"] != "m12"
        or report["weight"] is not None
        or (report["people"], report["pairs"], report["directions"]) != (10, 20, 12)
        or report["arm_contact_at_70_pct"] != 6
    ):
        raise ValueError("Texel 獨立掃描截面的比較設定不符。")
    for mode in ("calibrated", "geometry"):
        if set(report[mode]) != {"0.5", "0.55", "0.6", "0.65", "0.675"}:
            raise ValueError("Texel 獨立掃描的截面高度不符。")
        for section in report[mode].values():
            for name in ("perimeter_cm", "front_width_cm", "depth_cm", "mean_caliper_error_mm"):
                if section[name]["people"] != 10 or section[name]["pairs"] != 20:
                    raise ValueError("Texel 獨立掃描截面的配對不完整。")


def _check_texel_repeat(report):
    """The normalized, label-free study cannot be mixed with the Portal MX test."""
    if (
        report["source"] != TEXEL_SOURCE
        or report["archive_sha256"] != REPEAT_ARCHIVE["sha256"]
        or report["normalized_height_cm"] != 170
        or report["weight_kg"] is not None
        or report["reference_girths"] is not False
        or report["frames"] != 32940
        or report["repeats"] != 5
        or report["side_search_fractions"] != [0.12, 0.58, 33]
        or report["distinct_masks"] != {"front": 210, "side": 210}
        or set(report["groups"]) != {"tight", "underwear"}
    ):
        raise ValueError("Texel Part 2 的重拍方法、正規化或樣本數不符。")
    for group, n in (("tight", 29), ("underwear", 13)):
        row = report["groups"][group]
        good = row["observed_success"]
        missing = sum(row["observed_failures"].values())
        failed = sum(row["all_failures"].values())
        matched = row["matched"]
        count = matched["both"]["comparisons"]
        if (
            (row["people"], row["observed"], row["fits"]) != (n, n * 5, n * 25)
            or not 0 <= row["observed_warned"] <= good <= n * 5
            or not 0 <= missing <= failed <= n * 25
            or good + missing != n * 5
            or not 0 < count <= row["repeat"]["comparisons"] <= n * 10
            or any(r["comparisons"] != count for r in matched.values())
            or set(matched) != {"front", "side", "both"}
        ):
            raise ValueError("Texel 重拍的原配對與交叉配對樣本數不符。")
        for r in [row["repeat"], *matched.values()]:
            sites = r["by_site_cm"]
            mean = r["mean_absolute_change_cm"]
            if (
                not 0 < r["people"] <= n
                or not r["people"] <= r["comparisons"] <= r["people"] * 10
                or not math.isclose(mean, sum(sites[k] for k in ("chest", "waist", "hip")) / 3)
                or not all(math.isfinite(x) and x >= 0 for x in sites.values())
                or not 0 <= r["change_ci95_cm"][0] <= mean <= r["change_ci95_cm"][1]
                or not 0 <= r["p90_change_cm"] < math.inf
            ):
                raise ValueError("Texel 重拍的部位差異、區間或比較次數不符。")
        delta = (
            matched["side"]["mean_absolute_change_cm"] - matched["front"]["mean_absolute_change_cm"]
        )
        if not math.isclose(row["side_minus_front_cm"], delta) or not (
            row["contrast_ci95_cm"][0] <= delta <= row["contrast_ci95_cm"][1]
        ):
            raise ValueError("Texel 重拍的側面與正面差異不符。")


def _check_resolution(study):
    """Use separate views for development. Aggregate the two remaining sequences equally."""
    if (
        study["source"] != NHR_SOURCE
        or study["fixed"] != FIXED
        or study["adaptive"] != MATTING
        or study["development"] != ["sport_1"]
        or study["evaluation"] != ["sport_2", "sport_3"]
        or set(study["sizes"]) != {"320", "480", "640", "800"}
    ):
        raise ValueError("NHR 縮圖實驗的去背設定或分組不符。")
    for group in study["sizes"].values():
        if set(group) != {"sport_1", "sport_2", "sport_3", "evaluation"}:
            raise ValueError("NHR 縮圖實驗的相機分組不完整。")
        for name, row in group.items():
            n = 112 if name == "evaluation" else 56
            if (
                row["photos"] != n
                or row["fixed"]["border_contact"] != row["adaptive"]["border_contact"]
            ):
                raise ValueError("NHR 實拍與遮罩數不符。")
            for method in ("fixed", "adaptive"):
                values = row[method]
                if (
                    not all(0 <= values[k] <= 1 for k in ("iou", "recall", "p10_iou"))
                    or not 0 <= values["row_width_mae_px"] < math.inf
                    or not 0 <= values["unnoticed_contact"] <= values["border_contact"] <= n
                    or not 0 <= values["rejected"] <= n
                ):
                    raise ValueError("NHR 遮罩統計無效。")
                if name == "evaluation":
                    a, b = (group[key][method] for key in study["evaluation"])
                    if any(
                        not math.isclose((a[k] + b[k]) / 2, values[k], abs_tol=1e-10)
                        for k in ("iou", "recall", "area_bias_pct", "row_width_mae_px")
                    ) or any(
                        a[k] + b[k] != values[k]
                        for k in ("border_contact", "unnoticed_contact", "rejected")
                    ):
                        raise ValueError("NHR 縮圖不應混合開發與評估組。")


def _check_turn_source(report):
    if (
        report["source"] != TEXEL_SOURCE
        or report["archive_sha256"] != {"part1": TEXEL_SHA, "part2": REPEAT_ARCHIVE["sha256"]}
        or report["license"] != "CC BY-NC 4.0"
    ):
        raise ValueError("Texel 影格版本不符。")


def _check_edits(study):
    _check_turn_source(study)
    a, b = study["part1"], study["part2"]
    if (
        a["reference"] != "Portal MX"
        or a["height"] != "m12"
        or b["normalized_height_cm"] != 170
        or b["reference_girths"] is not False
        or study["max_gap_width_fraction"] != MAX_WIDTH
        or study["min_row_fraction"] != MIN_ROWS
        or set(b["groups"]) != {"tight", "underwear"}
    ):
        raise ValueError("Texel 補縫設定或評分標準不符。")
    for group, n in (("portal", 10), ("tight", 29), ("underwear", 13)):
        row = a if group == "portal" else b["groups"][group]
        field = "mae" if group == "portal" else "repeat_change"
        result = row[field]
        size = n * (2 if group == "portal" else 5)
        if (
            (row["people"], row["pairs"]) != (n, size)
            or not 0 <= row["proposals"] <= size
            or not 0 < row["matched_people"] <= n
            or not all(
                row["matched_people"] <= row["matched_pairs"] <= row["success"][k] <= size
                for k in ("original", "edited")
            )
            or not 0 < result["people"] <= row["matched_people"]
            or not 0 <= result["smaller"] + result["larger"] <= result["people"]
            or (field == "repeat_change" and not result["people"] <= row["comparisons"] <= n * 10)
        ):
            raise ValueError("補縫前後的配對樣本不完整。")
        reduction = result["original"]["mean_cm"] - result["edited"]["mean_cm"]
        if not math.isclose(reduction, result["mean_reduction_cm"], abs_tol=1e-9):
            raise ValueError("補縫統計的配對差值不符。")


def _check_bodym_gaps(study):
    if (
        study["protocol"]
        != "BodyM. All side edits accepted. Only proposals with four valid fits. Subject weighted."
        or study["max_gap_width_fraction"] != MAX_WIDTH
        or study["min_row_fraction"] != MIN_ROWS
    ):
        raise ValueError("BodyM 補縫測試方法不符。")
    for split, n, pairs, affected, proposals in (
        ("testA", 87, 1684, 26, 126),
        ("testB", 400, 1160, 191, 263),
    ):
        row = study[split]
        if (
            (row["people"], row["pairs"]) != (n, pairs)
            or (row["affected_people"], row["proposals"]) != (affected, proposals)
            or not 0 < row["matched_people"] <= affected
            or not row["matched_people"] <= row["matched_pairs"] <= proposals
        ):
            raise ValueError("BodyM 補縫篩選範圍不符。")
        for mode in MODES:
            result = row[mode]["mae"]
            change = row[mode]["absolute_change_cm"]
            if (
                result["people"] != row["matched_people"]
                or change["people"] != result["people"]
                or change["pairs"] != row["matched_pairs"]
                or not 0 <= change["mae"] < math.inf
                or not 0 <= change["p50"] <= change["p90"] < math.inf
                or not 0 <= result["smaller"] + result["larger"] <= result["people"]
                or min(result["smaller"], result["larger"]) < 0
                or not math.isclose(
                    result["original"]["mean_cm"] - result["edited"]["mean_cm"],
                    result["mean_reduction_cm"],
                    abs_tol=1e-9,
                )
            ):
                raise ValueError("BodyM 補縫配對結果不符。")
            for key in ("original", "edited"):
                v = result[key]
                if (
                    not row["matched_pairs"] <= row["success"][mode][key] <= proposals
                    or not 0 <= v["mean_cm"] < math.inf
                    or not math.isclose(
                        v["mean_cm"], sum(v["by_site_cm"][k] for k in ("chest", "waist", "hip")) / 3
                    )
                ):
                    raise ValueError("BodyM 補縫成功數或三圍平均不符。")


def _check_span_metrics(row, methods):
    """Paired averages must have the same units, denominators and sign convention."""
    for key in methods:
        v = row[key]
        for dim in ("front_width", "side_depth"):
            mae, bias = v[dim]["mae_mm"], v[dim]["bias_mm"]
            if not abs(bias) <= mae + 1e-8 < math.inf or mae < 0:
                raise ValueError("軀幹寬度或側深的差異統計無效。")
        avg = (v["front_width"]["mae_mm"] + v["side_depth"]["mae_mm"]) / 2
        if not math.isclose(v["mean_mae_mm"], avg, abs_tol=1e-8):
            raise ValueError("獨立轉身截面的平均值不符。")


def _check_paired_deltas(row, n):
    for old, new in (
        ("template", "calibrated"),
        ("geometry", "calibrated"),
        ("calibrated", "edits"),
    ):
        delta = row[old]["mean_mae_mm"] - row[new]["mean_mae_mm"]
        comparison = row[old + "_minus_" + new]
        lo, hi = comparison["ci95_mm"]
        if (
            not math.isclose(delta, comparison["mae_reduction_mm"], abs_tol=1e-8)
            or not -math.inf < lo <= hi < math.inf
            or min(comparison["smaller"], comparison["larger"]) < 0
            or comparison["smaller"] + comparison["larger"] > n
        ):
            raise ValueError("獨立轉身前後差值不符。")


def _check_separated(group, ratios, people, trials=5):
    methods = (
        ("sensor_minus_scan",) if trials == 1 else ("template", "geometry", "calibrated", "edits")
    )
    combined = group["all"]
    levels = group["by_height"]
    if (
        set(levels) != {str(r) for r in ratios}
        or combined["sections"] != sum(v["turns"] for v in levels.values())
        or not 0 < combined["turns"] <= combined["sections"] <= len(ratios) * combined["turns"]
        or not 0 < combined["people"] <= people
    ):
        raise ValueError("分離雙臂的截面分母或高度不符。")
    for v in [combined, *levels.values()]:
        if not (
            0 <= v["people"] <= combined["people"]
            and v["people"] <= v["turns"] <= min(v["people"] * trials, combined["turns"])
        ):
            raise ValueError("分離雙臂的受試者或次數不符。")
        if v["people"]:
            _check_span_metrics(v, methods)
        elif any(m in v for m in methods):
            raise ValueError("沒有可用觀測，不應列出差值。")
    if trials > 1:
        _check_paired_deltas(combined, combined["people"])


def _check_turn_widths(study):
    _check_turn_source(study)
    if (
        study["ratios"] != [0.5, 0.55, 0.6, 0.65, 0.675]
        or study["normalized_height_mm"] != 1700
        or study["band_half_height_mm"] != 9
        or study["reference_views"] != 65
        or study["part1"]["people"] != 10
        or set(study["part2"]) != {"tight", "underwear"}
        or set(study["part2_separated"]) != set(study["part2"])
        or study["separated_rule"]
        != {"front_runs": 3, "widest": "middle", "min_clear_frames": 2, "min_other_turns": 2}
    ):
        raise ValueError("獨立轉身比較的正規化或取樣設定不符。")
    _check_separated(study["part1"]["separated"], study["ratios"], 10, trials=1)
    methods = ("template", "geometry", "calibrated", "edits")
    for group, n in (("tight", 29), ("underwear", 13)):
        item = study["part2"][group]
        separated = study["part2_separated"][group]
        _check_separated(separated, study["ratios"], n)
        if (
            (item["people"], item["turns"]) != (n, n * 5)
            or not 0 < item["matched_people"] <= n
            or not item["matched_people"]
            <= item["matched_turns"]
            <= n * 5 - item["missing_reference"]
            <= n * 5
            or any(
                not 0
                <= item["failures"][mode]
                <= n * 5 - max(item["matched_turns"], separated["all"]["turns"])
                for mode in methods
            )
        ):
            raise ValueError("獨立轉身比較的配對數不符。")
        _check_span_metrics(item, methods)
        _check_paired_deltas(item, item["matched_people"])


def _check_raw_scans(study):
    """Keep unregistered TC² scans separate from the BODY-fit registrations."""
    if (
        study["source"] != raw_scans.DOI
        or study["archive_sha256"] != raw_scans.SHA256
        or study["protocol"] != raw_scans.PROTOCOL
        or study["height"] != "Head_Top_Height"
        or study["weight"] is not None
        or study["distance_m"] != 3.5
        or study["apparent_height_px"] != raw_scans.PIXELS
        or set(study["groups"]) != set(raw_scans.SIZES)
        or study["tape_levels"] != {k: list(v) for k, v in raw_scans.LEVELS.items()}
        or set(study["sections"]) != set(raw_scans.LEVELS)
    ):
        raise ValueError("NOMO 原始掃描的版本、身高或投影方式不符。")

    def check_diff(delta, change, n):
        if (
            not math.isclose(delta, change["reduction"], abs_tol=1e-10)
            or not change["ci95"][0] <= delta <= change["ci95"][1]
            or not 0 <= change["improved"] <= n - change["worse"] <= n
        ):
            raise ValueError("掃描的配對差異或人數不符。")

    def check_methods(row, n):
        if row["people"] != n:
            raise ValueError("NOMO 需要三種模型皆成功的同一批人。")
        for mode in raw_scans.MODES:
            err = row[mode]["mae"]
            if not abs(row[mode].get("bias", 0)) <= err + 1e-10 < math.inf:
                raise ValueError("掃描誤差或偏差無效。")
            if mode != "calibrated":
                check_diff(err - row["calibrated"]["mae"], row[mode + "_minus_calibrated"], n)

    for group, n in raw_scans.SIZES.items():
        d = study["groups"][group]
        keys = list(raw_scans.MEASURES[group])
        w = d["waist_cm"]
        if (
            (d["scans"], d["matched"], w["people"]) != (n, n, n)
            or d["success"] != dict.fromkeys(raw_scans.MODES, n)
            or d["keys"] != keys
            or d["references"] != raw_scans.MEASURES[group] | raw_scans.AUX
            or w["reference"] != raw_scans.WAIST_HEIGHT[group]
            or not 0 <= d["with_warnings"] <= n
            or not all(0 <= v <= d["with_warnings"] for v in d["warnings"].values())
        ):
            raise ValueError("NOMO 原始掃描的人數或量測定義不符。")
        for key in d["references"]:
            check_methods(d["cm"][key], n)
        primary = d["primary_cm"]
        check_methods(primary, n)
        for mode in raw_scans.MODES:
            a = primary[mode]
            if (
                not math.isclose(a["mae"], sum(d["cm"][k][mode]["mae"] for k in keys) / 3)
                or not 0 <= a["all_three_within_5cm_pct"] <= 100
                or not 0 <= a["ci95"][0] <= a["mae"] <= a["ci95"][1]
            ):
                raise ValueError("NOMO 原始掃描三圍的平均或區間不符。")
        for item in (w["named"], w["at_label_height"], d["mesh_minus_record_height_cm"]):
            if (item["people"], item["pairs"]) != (n, n) or not 0 <= item["mae"] < math.inf:
                raise ValueError("腰圍或站高的掃描對照不完整。")
        if not math.isclose(w["named"]["mae"], d["cm"][keys[1]]["calibrated"]["mae"]):
            raise ValueError("NOMO 同高度比較的原腰圍不符。")
        check_diff(
            w["named"]["mae"] - w["at_label_height"]["mae"], w["named_minus_at_label_height"], n
        )

    count = sum(raw_scans.SIZES.values())
    for kind, ratios in raw_scans.LEVELS.items():
        section = study["sections"][kind]
        levels, total = section["levels"], section["all"]
        if (
            set(levels) != {str(r) for r in ratios}
            or total["people"] != count
            or total["sections"] != sum(d["matched"] for d in levels.values())
        ):
            raise ValueError("NOMO 各高度的有效截面數不符。")
        for row in levels.values():
            if not 0 < row["matched"] <= row["raw_closed"] <= count:
                raise ValueError("缺失的掃描截面不得補值。")
            for field in raw_scans.DIMS:
                check_methods(row[field], row["matched"])
        for field in raw_scans.DIMS:
            check_methods(total[field], count)


def _check_photo_value(data):
    """Match each independently replayed image metric to its original evaluation."""
    study = data["photo_value"]
    if (
        study["protocol"] != value.PROTOCOL
        or study["limits"] != list(value.LIMITS)
        or study["train_people"] != 2018
        or study["train_pairs"] != 6134
        or study["matting"] != MATTING
        or study["unit"] != "cm"
    ):
        raise ValueError("照片與數值對照的訓練組、實驗設定或單位不符。")

    def validate(row, n):
        a, b, r = row["baseline_cm"], row["images_cm"], row["reduction_cm"]
        counts = [row[k] for k in ("improved", "tied", "worse")]
        lo, hi = row["ci95"]
        if (
            min(a, b) < 0
            or not all(map(math.isfinite, (a, b, r, lo, hi)))
            or lo > hi
            or not math.isclose(a - b, r, abs_tol=1e-7)
            or any(type(c) is not int or c < 0 for c in counts)
            or sum(counts) != n
        ):
            raise ValueError("照片對照誤差、區間或人數不符。")

    for split in PAIRS:
        s, main = study[split], data[split]
        if (s["pairs"], s["success"], s["people"]) != (
            main["pairs"],
            main["success"],
            main["subjects"],
        ):
            raise ValueError("新增照片對照未重現原有測試人數。")
        for mode in MODES:
            checks = main[mode]
            p = checks["primary"]
            keys = {"primary": (p["complete_people"], p["complete_pairs"], p["macro_mae_cm"])}
            for k, info in checks["measurements"].items():
                if k in value.KEYS and info["people"] >= 10:
                    keys[k] = (info["people"], info["pairs"], info["mae"])
            if set(s[mode]) != {"alerts", *keys}:
                raise ValueError("照片對照缺少原有尺寸。")
            for k, (n, count, mae) in keys.items():
                item = s[mode][k]
                validate(item, n)
                if (item["people"], item["pairs"]) != (n, count) or not math.isclose(
                    item["images_cm"], mae, abs_tol=1e-7
                ):
                    raise ValueError("照片與數值對照未重現主報告的網格誤差。")
            alerts = s[mode]["alerts"]
            for g in alerts.values():
                validate(g, g["people"])
                if not 10 <= g["people"] <= g["pairs"] <= p["complete_pairs"]:
                    raise ValueError("照片提醒對照分組人數不符。")
            if split != "rgb" and (
                set(alerts) != {"pose_or_shape", "other"}
                or sum(g["pairs"] for g in alerts.values()) != p["complete_pairs"]
            ):
                raise ValueError("BodyM 照片提醒對照分組不完整。")
        if split == "rgb":
            if "matched" in s:
                raise ValueError("彩照無兩人配對實驗。")
            continue
        blocks, count = {"testA": (26, 1008), "testB": (171, 1003)}[split]
        group = s["matched"]
        if (
            group["blocks"] != blocks
            or group["complete_blocks"] != blocks
            or group["pairs"] != count
            or group["success"] != count
            or len(group["mean_gap"]) != 2
            or len(group["max_gap"]) != 2
            or not all(
                0 <= a <= b <= limit + 1e-10
                for a, b, limit in zip(
                    group["mean_gap"], group["max_gap"], value.LIMITS, strict=True
                )
            )
        ):
            raise ValueError("身高體重相近的兩人配對數或差距不符。")
        alt = s["alternate"]
        if split == "testA":
            if alt is not None:
                raise ValueError("Test-A 兩人配對沒有同分替代方案。")
        elif (
            not alt
            or (alt["replaced_blocks"], alt["recomputed_pairs"]) != (2, 7)
            or any(
                alt[k] != group[k]
                for k in ("blocks", "complete_blocks", "pairs", "success", "max_gap")
            )
            or any(
                not math.isclose(a, b, abs_tol=1e-8)
                for a, b in zip(alt["mean_gap"], group["mean_gap"], strict=True)
            )
        ):
            raise ValueError("Test-B 兩人配對的同分複核不完整。")
        for entry in [group, alt] if alt else [group]:
            for metric in ("girth", "centered"):
                for mode in MODES:
                    validate(entry[metric][mode], blocks)


def read_reports(directory: Path, expected: str):
    """Reject mixed versions and partial runs. Never glob local or private studies."""
    data = {}
    for stem in REQUIRED:
        file = directory / (stem + ".json")
        item = json.loads(file.read_text(encoding="utf-8"))
        if stem in ("nhr", "mads"):
            # Matting only. Cross-checked against the respective studies below.
            data[stem] = item
            continue
        if stem in COVERAGE_STUDIES:
            check_coverage(stem, item)
            if stem == "coverage_controls":
                data[stem] = item
                continue
        if stem in ("capture", "resolution"):
            check = _check_capture if stem == "capture" else _check_resolution
            check(item)
            data[stem] = item
            continue
        if item["model_sha256"] != (None if stem.endswith("_geometry") else expected):
            raise ValueError(f"{file.name} 與目前校正權重不符。")
        if stem.startswith(("rendered", "rgb", "sintef")):
            config = (
                BASELINE
                if stem.endswith("_baseline")
                else FIXED
                if stem.endswith("_fixed")
                else MATTING
            )
            if item.get("matting") != config:
                raise ValueError(f"{file.name} 去背設定不符，請重新評估。")
        if stem == "texel_sections":
            _check_texel_sections(item)
        elif stem == "nomo_scans":
            _check_raw_scans(item)
        elif stem == "texel_repeat":
            _check_texel_repeat(item)
        elif stem == "gap":
            _check_edits(item)
        elif stem == "gap_bodym":
            _check_bodym_gaps(item)
        elif stem == "turn_widths":
            _check_turn_widths(item)
        elif stem.startswith("rendered_tape"):
            _check_rendered_tape(item)
        elif stem.startswith("rendered"):
            if (
                item["total"] != (64 if "_dev" in stem else 256)
                or item["normalized_height_cm"] != 170
                or item["weight"] is not None
            ):
                raise ValueError(f"{file.name} 去背評估的樣本數或設定不符。")
            for bg in RGB:
                if (
                    not 0
                    < item[bg]["success"]
                    <= item[bg]["segmented"]
                    <= item["total"] - item["invalid_reference"]
                ):
                    raise ValueError(f"{file.name} 的去背成功數不符。")
        data[stem] = item
    for key, (size, people) in {"testA": (1684, 87), "testB": (1160, 400), "rgb": (22, 22)}.items():
        for name in (key, key + "_geometry"):
            report = data[name]
            _check_pairs(
                name, report, size, people, "ppmattingv2" if key == "rgb" else "mask", MODES
            )
            if report["split"] != key or not report["subject_weighted"] or report["unit"] != "cm":
                raise ValueError(f"{name} 應使用完整資料，並以人為單位加權。")
            for field in ("complete_people", "complete_pairs"):
                if report["height"]["primary"][field] != report["height_weight"]["primary"][field]:
                    raise ValueError(f"{name} 兩種模式的分母不同。")
    for name, height in (
        ("nomo", "Head_Top_Height"),
        ("nomo_geometry", "Head_Top_Height"),
        ("nomo_mesh", "mesh"),
    ):
        report = data[name]
        if (
            report["height"] != height
            or report["label_files"] != 4149
            or report["unmatched_labels"] != 17
            or report["all"]["registrations"] != 4132
        ):
            raise ValueError("請核對 NOMO 身高來源與配對數。")
        for group, people, waist in (("female", 2675, "natural_waist"), ("male", 1457, "waist")):
            subset = report[group]
            if (
                subset["registrations"] != people
                or subset["primary"]["keys"] != ["chest", waist, "hip"]
                or not 0 < subset["primary"]["complete"] <= subset["success"] <= people
                or subset["success"] + sum(subset["failures"].values()) != people
            ):
                raise ValueError("NOMO 的標註分組、量測位置或成功數不符。")
        if report["all"]["success"] != report["male"]["success"] + report["female"]["success"]:
            raise ValueError("NOMO 的總成功數與分組不符。")
    for suffix in ("", "_geometry"):
        texel = data["texel" + suffix]
        _check_pairs("Texel", texel, 20, 10, "mask", ("height",))
        if (
            texel["archive_sha256"] != TEXEL_SHA
            or texel["scanner"] != "Portal MX"
            or texel["weight"] is not None
            or texel["labels"] != TEXEL_LABELS
            or not texel["subject_weighted"]
            or texel["unit"] != "cm"
        ):
            raise ValueError("Texel 資料版本、輸入或掃描標註不符。")
        sim = data["simulation" + suffix]
        if (
            sim["identities_per_scene"] != 64
            or not sim["same_identities_across_scenes"]
            or sim["seed"] != 782095
            or set(sim["scenes"]) != set(SIM)
        ):
            raise ValueError("模擬實驗的樣本數、亂數設定或情境不符。")
        for pose in POSES:
            subset = data["sintef" + suffix][pose]
            expected_count = (12, 13) if pose == "cactus-narrow" else (6, 7)
            if (
                (subset["people"], subset["pairs"]) != expected_count
                or subset["failures"]
                or subset["mesh_keys"]["waist"] != "natural_waist"
            ):
                raise ValueError(f"SINTEF {pose} 的資料不完整。")
    for group in ("female", "male"):
        current = data["rendered_tape"][group]
        fixed = data["rendered_tape_fixed"][group]
        if (
            current["paired_success"] != 128
            or fixed["paired_success"] != 128
            or current["silh"] != fixed["silh"]
        ):
            raise ValueError("兩種去背設定須配對相同的完整掃描樣本。")
    for key in ("tight", "underwear"):
        a = data["texel_repeat"]["groups"][key]
        b = data["gap"]["part2"]["groups"][key]
        c = data["turn_widths"]["part2"][key]
        if (
            a["observed_success"] != b["success"]["original"]
            or b["success"]["original"] + c["failures"]["calibrated"] != c["turns"]
            or b["success"]["edited"] + c["failures"]["edits"] != c["turns"]
        ):
            raise ValueError("跨實驗的 Texel 轉身樣本不符。")
    sensitivity = data["sensitivity"]
    if (
        sensitivity["subjects"] != 400
        or sensitivity["split"] != "testB"
        or sensitivity["complete_people"] + sum(sensitivity["failures"].values()) != 400
    ):
        raise ValueError("輸入敏感度分析缺少 Test-B 受試者。")
    for key, (_, field, amount, weight) in SENSITIVITY.items():
        case = sensitivity["cases"][key]
        if (
            case["field"] != field
            or case["magnitude"] != amount
            or case["weight_supplied"] != weight
        ):
            raise ValueError("敏感度分析的擾動量或體重設定不符。")
    _check_photo_value(data)
    check_boundary(data)
    check_photo_changes(data)
    check_landscape(data)
    check_perspective(data)
    check_envelope(data)
    return data


def render(data, digest):
    env = Environment(
        loader=FileSystemLoader(Path(__file__).with_name("web")),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters.update(
        cm=lambda value: f"{value:.2f}",
        signed=lambda value: f"{value:+.2f}",
        pct=lambda value: f"{value:.1f}%",
        pct2=lambda value: f"{value:.2f}%",
        countfmt=lambda value: f"{value:,}",
    )
    scale = max(data[name][mode]["primary"]["macro_mae_cm"] for name in PAIRS for mode in MODES)
    return env.get_template("validation.html").render(
        d=data,
        names=PAIRS,
        modes=MODES,
        labels=LABELS,
        groups=GROUPS,
        scenes=SIM,
        poses=POSES,
        backgrounds=RGB,
        render_inputs=RENDER_INPUTS,
        digest=digest,
        model_name=MODEL_PATH.name,
        scale=scale,
        perturbations=SENSITIVITY,
    )


def main():
    directory = output_dir("evaluation") / "photo"
    digest = hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest()
    html = render(read_reports(directory, digest), digest)
    dest = directory / "report.html"
    with TemporaryDirectory(dir=directory) as tmp:
        staged = Path(tmp) / dest.name
        staged.write_text(html, encoding="utf-8")
        staged.replace(dest)
    print(dest)


if __name__ == "__main__":
    main()
