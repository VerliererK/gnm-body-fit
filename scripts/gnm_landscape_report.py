"""核對橫拍重算實驗的各組分母、兩種版本，以及既有的獨立全圖對照。"""

import math
from collections import Counter

import gnm_landscape_eval as wide
import gnm_mads as mads
from gnm_landscape import SETTINGS
from gnm_photos import MATTING

STATES = {
    "no_view",
    "ineligible",
    "rejected",
    "edge_or_multiple",
    "mismatch",
    "identical",
    "available",
}
SEQUENCES = {"HipHop": 6, "Jazz": 6, "Kata": 6, "Sports": 3, "Taichi": 6}
DIRECTIONS = ("iou_higher", "iou_lower", "iou_equal")


def _count(*values):
    return all(type(value) is int and value >= 0 for value in values)


def _same(a, b):
    return math.isclose(a, b, rel_tol=0, abs_tol=1e-7)


def _status(values, images):
    if not (set(values) <= STATES and _count(*values.values()) and sum(values.values()) == images):
        raise ValueError("全圖與重算的選用狀態或圖片張數不符。")


def _mads_row(row, frames, seq):
    _status(row["status"], frames)
    counts = [row[k] for k in DIRECTIONS]
    if (
        row["frames"] != frames
        or row["sequences"] != seq
        or not _count(*counts)
        or sum(counts) != frames
        or sum(counts[:2]) > row["status"].get("available", 0)
    ):
        raise ValueError("MADS 的影格數、序列數或 IoU 升降張數不符。")
    for key in ("per_frame", "per_sequence"):
        if set(row[key]) != set(mads.MODES):
            raise ValueError("MADS 應包含全圖及重算兩種去背。")
        for scores in row[key].values():
            if (
                set(scores) != set(mads.METRICS)
                or not 0 <= scores["row_mae_px"] <= mads.SHAPE[1]
                or not 0 <= scores["iou_pct"] <= scores["precision_pct"] <= 100
                or not scores["iou_pct"] <= scores["recall_pct"] <= 100
            ):
                raise ValueError("MADS 的前景分數或逐列寬度誤差不符。")


def _mads(report):
    all_rows, groups = report["all"], report["motions"]
    if (
        report["protocol"] != mads.PROTOCOL
        or report["source"] != mads.SOURCE
        or report["archive_sha256"] != mads.SHA256
        or report["shape"] != list(mads.SHAPE)
        or report["license"] != mads.LICENSE
        or set(groups) != set(mads.GROUPS)
        or report["settings"] != SETTINGS
        or report["matting"] != MATTING
        or "model_sha256" in report
    ):
        raise ValueError("MADS 的來源、授權、動作或去背規則不符。")
    _mads_row(all_rows, sum(mads.GROUPS.values()), sum(SEQUENCES.values()))
    totals = Counter()
    for key, group in groups.items():
        _mads_row(group, mads.GROUPS[key], SEQUENCES[key])
        totals.update(group["status"])
    if totals != Counter(all_rows["status"]) or any(
        sum(group[k] for group in groups.values()) != all_rows[k] for k in DIRECTIONS
    ):
        raise ValueError("MADS 內各動作的升降或處理張數與總數不符。")
    for key, denom in (("per_frame", "frames"), ("per_sequence", "sequences")):
        for method in mads.MODES:
            for metric in mads.METRICS:
                mean = (
                    sum(g[denom] * g[key][method][metric] for g in groups.values())
                    / all_rows[denom]
                )
                if not _same(mean, all_rows[key][method][metric]):
                    raise ValueError("MADS 的全體分數與各組加權平均不符。")


def _paired(item, groups, modes, total):
    people, n = item["people"], item["common"]
    if not (_count(people, n) and people == total and 0 < n <= people):
        raise ValueError("橫拍照片的來源人數或共同樣本數不符。")
    missing = []
    for group in groups:
        _status(group["status"], 2 * people)
        success = group["success"]
        if set(success) != set(wide.METHODS) or any(set(v) != set(modes) for v in success.values()):
            raise ValueError("橫拍測試缺少指定建模分支。")
        for values in success.values():
            for count in values.values():
                if (
                    not _count(count)
                    or not n <= count <= people
                    or 2 * (people - count) < group["status"].get("no_view", 0)
                ):
                    raise ValueError("橫拍建模成功人數不符。")
                missing.append(people - count)
    if people - n > sum(missing):
        raise ValueError("橫拍各組成功人數不支持共同樣本數。")
    return n


def _comparison(pair, n, sites):
    means, parts = pair["mean_cm"], pair["per_site_cm"]
    counts = [pair[k] for k in ("smaller", "larger", "tied")]
    if (
        not _count(pair["people"], *counts)
        or not 0 < pair["people"] == n == sum(counts)
        or set(means) != set(wide.METHODS)
        or set(parts) != set(wide.METHODS)
    ):
        raise ValueError("橫拍比較的人數或方法不符。")
    for method, row in parts.items():
        if (
            set(row) != set(sites)
            or not all(0 <= v < math.inf for v in row.values())
            or not _same(sum(row.values()) / len(sites), means[method])
        ):
            raise ValueError("橫拍比較的量測部位或平均差不符。")
    delta, (lo, hi) = pair["reduction_cm"], pair["ci95_cm"]
    if (
        not _same(means["original"] - means["reframed"], delta)
        or not -math.inf < lo <= delta + 1e-9
        or not delta - 1e-9 <= hi < math.inf
        or (delta > 1e-9 and not counts[0])
        or (delta < -1e-9 and not counts[1])
    ):
        raise ValueError("橫拍改善量的方向或區間不符。")


def _comfi(item, data):
    vicon = data["comfi"]
    other = data["photo_changes"]["comfi"]
    versions = item["versions"]
    if (
        vicon["manifest_sha256"] != wide.MANIFEST_SHA256
        or vicon["matting"] != MATTING
        or vicon["source"] != wide.SOURCE
        or vicon["primary_segments"] != list(wide.PARTS)
        or vicon["attempted"] != vicon["people"]
        or vicon["people"] != other["pairs"]
        or vicon["failures"]
        or set(versions) != set(wide.VARIANTS)
        or set(item["differences"]) != set(wide.VARIANTS[1:])
        or set(item["segments"]) != set(wide.MODES)
    ):
        raise ValueError("COMFI 的影格、輸入與四肢標註版本不符。")
    n = _paired(item, versions.values(), wide.MODES, vicon["people"])
    for key, item_version in versions.items():
        if set(item_version["success"]["original"].values()) != {other["success"][key]}:
            raise ValueError("COMFI 原始全圖建模的成功人數不符。")
    for mode in wide.MODES:
        q = item["segments"][mode]
        _comparison(q, n, wide.PARTS)
        if n == vicon["people"] and any(
            not _same(
                q["per_site_cm"]["original"][site],
                vicon["modes"][mode]["measurements"][site]["mae"],
            )
            for site in wide.PARTS
        ):
            raise ValueError("全圖的四段長度誤差與原 COMFI 報告不符。")
        for key, entry in item["differences"].items():
            q = entry[mode]
            _comparison(q, n, wide.CIRC)
            if n == other["common"] == vicon["people"] and any(
                not _same(
                    q["per_site_cm"]["original"][site],
                    other["changes"][key][mode]["absolute_cm"][site],
                )
                for site in wide.CIRC
            ):
                raise ValueError("全圖的三圍變動與轉檔實驗不符。")


def _nomo(item, data):
    groups = [item[key] for key in wide.BACKGROUNDS]
    n = _paired(item, groups, ("normalized", "recorded"), data["rendered"]["total"])
    _comparison(item["combined"], n, wide.CIRC)
    counts = {}
    for group in groups:
        iou = group["iou_pct"]
        if (
            set(iou) != set(wide.METHODS)
            or not all(0 <= v <= 100 for v in iou.values())
            or set(group["scan"]) != set(wide.MEASURES)
        ):
            raise ValueError("NOMO 兩種去背的重疊率或掃描分組不符。")
        _comparison(group["normalized"], n, wide.CIRC)
        for key, sites in wide.MEASURES.items():
            sample = group["scan"][key]
            _comparison(sample, counts.setdefault(key, sample["people"]), sites)
    for method in wide.METHODS:
        for key in wide.CIRC:
            avg = sum(g["normalized"]["per_site_cm"][method][key] for g in groups) / len(groups)
            if not _same(avg, item["combined"]["per_site_cm"][method][key]):
                raise ValueError("NOMO 兩種背景的平均差與合計不符。")
    original = {
        k: data["rendered_tape"][k]["silh"]["height"]["primary"]["complete_people"]
        for k in wide.MEASURES
    }
    if (
        any(counts[k] > v for k, v in original.items())
        or not 0 <= sum(original.values()) - sum(counts.values()) <= item["people"] - n
    ):
        raise ValueError("NOMO 與原始掃描的完整標註人數不符。")


def check_landscape(data):
    _mads(data["mads"])
    study = data["landscape"]
    if (
        study["protocol"] != wide.PROTOCOL
        or study["settings"] != SETTINGS
        or study["matting"] != MATTING
        or study["seed"] != wide.SEED
        or study["normalized_height_cm"] != wide.HEIGHT
        or study["sources"] != [wide.DOI, wide.SOURCE]
        or study["manifest_sha256"] != wide.MANIFEST_SHA256
        or study["encoders"] != {k: list(wide.ENCODE[k]) for k in wide.VARIANTS if k in wide.ENCODE}
    ):
        raise ValueError("橫拍實驗的輸入、去背、抽樣或轉檔設定不符。")
    _comfi(study["comfi"], data)
    _nomo(study["nomo"], data)
