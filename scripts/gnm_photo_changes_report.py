"""確認各種照片處理使用相同的真人、版本、量測定義及原圖對照。"""

import math

from gnm_comfi_data import MANIFEST_SHA256, SOURCE
from gnm_datasets import CIRC
from gnm_photo_changes import CHANGES, ENCODE, MODES, PROTOCOL, TRIALS
from gnm_photos import MATTING


def _count(*values):
    return all(type(v) is int and v >= 0 for v in values)


def _near(a, b):
    return math.isclose(a, b, rel_tol=0, abs_tol=1e-7)


def _movement(row, n):
    sites, signed = row["absolute_cm"], row["signed_cm"]
    mean, over, any_over = row["mean_cm"], row["over_2_cm"], row["any_over_2_cm"]
    lo, hi = row["ci95_cm"]
    if (
        row["people"] != n
        or set(sites) != set(CIRC)
        or set(signed) != set(CIRC)
        or not all(abs(signed[k]) <= sites[k] + 1e-9 < math.inf for k in CIRC)
        or not _near(sum(sites.values()) / len(CIRC), mean)
        or not 0 <= lo <= mean + 1e-9
        or not mean - 1e-9 <= hi < math.inf
        or not 0 <= row["median_cm"] <= row["p90_cm"] < math.inf
        or not _count(over, any_over)
        or not over <= any_over <= n
        or 2 * over > n * mean
    ):
        raise ValueError("照片處理的共同人數、三圍變化或重抽區間不符。")


def _labels(row, original, n, ref):
    a, b = row["original_mae_cm"], row["changed_mae_cm"]
    lo, hi = row["ci95_cm"]
    counts = [row[k] for k in ("better", "worse", "tied")]
    if (
        not _count(row["people"], *counts)
        or not 0 < row["people"] == sum(counts) <= n
        or not 0 <= a < math.inf
        or not 0 <= b < math.inf
        or not _near(a - b, row["improvement_cm"])
        or not -math.inf < lo <= row["improvement_cm"] + 1e-9
        or not row["improvement_cm"] - 1e-9 <= hi < math.inf
    ):
        raise ValueError("照片處理的實測對照人數或 MAE 差值不符。")
    # Even with rejections, the common set cannot gain any labelled people.
    labelled = ref["complete_people"]
    if (
        not labelled - (original - n) <= row["people"] <= labelled
        or row["people"] == labelled
        and not _near(a, ref["macro_mae_cm"])
    ):
        raise ValueError("實測對照與原本彩照的三圍完整人數或原圖 MAE 不符。")


def check_photo_changes(data):
    study, rgb = data["photo_changes"], data["rgb"]
    comfi = data["coverage_photos"]
    if (
        study["protocol"] != PROTOCOL
        or study["sites"] != list(CIRC)
        or study["matting"] != MATTING
        or study["comfi_source"] != SOURCE
        or study["manifest_sha256"] != comfi["manifest_sha256"]
        or study["manifest_sha256"] != MANIFEST_SHA256
        or study["encoders"] != {key: list(spec) for key, spec in ENCODE.items()}
        or not all(
            study["versions"].get(k)
            for k in ("pillow", "pillow-heif", "libjpeg", "libheif", "heif_encoder")
        )
    ):
        raise ValueError("照片處理的來源、轉檔、去背設定或量測定義不符。")
    for name, total, original in (
        ("comfi", comfi["people"], comfi["people"]),
        ("rgb", rgb["pairs"], rgb["success"]),
    ):
        item = study[name]
        n, counts, changes = item["common"], item["success"], item["changes"]
        if (
            item["pairs"] != total
            or set(counts) != set(TRIALS)
            or set(changes) != set(CHANGES)
            or not _count(n, *counts.values())
            or not 0 < n <= min(counts.values()) <= max(counts.values()) <= total
            or counts["original"] != original
        ):
            raise ValueError("照片處理的版本、原圖對照或成功數不符。")
        lost = []
        references = {mode: set() for mode in MODES}
        for key, entry in changes.items():
            valid, loss, gain = (entry[k] for k in ("accepted_both", "lost", "gained"))
            if (
                not _count(valid, loss, gain)
                or valid < n
                or valid + loss != original
                or valid + gain != counts[key]
                or original + gain > total
                or (key == "mirror_mask" and gain)
            ):
                raise ValueError("照片處理與原圖的建模成功交集不符。")
            lost.append(loss)
            for mode in MODES:
                row = entry[mode]
                _movement(row, n)
                if name == "rgb":
                    label = row["against_labels"]
                    _labels(label, original, n, rgb[mode]["primary"])
                    references[mode].add((label["people"], label["original_mae_cm"]))
                elif "against_labels" in row:
                    raise ValueError("COMFI 沒有三圍真值。")
        if not max(lost) <= original - n <= sum(lost):
            raise ValueError("照片處理的共同樣本數不符。")
        if name == "rgb" and (
            any(len(v) != 1 for v in references.values())
            or len({p for group in references.values() for p, _ in group}) != 1
        ):
            raise ValueError("所有照片處理的實測對照應採同一批人及原圖。")
