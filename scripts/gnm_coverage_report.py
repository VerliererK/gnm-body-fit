"""驗證頭腳複核統計的來源、受試者分母、提醒數與配對結果。"""

import math

import gnm_coverage_controls as controls
import gnm_coverage_eval as masks
import gnm_coverage_photos as photos
from gnm_coverage import ORDER, detector_settings
from gnm_photos import MATTING


def _controls(item):
    if (
        item["source"] != controls.DOI
        or item["source_sha256"] != controls.FILES[controls.FITS][1]
        or item["seed"] != controls.SEED
        or item["development_excluded"] != controls.DEV
        or item["people"] != controls.COUNT
        or item["views"] != controls.VIEWS
        or set(item["alerts"]) != set(controls.VIEWS)
        or "model_sha256" in item
    ):
        raise ValueError("頭腳提醒的 NOMO 對照組不符。")
    for row in item["alerts"].values():
        counts = [row[k] for k in ORDER]
        if not (
            min(counts) >= 0 and max(counts) <= row["pairs"] <= min(sum(counts), item["people"])
        ):
            raise ValueError("完整投影的提醒數不符。")


def _photos(item):
    if (
        item["protocol"] != photos.PROTOCOL
        or item["manifest_sha256"] != photos.MANIFEST_SHA256
        or item["matting"] != MATTING
        or item["people"] != 18
        or not 0 <= item["unedited_alerts"] <= 36
        or set(item["edits"]) != set(photos.STYLES)
    ):
        raise ValueError("COMFI 實拍遮擋測試的設定不符。")
    for rows in item["edits"].values():
        for key, n in (("front", 18), ("side", 18), ("both", 36)):
            r = rows[key]
            if not (
                n == r["views"] == r["valid_masks"] == r["matched_fits"]
                and 0 <= r["detected"] <= r["at_least_4pct"] <= n
                and 0 <= r["total_alerts"] - r["detected"] <= n - r["at_least_4pct"]
                and -100 <= r["mean_end_loss_pct"] <= 100
                and all(0 <= r["mean_absolute_change_cm"][m] < math.inf for m in masks.MODES)
            ):
                raise ValueError("實拍遮擋測試的有效分母、提醒數或尺寸變化不符。")
        for key in ("detected", "at_least_4pct", "total_alerts"):
            if rows["both"][key] != rows["front"][key] + rows["side"][key]:
                raise ValueError("實拍提醒統計加總不符。")
        for mode in masks.MODES:
            a, b, total = (
                rows[k]["mean_absolute_change_cm"][mode] for k in ("front", "side", "both")
            )
            if not math.isclose((a + b) / 2, total):
                raise ValueError("實拍尺寸變化的合併值不符。")


def _paired(row, n, original):
    if row["matched_people"] != n:
        raise ValueError("頭腳缺損與原圖的建模人數不符。")
    for mode in masks.MODES:
        value = row[mode]
        before, after = value["original_mae_cm"], value["truncated_mae_cm"]
        delta = value["mean_absolute_change_cm"]
        lo, hi = value["mae_increase_ci95_cm"]
        by_site = value["mean_change_cm"]
        if not (
            0 < before == original.setdefault(mode, before) < math.inf
            and 0 < after < math.inf
            and 0 <= value["worse_people"] <= n
            and -math.inf < lo <= after - before <= hi < math.inf
            and abs(after - before) <= delta + 1e-8 <= before + after + 2e-8
            and set(by_site) == set(masks.CIRC)
            and sum(map(abs, by_site.values())) / len(by_site) <= delta + 1e-8
        ):
            raise ValueError("頭腳缺損的三圍變化與原圖對照不符。")


def _masks(item):
    if item["protocol"] != masks.PROTOCOL or item["comparison_percent"] != masks.MODERATE:
        raise ValueError("截短試驗的比例或樣本選取規則不符。")
    for split, people, pairs, touched, n in (
        ("testA", 87, 1684, 624, 87),
        ("testB", 400, 1160, 541, 336),
    ):
        r = item[split]
        ends = r["ends"]
        counts = [ends[k]["original_alerts"] for k in ORDER]
        if not (
            (r["people"], r["pairs"], r["touching_pairs"], r["selected_people"])
            == (people, pairs, touched, n)
            and set(ends) == set(ORDER)
            and 0 <= r["original_alert_people"] <= min(people, r["original_alert_pairs"])
            and max(counts) <= r["original_alert_pairs"] <= min(sum(counts), pairs)
        ):
            raise ValueError("BodyM 頭腳試驗的分母或原圖提醒數不符。")
        original = {}
        for key, end in ends.items():
            view, part = key.split("_")
            by_pct = end["by_percent"]
            if (
                end["touching_views"] != ends[view + "_head"]["touching_views"]
                or not 0 <= end["touching_views"] <= touched
                or not 0 <= end["original_alerts"] <= pairs - end["touching_views"]
                or set(by_pct) != set(map(str, masks.ENDS[part]))
            ):
                raise ValueError("單一視角的頭腳試驗設定不符。")
            for pct, rows in by_pct.items():
                if set(rows) != set(masks.BOUNDARIES):
                    raise ValueError("截短試驗的邊界種類不符。")
                for row in rows.values():
                    if not 0 <= row["alerted"] <= row["valid_views"] == n:
                        raise ValueError("截短試驗的分母或提醒數不符。")
                    if int(pct) == masks.MODERATE[part]:
                        _paired(row, n, original)
                    elif "matched_people" in row:
                        raise ValueError("截短試驗的建模組別不符。")


CHECKS = {"coverage": _masks, "coverage_controls": _controls, "coverage_photos": _photos}


def check_coverage(name, item):
    if any(item.get(key) != value for key, value in detector_settings().items()):
        raise ValueError("頭腳複核權重或規則不符。")
    try:
        CHECKS[name](item)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"{name} 的頭腳複核統計不完整。") from exc
