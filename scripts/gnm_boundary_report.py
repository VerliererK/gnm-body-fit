"""核對複核視窗實驗與既有去背、掃描標註評估的資料與分母。"""

import math

from gnm_boundary import SETTINGS
from gnm_boundary_eval import HEIGHT, MODES, NHR, PROTOCOL
from gnm_nhr_eval import SOURCE
from gnm_nomo import DOI, MEASURES
from gnm_photos import MATTING
from gnm_rendered import CONDITIONS


def _close(a, b):
    return math.isclose(a, b, abs_tol=1e-7, rel_tol=0)


COUNTS = ("images", "rejected", "located", "with_errors", "more", "less", "equal")
PERCENTS = ("waist_pct", "focus_pct")


def _location(row, images, rejected):
    if (
        any(type(row[k]) is not int or row[k] < 0 for k in COUNTS)
        or row["images"] != images
        or row["rejected"] != rejected
        or not 0 < row["with_errors"] <= row["located"] == images - rejected
        or row["more"] + row["less"] + row["equal"] != row["with_errors"]
        or not all(0 <= row[k] <= 100 for k in PERCENTS)
    ):
        raise ValueError("複核框的影像數或差異覆蓋率不符。")


def _paired(row, n, original):
    scores = row["mae_cm"]
    if (
        row["people"] != n
        or set(scores) != set(MODES)
        or not all(0 <= x < math.inf for x in scores.values())
        or not _close(scores["original"], original)
    ):
        raise ValueError("局部置換必須以原始去背的相同樣本計分。")
    for key in MODES[:2]:
        delta = row[key + "_minus_focus"]
        counts = [delta[k] for k in ("smaller", "larger", "tied")]
        lo, hi = delta["ci95_cm"]
        if (
            not all(type(x) is int and x >= 0 for x in counts)
            or sum(counts) != n
            or not _close(delta["mean_cm"], scores[key] - scores["focus"])
            or not -math.inf < lo <= delta["mean_cm"] <= hi < math.inf
        ):
            raise ValueError("局部置換的配對差值、區間或改善人數不符。")


def check_boundary(data):
    original, tape = data["rendered"], data["rendered_tape"]
    study, ref = data["boundary"], data["nhr"]
    if (
        study["protocol"] != PROTOCOL
        or study["sources"] != [DOI, SOURCE]
        or study["normalized_height_cm"] != HEIGHT
        or study["settings"] != SETTINGS
        or study["matting"] != MATTING
        or ref["source"] != SOURCE
        or ref["current"]["matting"] != MATTING
        or list(NHR) != data["resolution"]["evaluation"]
    ):
        raise ValueError("複核框的開發分組、去背設定或來源不符。")
    nhr, nomo = study["nhr"], study["nomo"]
    if set(nhr) != {*NHR, "all"}:
        raise ValueError("NHR 複核框評估應排除開發序列。")
    for name in NHR:
        group = ref["current"]["sequences"][name]
        if group["images"] != 56:
            raise ValueError("NHR 相機數不符。")
        _location(nhr[name], group["images"], group["rejected"])
    total = nhr["all"]
    _location(total, 112, sum(nhr[s]["rejected"] for s in NHR))
    if any(total[k] != sum(nhr[s][k] for s in NHR) for k in COUNTS) or any(
        not _close(
            total[k], sum(nhr[s][k] * nhr[s]["with_errors"] for s in NHR) / total["with_errors"]
        )
        for k in PERCENTS
    ):
        raise ValueError("NHR 整體覆蓋率應依有差異的照片張數加權。")
    if nomo["people"] != original["total"] or nomo["images_per_person"] != 4:
        raise ValueError("NOMO 複核框評估需要完整兩組背景及正側照。")
    n, backgrounds = nomo["people"], CONDITIONS[1:]
    for group in MEASURES:
        source = tape[group]["silh"]["paired_primary"]
        if not _close(nomo["source_mae_cm"][group], source["macro_mae_cm"]):
            raise ValueError("NOMO 原始剪影對照的量法或單位不符。")
    for bg in backgrounds:
        item = nomo[bg]
        if original[bg]["success"] != n or item["success"] != dict.fromkeys(MODES, n):
            raise ValueError("NOMO 局部置換遺漏樣本。")
        _location(item["location"], 2 * n, 0)
        _paired(item["normalized"], n, original[bg]["incremental_mae_cm"])
        for group in MEASURES:
            primary = tape[group][bg]["paired_primary"]
            _paired(item["scan"][group], primary["complete_people"], primary["macro_mae_cm"])
    paired = nomo["combined"]
    for k in MODES:
        mean = sum(nomo[bg]["normalized"]["mae_cm"][k] for bg in backgrounds) / len(backgrounds)
        if not _close(paired["mae_cm"][k], mean):
            raise ValueError("NOMO 整體結果應先按人平均兩組背景。")
    _paired(paired, n, paired["mae_cm"]["original"])
