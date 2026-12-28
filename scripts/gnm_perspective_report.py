"""驗證俯仰試算的彙總、版本、原模型與校正後的配對分母。"""

from math import isclose, isfinite
from statistics import fmean

import gnm_perspective as lens
import gnm_perspective_eval as study
from gnm_perspective_studio import RATIOS, SOURCE
from gnm_photos import MATTING

PERSPECTIVE = tuple("perspective_" + k for k in ("gnm", "nomo", "photos", "studio"))
SPLITS = {"testA": (1684, 87), "testB": (1160, 400), "rgb": (22, 22), "comfi": (18, 18)}
DIRECTIONS = {"high", "low"}
STATES = {"applied", "alternative_failed", "unavailable", "rejected"}


def count(*values):
    return all(type(x) is int and x >= 0 for x in values)


def inventory(table, states, n):
    if not set(table) <= states or not count(*table.values()) or sum(table.values()) != n:
        raise ValueError("透視試算的處理狀態與總數不符。")


def metric(row, sites, people, pairs):
    n = (row["better"], row["worse"], row["unchanged"])
    lo, hi = row["ci95_cm"]
    a, b = row["original_mae_cm"], row["optional_mae_cm"]
    if (
        not count(*n, people, pairs)
        or not 0 < people <= pairs
        or row["people"] != people
        or row["pairs"] != pairs
        or sum(n) != people
        or not all(map(isfinite, (a, b, lo, hi)))
        or lo > hi
        or not isclose(row["gain_cm"], a - b, abs_tol=1e-8)
    ):
        raise ValueError("透視試算的誤差差值、信賴區間或人數不符。")
    for name, mae in (("original_sites_cm", a), ("optional_sites_cm", b)):
        if (
            len(row[name]) != sites
            or not all(isfinite(v) and v >= 0 for v in row[name])
            or not isclose(fmean(row[name]), mae, abs_tol=1e-8)
        ):
            raise ValueError("透視試算的部位數或 MAE 不符。")


def controlled(report, kind):
    gnm = kind == "gnm"
    n = study.COUNT * (1 if gnm else 2)
    results = report["results"]
    if (
        report["cohort"] != kind
        or report["bodies"] != n
        or report["seed"] != study.SEED
        or report["cameras"] != {k: list(v) for k, v in study.CAMERAS.items()}
        or set(results) != set(study.CAMERAS)
    ):
        raise ValueError("俯仰實驗的身形、投影或相機設定不一致。")
    for key, cases in results.items():
        if set(cases) != set(study.MODES if gnm else study.MODES[:1]):
            raise ValueError("GNM 需有兩種輸入，NOMO 只可用身高。")
        for mode, row in cases.items():
            status = row["status"]
            valid = row["valid"]
            inventory(status, STATES | {"no_signal"}, n)
            rejected = status.get("rejected", 0)
            inventory(row["alerts"], DIRECTIONS, n - rejected - status.get("no_signal", 0))
            base = results["level"][mode]["status"].get("rejected", 0)
            if row["requested"] != n or not n - base - rejected <= valid <= n - max(base, rejected):
                raise ValueError("受控實驗與水平對照的交集大小錯誤。")
            current = row["change_from_level_cm"]
            metric(current, 3, valid, valid)
            if key == "level" and current["original_mae_cm"] != 0:
                raise ValueError("水平對照應與自己完全相符。")
            if gnm:
                for group, sites in (("girths", 3), ("limbs", 4), ("lengths", 3)):
                    metric(row[group], sites, valid, valid)
            else:
                # Four people have incomplete scan labels. Keep them in
                # the camera comparison, but never impute a missing girth.
                if valid != n:
                    raise ValueError("NOMO 水平對照應涵蓋全部保留身形。")
                for group, complete in (("female", 125), ("male", 127)):
                    metric(row[group], 3, complete, complete)


def photos(report):
    if report["matting"] != MATTING or set(report["splits"]) != set(SPLITS):
        raise ValueError("實拍透視試算的資料或去背設定錯誤。")
    for group, (pairs, people) in SPLITS.items():
        data = report["splits"][group]
        checks = data["checks"]
        inventory(checks, DIRECTIONS | {"skipped", "unreadable", "none"}, pairs)
        hits = sum(checks.get(k, 0) for k in DIRECTIONS)
        n = data["alert_people"]
        if (
            data["people"] != people
            or data["pairs"] != pairs
            or data["alert_pairs"] != hits
            or not count(n)
            or not (1 if hits else 0) <= n <= min(hits, people)
            or not 0 <= data["alert_pct"] <= 100
        ):
            raise ValueError("俯仰提醒的受試者或配對總數不符。")
        if group == "comfi":
            if set(study.MODES) & set(data):
                raise ValueError("COMFI 沒有三圍真值。")
            continue
        for mode in study.MODES:
            r = data[mode]
            inventory(r["status"], STATES, hits)
            a, b = r["scored_people"], r["scored_pairs"]
            if (
                not count(a, b)
                or not a <= b <= r["status"].get("applied", 0)
                or not a <= n
                or (a >= 5) != ("scored" in r)
            ):
                raise ValueError("提醒後可比對的對數或人數不符。")
            if a >= 5:
                metric(r["scored"], 3, a, b)
                if not set(r["by_direction"]) <= DIRECTIONS:
                    raise ValueError("俯仰提示方向不符。")
                for k, item in r["by_direction"].items():
                    if not 5 <= item["people"] <= a or item["pairs"] > min(b, checks.get(k, 0)):
                        raise ValueError("俯仰子群人數不符。")
                    metric(item, 3, item["people"], item["pairs"])


def studio(report):
    if (
        report["source"] != SOURCE
        or report["matting"] != MATTING
        or report["people"] != 3
        or report["images"] != 9
        or report["pairs"] != 6
        or report["ratios"] != list(RATIOS)
        or report["sections"] != 11
        or not 0 <= report["mask_iou"] <= 1
    ):
        raise ValueError("AMA 實拍來源、配對、去背或可用截面不符。")
    for key in ("photos", "masks", "level_render"):
        s = report[key]
        inventory(s["status"], DIRECTIONS | {"none", "alternative_failed", "unavailable"}, 6)
        if (
            not count(s["better"], s["worse"])
            or s["better"] + s["worse"] > 3
            or not all(0 <= s[k] < float("inf") for k in ("original_mae_cm", "optional_mae_cm"))
        ):
            raise ValueError("AMA 每人等權的結果錯誤。")


def check_perspective(data):
    for k in PERSPECTIVE:
        row = data[k]
        if (
            row["protocol"] != study.VERSION
            or row["detector_sha256"] != lens.EXPECTED_SHA256
            or row["review"] != [lens.HIGH, lens.LOW, lens.SINGLE_HIGH, lens.SINGLE_LOW]
            or row["strength"] != lens.STRENGTH
            or row["min_height_px"] != lens.MIN_PX
        ):
            raise ValueError("俯仰提示的權重版本、強度或門檻不符。")
    controlled(data["perspective_gnm"], "gnm")
    controlled(data["perspective_nomo"], "nomo")
    photos(data["perspective_photos"])
    studio(data["perspective_studio"])
